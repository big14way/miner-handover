import asyncio
import collections
import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import bittensor as bt
import httpx
import pytest

from handover import daemon as d
from handover.chain import Published
from handover.config import Config, load, signer

FAKE = Path(__file__).with_name("fake_miner.py")


def free(n):
    s = [socket.socket() for _ in range(n)]
    for x in s:
        x.bind(("127.0.0.1", 0))
    p = [x.getsockname()[1] for x in s]
    for x in s:
        x.close()
    return p


def cmd(tag, mode="ok"):
    return f"{sys.executable} {FAKE} {{port}} {tag} {mode}"


def cfg(tmp, tag="v1", mode="ok", **k):
    a, b, c = free(3)
    return Config(start=cmd(tag, mode), listen_port=a, miner_ports=[b, c], listen_host="127.0.0.1", hotkey_uri="//Test",
                  state_dir=str(tmp), **{"watch_seconds": 1.5, "quiet_seconds": 1, "ready_timeout": 15, **k})


@contextlib.asynccontextmanager
async def running(c, **k):
    x = d.Daemon(c, **k)
    t = asyncio.create_task(x.run())
    while not x.phase.startswith("miner is running") and not x.busy:
        if t.done():
            t.result()
        await asyncio.sleep(0.05)
    try:
        yield x
    finally:
        x.stopping.set()
        await asyncio.wait_for(t, 30)


async def traffic(ports, seconds, out, who="5Validator"):
    """Steady requests; `ports` is a function so a validator can change where it calls."""
    async with httpx.AsyncClient(timeout=10) as cl:
        async def one():
            try:
                r = await cl.post(f"http://127.0.0.1:{ports()}/Ask", content=b"q", headers={"bt_header_dendrite_hotkey": who})
                out.append(r.json().get("tag") or r.status_code)
            except Exception as e:
                out.append(type(e).__name__)
        jobs, end = [], asyncio.get_running_loop().time() + seconds
        while asyncio.get_running_loop().time() < end:
            jobs.append(asyncio.create_task(one()))
            await asyncio.sleep(0.02)
        await asyncio.gather(*jobs)


async def idle(x):
    while x.busy:
        await asyncio.sleep(0.05)


def go(coro):
    asyncio.run(asyncio.wait_for(coro, 50))


def test_update_misses_nothing(tmp_path):
    async def t():
        c, out = cfg(tmp_path), []
        async with running(c) as x:
            job = asyncio.create_task(traffic(lambda: c.listen_port, 6, out))
            await asyncio.sleep(0.5)
            await d.call(x.key, f"http://127.0.0.1:{c.listen_port}", "update", {"start": cmd("v2")})
            await job
            await idle(x)
            assert set(out) == {"v1", "v2"} and out[-1] == "v2", collections.Counter(out)
            assert x.saved_start() == cmd("v2")
    go(t())


@pytest.mark.parametrize("trial", [0, 3])
@pytest.mark.parametrize("mode", ["bad", "crash"])
def test_broken_update_goes_back(tmp_path, mode, trial):
    async def t():
        c, out = cfg(tmp_path, trial_requests=trial), []
        async with running(c) as x:
            job = asyncio.create_task(traffic(lambda: c.listen_port, 5, out))
            await d.call(x.key, f"http://127.0.0.1:{c.listen_port}", "update", {"start": cmd("v2", mode)})
            await job
            await idle(x)
            assert set(out) == {"v1"}, collections.Counter(out)
            assert "old miner" in x.phase and x.saved_start() == cmd("v1")
    go(t())


@pytest.mark.parametrize("trial,ends", [(0, "went back"), (3, "kept the old miner: the new one failed")])
def test_slow_failure_does_not_outlast_the_watch(tmp_path, trial, ends):
    async def t():
        c, out = cfg(tmp_path, watch_seconds=0.3, trial_requests=trial), []
        async with running(c) as x:
            job = asyncio.create_task(traffic(lambda: c.listen_port, 3, out))
            await x.update(cmd("v2", "slowbad"))
            await job
            assert set(out) == {"v1"} and x.phase.startswith(ends), (x.phase, collections.Counter(out))
    go(t())


def test_failed_check_never_switches(tmp_path):
    async def t():
        c = cfg(tmp_path, check="false")
        c.check = ""
        async with running(c) as x:
            c.check = "false"
            await x.update(cmd("v2"))
            assert x.phase.startswith("kept the old miner: check failed") and x.current.start_cmd == cmd("v1")
    go(t())


def test_signed_request_arrives_unchanged(tmp_path):
    async def t():
        c = cfg(tmp_path)
        async with running(c) as x:
            path, body = "/a%20b?q=1%2F2", b'{"b": 1,  "a": 2}'
            h = bt.http_auth.sign(x.key, method="POST", path=path, body=body, receiver_ss58=x.key.ss58_address)
            async with httpx.AsyncClient() as cl:
                r = (await cl.post(f"http://127.0.0.1:{c.listen_port}{path}", content=body, headers=h)).json()
            assert (r["target"], r["body"], r["sig"]) == (path, body.decode(), h["X-Bittensor-Signature"])
            assert list(x.relay.seen) == [x.key.ss58_address]
    go(t())


def test_long_answer_survives_the_switch(tmp_path):
    async def t():
        c = cfg(tmp_path, mode="stream", watch_seconds=0.3, min_good=0, trial_requests=0)
        async with running(c) as x, httpx.AsyncClient(timeout=10) as cl:
            job = asyncio.create_task(cl.get(f"http://127.0.0.1:{c.listen_port}/long"))
            await asyncio.sleep(0.2)
            await x.update(cmd("v2"))
            assert (await job).text == "".join(f"v1{i};" for i in range(20))
    go(t())


def test_commands_need_the_hotkey(tmp_path):
    async def t():
        c = cfg(tmp_path)
        async with running(c) as x:
            base = f"http://127.0.0.1:{c.listen_port}"
            async with httpx.AsyncClient() as cl:
                assert (await cl.post(base + "/_handover/stop", content=b"{}")).status_code == 401
                other = signer(Config(start="", listen_port=1, hotkey_uri="//Other"))
                h = bt.http_auth.sign(other, method="POST", path="/_handover/stop", body=b"{}", receiver_ss58=x.key.ss58_address)
                assert (await cl.post(base + "/_handover/stop", content=b"{}", headers=h)).status_code == 403
            assert not x.stopping.is_set()
    go(t())


class FakeChain:
    """Holds one published address and refuses early changes, like the real chain."""
    def __init__(self, ip, port, wait):
        self.p, self.waited, self.want = Published(ip, port, 100, 50, 150 - wait), 0, None

    async def __aenter__(self): return self
    async def __aexit__(self, *a): pass

    async def wait_for_block(self, n):
        self.waited, self.p.now = n - self.p.now, n


def test_trial_answers_never_reach_a_validator(tmp_path):
    async def t():
        c, out = cfg(tmp_path, trial_requests=10**6), []
        async with running(c) as x:
            job = asyncio.create_task(x.update(cmd("v2")))
            await traffic(lambda: c.listen_port, 3, out)
            assert x.relay.trial.good > 3 and set(out) == {"v1"}
            job.cancel()
    go(t())


@pytest.mark.parametrize("mode,trial", [("ok", 3), ("ok", 0), ("bad", 0), ("bad", 3)])
def test_takeover(tmp_path, monkeypatch, mode, trial):
    async def t():
        old_cfg, out = cfg(tmp_path / "old"), []
        new_cfg = cfg(tmp_path / "new", "v2", mode, public_ip="127.0.0.2", trial_requests=trial)
        fc = FakeChain("127.0.0.1", old_cfg.listen_port, wait=20)

        async def published(client, *a): return fc.p

        async def publish(client, netuid, ip, port, key):
            assert not fc.p.blocks_to_wait
            fc.p = Published(ip, port, fc.p.now, 50, fc.p.now)
            return True, ""
        monkeypatch.setattr(d.chain, "published", published)
        monkeypatch.setattr(d.chain, "publish", publish)
        monkeypatch.setattr(d.bt, "Subtensor", lambda *a, **k: fc)
        where = {"port": old_cfg.listen_port}
        async with running(old_cfg) as old:
            job = asyncio.create_task(traffic(lambda: where["port"], 7, out))
            await asyncio.sleep(0.5)
            local = lambda ip, port: f"http://127.0.0.1:{port}"
            old.resolve = local
            async with running(new_cfg, takeover=True, resolve=local) as new:
                if (mode, trial) == ("bad", 3):
                    await job
                    assert "failing its trial" in new.phase and set(out) == {"v1"} and fc.p.port == old_cfg.listen_port
                    return
                while fc.p.port != new_cfg.listen_port:
                    await asyncio.sleep(0.05)
                await asyncio.sleep(1.5)
                assert new.busy, "must not finish while the validator still calls the old server"
                where["port"] = new_cfg.listen_port      # the validator re-reads the chain
                await job
                if mode == "ok":
                    await idle(new)
                    assert new.phase.startswith("move finished")
                else:
                    assert new.busy and "keep it running" in new.phase
                assert fc.waited == 20
                assert set(out) == ({"v1", "v2"} if mode == "ok" else {"v1"}), collections.Counter(out)
    go(t())


def test_config_mistakes(tmp_path):
    f = tmp_path / "handover.toml"
    for text, word in [('listen_port = 1', "start"), ('start = "x"\nlisten_port = 1', "{port}"),
                       ('start = "x {port}"\nlisten_port = 1\ntypo = 2', "typo"),
                       ('start = "x {port}"\nlisten_port = 9101', "miner_ports")]:
        f.write_text(text)
        with pytest.raises(SystemExit, match=word.replace("{", r"\{")):
            load(f)


def test_demo(capsys):
    from handover.demo import demo
    assert asyncio.run(asyncio.wait_for(demo(), 90)) == 0
    assert "no validator saw the broken version" in capsys.readouterr().out


# ---- the real command, as its own process
class Cli:
    def __init__(self, tmp, **k):
        self.tmp, (self.port, self.a, self.b) = tmp, free(3)
        self.write(cmd("v1"), **k)

    def write(self, start, **k):
        opts = {"listen_port": self.port, "miner_ports": [self.a, self.b], "listen_host": "127.0.0.1", "hotkey_uri": "//Test",
                "watch_seconds": 1, **k}
        (self.tmp / "handover.toml").write_text("\n".join(f"{n} = {json.dumps(v)}" for n, v in {"start": start, **opts}.items()))

    def spawn(self):
        self.log = open(self.tmp / "out.txt", "a+")
        p = subprocess.Popen([sys.executable, "-m", "handover.cli", "run"], cwd=self.tmp, stdout=self.log, stderr=self.log,
                             env={**os.environ, "PYTHONPATH": str(FAKE.parent.parent)})
        for _ in range(200):
            if self.ask() or p.poll() is not None:
                break
            time.sleep(0.1)
        return p

    def ask(self, port=None):
        try:
            return httpx.post(f"http://127.0.0.1:{port or self.port}/Ask", content=b"q", trust_env=False,
                              headers={"bt_header_dendrite_hotkey": "5V"}).json().get("tag")
        except (httpx.HTTPError, ValueError):
            return None

    def cli(self, *args):
        r = subprocess.run([sys.executable, "-m", "handover.cli", *args], cwd=self.tmp, capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PYTHONPATH": str(FAKE.parent.parent)})
        return r.returncode, r.stdout + r.stderr

    def busy_update(self, *args):
        """An update needs traffic for its trial."""
        end = threading.Event()

        def ask():
            while not end.is_set():
                self.ask()
                time.sleep(0.05)
        t = threading.Thread(target=ask)
        t.start()
        try:
            return self.cli("update", *args)
        finally:
            end.set()
            t.join()


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_stop_signals_stop_the_miner(tmp_path, sig):
    x = Cli(tmp_path)
    p = x.spawn()
    assert x.ask() == "v1"
    p.send_signal(sig)
    p.wait(20)
    assert x.ask(x.a) is None


def test_leftover_miner_is_not_mistaken_for_the_new_one(tmp_path):
    x = Cli(tmp_path)
    p = x.spawn()
    p.kill()
    p.wait()
    assert x.ask(x.a) == "v1"                   # kill -9 cannot be caught, so the miner is still there
    x.write(cmd("v2"))
    p = x.spawn()
    assert x.ask() == "v2"
    p.terminate()
    p.wait(20)


def test_second_run_leaves_the_first_alone(tmp_path):
    x = Cli(tmp_path)
    p = x.spawn()
    code, out = x.cli("run")
    assert code == 1 and "already running" in out and x.ask() == "v1"
    p.terminate()
    p.wait(20)


def test_port_held_by_another_program(tmp_path):
    x = Cli(tmp_path)
    with socket.socket() as s:
        s.bind(("127.0.0.1", x.a))
        s.listen()
        code, out = x.cli("run")
    assert code == 1 and "already used by another program" in out


def test_edited_start_command_is_used(tmp_path):
    x = Cli(tmp_path)
    p = x.spawn()
    assert x.busy_update("--start", cmd("v2"))[0] == 0 and x.ask() == "v2"
    code, out = x.busy_update()                 # config not edited: the live version again, not the first one
    assert code == 0 and x.ask() == "v2", out
    x.write(cmd("v3"))
    code, out = x.busy_update()
    assert code == 0 and x.ask() == "v3" and " v3 " in out, out
    p.terminate()
    p.wait(20)
    p = x.spawn()
    assert x.ask() == "v3"
    p.terminate()
    p.wait(20)
    x.write(cmd("v4"))
    p = x.spawn()
    assert x.ask() == "v4"
    p.terminate()
    p.wait(20)


def test_live_miner_that_dies_during_an_update_is_restarted(tmp_path):
    async def t():
        c, out = cfg(tmp_path, trial_requests=10**6), []
        async with running(c) as x:
            job = asyncio.create_task(x.update(cmd("v2")))
            x.busy = True
            await asyncio.sleep(1)
            x.current.proc.kill()
            await asyncio.sleep(5)
            await traffic(lambda: c.listen_port, 1, out)
            assert set(out) == {"v1"}, collections.Counter(out)
            job.cancel()
    go(t())


@pytest.mark.parametrize("text,says", [
    ('start = "x {port}', "not valid TOML"), ('start = "x {port}"\nlisten_port = "8091"', "a whole number"),
    ('start = "x {port}"\nlisten_port = 8091\ncwd = "/nope"', "cwd points to a folder that does not exist"),
    ('start = "x {port}"\nlisten_port = 8091\nhotkey_uri = "//T"', "set netuid")])
def test_config_messages(tmp_path, text, says):
    (tmp_path / "handover.toml").write_text(text)
    code, out = Cli.cli(type("X", (), {"tmp": tmp_path})(), "check")
    assert code and says in out and "Traceback" not in out, out


def test_update_with_nothing_running(tmp_path):
    code, out = Cli(tmp_path).cli("update")
    assert code == 1 and "handover run" in out


def test_new_miner_that_refuses_everyone_fails_its_trial(tmp_path):
    async def t():
        c, out = cfg(tmp_path), []
        async with running(c) as x:
            job = asyncio.create_task(traffic(lambda: c.listen_port, 4, out))
            await d.call(x.key, f"http://127.0.0.1:{c.listen_port}", "update", {"start": cmd("v2", "refuse")})
            await job
            assert not x.busy and "kept the old miner" in x.phase and set(out) == {"v1"}, x.phase
    go(t())


def test_callers_the_live_miner_also_refuses_do_not_fail_a_trial(tmp_path):
    async def t():
        c, out = cfg(tmp_path, mode="refuse"), []
        async with running(c) as x:
            job = asyncio.create_task(traffic(lambda: c.listen_port, 3, out))
            await d.call(x.key, f"http://127.0.0.1:{c.listen_port}", "update", {"start": cmd("v2", "refuse")})
            await job
            assert x.busy and x.relay.trial.bad == x.relay.trial.good == 0
            await d.call(x.key, f"http://127.0.0.1:{c.listen_port}", "cancel")
            await idle(x)
    go(t())


@pytest.mark.parametrize("trial,says", [(3, "kept the old miner: the update was cancelled"), (0, "went back to the old miner")])
def test_cancel(tmp_path, trial, says):
    async def t():
        c, out = cfg(tmp_path, trial_requests=trial, watch_seconds=30), []
        base = f"http://127.0.0.1:{c.listen_port}"
        async with running(c) as x:
            with pytest.raises(RuntimeError, match="nothing to cancel"):
                await d.call(x.key, base, "cancel")
            await d.call(x.key, base, "update", {"start": cmd("v2")})       # no traffic, so it waits
            while not ("trial" in x.phase or "switched" in x.phase):
                await asyncio.sleep(0.05)
            await d.call(x.key, base, "cancel")
            await idle(x)
            assert says in x.phase
            await traffic(lambda: c.listen_port, 0.5, out)
            assert set(out) == {"v1"} and x.saved_start() == cmd("v1")
            await d.call(x.key, base, "update", {"start": cmd("v2")})       # the next update is not blocked
            await d.call(x.key, base, "cancel")
            await idle(x)
    go(t())


def test_validators_are_remembered_after_a_restart(tmp_path):
    async def t():
        c, out = cfg(tmp_path), []
        async with running(c):
            await traffic(lambda: c.listen_port, 0.5, out, who="5Early")
        async with running(c) as x:
            assert "5Early" in x.status()["seen"]
    go(t())


def test_v11_signatures_survive_an_update(tmp_path):
    async def t():
        c = cfg(tmp_path, mode="v11")
        who, me = (bt.keyfiles.Keypair.create_from_uri(u) for u in ("//Validator", "//Test"))
        out = []
        async with running(c) as x, httpx.AsyncClient(timeout=10) as cl:
            await d.call(x.key, f"http://127.0.0.1:{c.listen_port}", "update", {"start": cmd("v2", "v11")})
            while x.busy:
                h = bt.http_auth.sign(who, method="POST", path="/Ask", body=b"q", receiver_ss58=me.ss58_address)
                r = await cl.post(f"http://127.0.0.1:{c.listen_port}/Ask", content=b"q", headers=h)
                out.append(r.json().get("tag") or r.text)
                await asyncio.sleep(0.05)
            assert set(out) == {"v1", "v2"}, collections.Counter(out)
            bad = await cl.post(f"http://127.0.0.1:{c.listen_port}/Ask", content=b"changed", headers=h)
            assert bad.status_code == 401
    go(t())


def test_missing_wallet_message(tmp_path):
    with pytest.raises(SystemExit, match="no hotkey file at .*hotkey_uri"):
        signer(Config(start="x {port}", listen_port=1, wallet_path=str(tmp_path)))
