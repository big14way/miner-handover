"""`handover demo`: an update by hand, a good update and a broken one, with a toy miner. No chain, wallet or internet."""
import asyncio
import socket
import sys
import tempfile
from collections import Counter

import httpx

from .config import Config
from .daemon import Daemon
from .miner import Miner

LOAD_SECONDS = 3        # how long the toy miner takes to start, standing in for loading a model
VALIDATORS = 3


def toy_miner(port, version, broken):
    """Runs as its own process: answers {"version": ...}, or 500 when broken."""
    import time
    import uvicorn
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def work(request):
        await request.body()
        return JSONResponse({"error": "bad release"}, 500) if broken else JSONResponse({"version": version})
    time.sleep(LOAD_SECONDS)
    uvicorn.run(Starlette(routes=[Route("/{p:path}", work, methods=["POST"])]), host="127.0.0.1", port=port, log_level="error")


def command(version, broken=False):
    return f'"{sys.executable}" -m handover.demo {{port}} {version} {"broken" if broken else "ok"}'


def ports(n):
    s = [socket.socket() for _ in range(n)]
    for x in s:
        x.bind(("127.0.0.1", 0))
    found = [x.getsockname()[1] for x in s]
    for x in s:
        x.close()
    return found


class Validators:
    """Pretend validators that keep asking one port and count the answers."""

    def __init__(self, port):
        self.port, self.answers = port, Counter()

    async def __aenter__(self):
        self.stop = asyncio.Event()
        self.tasks = [asyncio.create_task(self._ask(n)) for n in range(VALIDATORS)]
        await asyncio.sleep(1)
        return self

    async def __aexit__(self, *_):
        await asyncio.sleep(1)
        self.stop.set()
        await asyncio.gather(*self.tasks)

    async def _ask(self, n):
        async with httpx.AsyncClient(timeout=10, trust_env=False) as c:
            while not self.stop.is_set():
                try:
                    r = await c.post(f"http://127.0.0.1:{self.port}/Ask", content=b"question",
                                     headers={"bt_header_dendrite_hotkey": f"validator-{n}"})
                    self.answers[r.json()["version"] if r.status_code == 200 else "missed"] += 1
                except httpx.HTTPError:
                    self.answers["missed"] += 1
                await asyncio.sleep(0.1)

    def report(self):
        total, missed = sum(self.answers.values()), self.answers["missed"]
        by = ", ".join(f"{n} by {v}" for v, n in sorted(self.answers.items()) if v != "missed")
        print(f"   => {missed} of {total} requests missed ({by})\n", flush=True)
        return missed


async def demo():
    print(f"A toy miner that takes {LOAD_SECONDS} s to start, and {VALIDATORS} pretend validators asking it all the time.")
    print("Everything runs on this computer. No chain, wallet or internet.\n")
    with tempfile.TemporaryDirectory() as tmp:
        front, a, b = ports(3)
        c = Config(start=command("v1"), listen_port=front, miner_ports=[a, b], listen_host="127.0.0.1",
                   hotkey_uri="//Demo", state_dir=tmp, watch_seconds=3)

        print("1. Update by hand: stop v1, start v2")
        old, new = (Miner(c, command(v), a, ("127.0.0.1", a)) for v in ("v1", "v2"))
        try:
            await old.start()
            await old.ready()
            async with Validators(a) as by_hand:
                await old.stop()
                await new.start()
                await new.ready()
        finally:
            await old.stop()
            await new.stop()
        by_hand.report()

        d = Daemon(c)
        running = asyncio.create_task(d.run())
        try:
            while not d.phase.startswith("miner is running"):
                if running.done():
                    running.result()
                await asyncio.sleep(0.1)
            print("\n2. handover update: v1 to v2")
            async with Validators(front) as good:
                await d.update(command("v2"))
            missed = good.report()
            print("3. handover update: v2 to v3, and v3 fails every request")
            async with Validators(front) as bad:
                await d.update(command("v3", broken=True))
            missed += bad.report()
        finally:
            d.stopping.set()
            await running
    ok = not missed and good.answers["v2"] and set(bad.answers) <= {"v2", "missed"}
    print("Handover missed nothing, and no validator saw the broken version." if ok else "Something went wrong: see above.")
    return 0 if ok else 1


if __name__ == "__main__":
    toy_miner(int(sys.argv[1]), sys.argv[2], sys.argv[3] == "broken")
