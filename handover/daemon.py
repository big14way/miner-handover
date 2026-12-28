"""`handover run`: keeps the miner running behind the relay and carries out updates and moves."""
import asyncio
import contextlib
import fcntl
import json
import signal
import time
from pathlib import Path

import bittensor as bt
import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import chain
from .config import Config, signer
from .miner import Miner
from .relay import Relay, Trial

ADMIN = "/_handover/"


def sign(key, path, body):
    return bt.http_auth.sign(key, method="POST", path=path, body=body, receiver_ss58=key.ss58_address)


async def call(key, base, action, data=None, timeout=15):
    """Sends a command to a running handover, signed with the miner's own hotkey."""
    body, path = json.dumps(data or {}).encode(), ADMIN + action
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as c:
        r = await c.post(base + path, content=body, headers=sign(key, path, body))
    if r.status_code != 200:
        raise RuntimeError(f"{r.status_code}: {r.text[:200]}")
    return r.json()


class Server(uvicorn.Server):
    """uvicorn repeats a stop signal once it has closed, which would end us before the miner is stopped. We handle signals."""
    @contextlib.contextmanager
    def capture_signals(self):
        yield


class Daemon:
    def __init__(self, cfg: Config, takeover=False, stop_old=False, resolve=None):
        self.cfg, self.takeover, self.stop_old = cfg, takeover, stop_old
        self.resolve = resolve or (lambda ip, port: f"http://{ip}:{port}")
        self.key = signer(cfg)
        self.relay = Relay(cfg.first_byte_timeout, cfg.max_failures)
        self.relay.on_revert = lambda: self.reverted.set()
        self.reverted = asyncio.Event()
        self.current = None
        self.spare = None
        self.busy = False
        self.phase = "starting"
        self.history = []
        self.config_start = cfg.start   # `start` in the config when the live version was chosen
        self.stopping = asyncio.Event()
        self.state_file = Path(cfg.state_dir) / "state.json"
        self.seen_file = Path(cfg.state_dir) / "seen.json"
        self.updating = False
        self.cancelled = asyncio.Event()

    def note(self, text):
        self.phase = text
        self.history = (self.history + [(time.time(), text)])[-50:]
        print(time.strftime("%H:%M:%S"), text, flush=True)

    def saved_start(self):
        """The command that was live last time, unless `start` in the config was edited since."""
        try:
            saved = json.loads(self.state_file.read_text())
            if saved.get("config_start", self.cfg.start) == self.cfg.start:
                return saved["start"]
        except (OSError, ValueError, KeyError):
            pass
        return self.cfg.start

    def load_seen(self):
        """The validators answered before a restart, so that a later move still waits for them."""
        with contextlib.suppress(OSError, ValueError):
            now = time.time()
            self.relay.seen.update({k: t for k, t in json.loads(self.seen_file.read_text()).items() if now - t < 86400})

    def save_seen(self):
        tmp = self.seen_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.relay.seen))
        tmp.replace(self.seen_file)

    async def keep_seen(self):
        while not self.stopping.is_set():
            await self.pause(5)
            try:
                self.save_seen()
            except OSError as e:
                self.note(f"could not save the list of validators: {e}")

    def save(self):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"start": self.current.start_cmd, "config_start": self.config_start}))
        tmp.replace(self.state_file)

    # ---- same server, new code
    async def update(self, start, config_start=None):
        port = next(p for p in self.cfg.miner_ports if p != self.current.port)
        new = self.spare = Miner(self.cfg, start, port, self.current.address)
        old = self.current
        self.cancelled.clear()
        self.updating = True
        try:
            self.note("starting the new miner beside the old one")
            await new.start()
            await self.unless_cancelled(self.prove(new))
        except Exception as e:
            self.end_trial()
            await new.stop()
            self.spare, self.updating = None, False
            self.note(f"kept the old miner: {e}")
            return
        self.reverted.clear()
        self.relay.point(new.url, old.url, revert=True)
        self.note(f"switched; old miner stays as a safety net for {self.cfg.watch_seconds:.0f} s")
        end = time.time() + self.cfg.watch_seconds
        waiting = False
        while new.alive and not self.reverted.is_set() and not self.cancelled.is_set():
            if time.time() > end:
                if self.relay.good >= self.cfg.min_good:
                    break
                if not waiting:
                    waiting = True
                    self.note(f"keeping the old miner until the new one has answered {self.cfg.min_good} real requests")
            await asyncio.sleep(0.2)
        self.updating = False
        if self.reverted.is_set() or not new.alive or self.cancelled.is_set():
            why = "failed on real requests" if self.reverted.is_set() else "stopped running" if not new.alive else "was cancelled"
            self.relay.point(old.url)
            await new.stop()
            self.spare = None
            self.note(f"went back to the old miner: the new one {why}")
            return
        self.current, self.spare = new, None
        self.relay.point(new.url)
        self.config_start = config_start or self.config_start
        self.save()
        await self.drain(old.url)
        await old.stop()
        self.note("update finished; old miner stopped")

    async def prove(self, new):
        await new.ready()
        await self.run_trial(new)

    async def unless_cancelled(self, coro):
        work, cancel = asyncio.create_task(coro), asyncio.create_task(self.cancelled.wait())
        try:
            await asyncio.wait([work, cancel], return_when=asyncio.FIRST_COMPLETED)
            if not work.done():
                raise RuntimeError("the update was cancelled")
            work.result()
        finally:
            for t in (work, cancel):
                t.cancel()
            await asyncio.gather(work, cancel, return_exceptions=True)

    async def run_trial(self, new):
        """The old miner keeps answering while the new one works on copies of the same requests."""
        want = self.cfg.trial_requests
        if not want:
            return
        t = self.relay.trial = Trial(new.url, self.cfg.trial_timeout)
        self.note(f"trial: the new miner gets copies of real requests until it has answered {want}")
        while t.good < want:
            if t.bad_in_a_row >= self.cfg.max_failures:
                raise RuntimeError(f"the new one failed {t.bad} trial requests; no validator saw it")
            if not new.alive:
                raise RuntimeError(f"the new one stopped during its trial: {new.last_line()}")
            await asyncio.sleep(0.2)
        self.end_trial()

    def end_trial(self):
        if self.relay.trial:
            self.relay.trial.close()
            self.relay.trial = None

    async def remote_trial(self, old_url):
        """Asks the old server to send us copies of its requests before we change the address."""
        c, last = self.cfg, None
        if not c.trial_requests:
            return
        here = f"http://{c.public_ip}:{c.listen_port}"
        while True:
            try:
                await call(self.key, old_url, "trial", {"url": here})
                break
            except RuntimeError as e:
                if not str(e).startswith("409"):
                    self.note("the old server does not run handover, so there is no trial before the move")
                    return
                self.note("the old server is busy with an update; waiting for it")
                await asyncio.sleep(3)
            except httpx.HTTPError as e:
                self.note(f"could not reach the old server for a trial: {type(e).__name__}")
                return
        self.note(f"trial: the old server sends copies of real requests here until {c.trial_requests} are answered")
        while not self.stopping.is_set():
            await asyncio.sleep(1)
            try:
                t = (await call(self.key, old_url, "status"))["trial"]
            except (httpx.HTTPError, RuntimeError):
                continue
            if t and t["good"] >= c.trial_requests:
                await call(self.key, old_url, "trial", {"url": ""})
                return
            text = "the new miner is failing its trial; the address has not been changed"
            if t and t["bad_in_a_row"] >= c.max_failures and last != text:
                last = text
                self.note(text)

    async def drain(self, url):
        end = time.time() + self.cfg.drain_seconds
        while self.relay.inflight[url] > 0 and time.time() < end:
            await asyncio.sleep(0.1)

    # ---- new server
    async def take_over(self, old):
        c = self.cfg
        old_url = self.resolve(old.ip, old.port)
        await self.remote_trial(old_url)
        self.relay.point(self.current.url, old_url)
        while not self.stopping.is_set():
            try:
                if await self.change_address():
                    break
            except Exception as e:      # a dropped chain connection must not end the move
                self.note(f"chain problem, trying again: {type(e).__name__}: {e}")
            await asyncio.sleep(3)
        self.current.address = (c.public_ip, c.listen_port)
        moved_at = time.time()
        self.note("address published; the old server still answers anyone who has not moved")
        told = False
        while not self.stopping.is_set():
            try:
                s = await call(self.key, old_url, "status")
                before = {k for k, ago in s["seen"].items() if ago < 86400}
                late = [k for k in before if k not in self.relay.seen]
                quiet = min(s["seen"].values(), default=1e9)
                failing = time.time() - self.relay.last_failure < c.quiet_seconds
                text = f"{len(before) - len(late)} of {len(before)} validators have moved"
                if failing:
                    text = "the new miner is failing requests; the old server is covering for it, keep it running"
                if text != self.phase:
                    self.note(text)
                if not late and not failing and quiet > c.quiet_seconds and time.time() - moved_at > c.quiet_seconds:
                    break
            except (httpx.HTTPError, RuntimeError):
                if not told:
                    self.note("the old server does not run handover, so I cannot see who still calls it; stop it yourself")
                    told = True
            await asyncio.sleep(1)
        else:
            return
        self.relay.point(self.current.url)
        if self.stop_old:
            await call(self.key, old_url, "stop")
            self.note("move finished; old server told to stop")
        else:
            self.note("move finished; the old server can be stopped")

    async def change_address(self):
        c = self.cfg
        async with bt.Subtensor(c.network) as client:
            p = await chain.published(client, c.netuid, self.key.ss58_address)
            if (p.ip, p.port) == (c.public_ip, c.listen_port):
                return True
            if p.blocks_to_wait:
                self.note(f"chain allows the next address change in {p.blocks_to_wait} blocks; waiting")
                await client.wait_for_block(p.now + p.blocks_to_wait)
            ok, err = await chain.publish(client, c.netuid, c.public_ip, c.listen_port, self.key)
        if not ok:
            self.note(f"address not changed yet: {err}")
        return ok

    # ---- commands
    def status(self):
        now = time.time()
        return {"phase": self.phase, "busy": self.busy, "miner_port": self.current and self.current.port,
                "start": self.current and self.current.start_cmd, "stats": dict(self.relay.stats),
                "seen": {k: round(now - t, 1) for k, t in self.relay.seen.items()},
                "history": self.history[-12:],
                "trial": (t := self.relay.trial) and {"good": t.good, "bad": t.bad, "bad_in_a_row": t.bad_in_a_row}}

    async def admin(self, request):
        body = await request.body()
        try:
            who = bt.http_auth.verify(request.headers, body, method="POST", path=request.url.path,
                                      self_hotkey_ss58=self.key.ss58_address, expected_crypto_type=bt.CRYPTO_SR25519)
        except bt.http_auth.AuthError as e:
            return JSONResponse({"error": str(e)}, 401)
        if who.hotkey_ss58 != self.key.ss58_address:
            return JSONResponse({"error": "only this miner's hotkey can do that"}, 403)
        action, data = request.path_params["action"], json.loads(body or b"{}")
        if action == "status":
            return JSONResponse(self.status())
        if action == "trial":
            if self.busy:
                return JSONResponse({"error": "a handover is already running"}, 409)
            self.end_trial()
            if data.get("url"):
                self.relay.trial = Trial(self.resolve(*data["url"].removeprefix("http://").rsplit(":", 1)), self.cfg.trial_timeout)
            return JSONResponse({"ok": True})
        if action == "cancel":
            if not self.updating:
                return JSONResponse({"error": "no update is waiting; there is nothing to cancel"}, 409)
            self.cancelled.set()
            return JSONResponse({"ok": True})
        if action == "stop":
            self.stopping.set()
            return JSONResponse({"ok": True})
        if action == "update":
            # Runs a command on this machine, so it is accepted from this machine only.
            if request.client.host not in ("127.0.0.1", "::1"):
                return JSONResponse({"error": "updates are accepted from this server only"}, 403)
            if self.busy:
                return JSONResponse({"error": "a handover is already running"}, 409)
            in_file = data.get("config_start") or self.config_start
            start = data.get("start") or (in_file if in_file != self.config_start else self.current.start_cmd)
            if "{port}" not in start:
                return JSONResponse({"error": "start must contain {port}"}, 400)
            self.job(self.update(start, in_file))
            return JSONResponse({"ok": True, "start": start})
        return JSONResponse({"error": "unknown command"}, 404)

    def job(self, coro):
        async def run():
            try:
                await coro
            except Exception as e:
                self.note(f"handover stopped with an error: {type(e).__name__}: {e}")
            finally:
                self.busy = False
        self.busy = True
        self.task = asyncio.create_task(run())

    async def pause(self, seconds):
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self.stopping.wait(), seconds)

    async def keep_alive(self):
        wait = 1
        while not self.stopping.is_set():
            await self.pause(1)
            m = self.current
            if m.alive:
                wait = max(1, wait * 0.98)
                continue
            if self.stopping.is_set() or m.retired:
                continue
            self.note(f"miner stopped with code {m.proc.returncode}; starting it again")
            await self.pause(wait)
            wait = min(60, wait * 2)
            if not self.stopping.is_set():
                try:
                    await m.start()
                except Exception as e:
                    self.note(f"could not start the miner: {e}")

    async def first_start(self):
        for port in self.cfg.miner_ports:
            if await Miner(self.cfg, "", port, ("", 0)).clear_leftover():
                self.note(f"stopped a miner left over from an earlier run on port {port}")
        await self.current.start()
        await self.current.ready()

    async def run(self):
        folder = Path(self.cfg.state_dir)
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "lock", "w") as lock:        # released by the system even after kill -9
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise RuntimeError(f"another handover is already running with {folder}")
            await self._run()

    async def _run(self):
        c, old = self.cfg, None
        address = (c.public_ip or "127.0.0.1", c.listen_port)
        if self.takeover:
            if not c.public_ip:
                raise SystemExit("set public_ip to this server's address first")
            async with bt.Subtensor(c.network) as client:
                old = await chain.published(client, c.netuid, self.key.ss58_address)
            if not old.port:
                raise SystemExit("this hotkey has no published address, so there is nothing to take over")
            if (old.ip, old.port) != address:
                address = (old.ip, old.port)    # miners publish on start: give the live address until we are ready
            else:
                old = None
        self.current = Miner(c, self.saved_start(), c.miner_ports[0], address)
        if self.current.start_cmd != c.start:
            self.note("using the start command of the last finished update; edit `start` in the config to change it")
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with contextlib.suppress(ValueError, RuntimeError):     # not possible outside the main thread
                loop.add_signal_handler(sig, self.stopping.set)
        stop = asyncio.create_task(self.stopping.wait())
        try:
            first = asyncio.create_task(self.first_start())
            await asyncio.wait([first, stop], return_when=asyncio.FIRST_COMPLETED)
            if not first.done():
                first.cancel()
                await asyncio.wait([first])
                return
            first.result()
            self.relay.point(self.current.url)
            if not self.takeover:       # on a new server, only validators that reach it from now on have moved
                self.load_seen()
            app = Starlette(routes=[
                Route(ADMIN + "{action}", self.admin, methods=["POST"]),
                Route("/{path:path}", self.relay.handle, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])])
            server = Server(uvicorn.Config(app, c.listen_host, c.listen_port, log_level="warning",
                                                   server_header=False, date_header=False))
            web = asyncio.create_task(server.serve())
            while not server.started:
                if web.done():
                    raise RuntimeError(f"could not open port {c.listen_port}")
                await asyncio.sleep(0.05)
            self.note(f"miner is running behind port {c.listen_port}")
            self.save()
            if old:
                self.job(self.take_over(old))
            alive = asyncio.create_task(self.keep_alive())
            seen = asyncio.create_task(self.keep_seen())
            await asyncio.wait([web, stop], return_when=asyncio.FIRST_COMPLETED)
            self.stopping.set()
            server.should_exit = True
            await web
            await alive
            await seen
        finally:
            for m in (self.spare, self.current):
                if m:
                    await m.stop()
