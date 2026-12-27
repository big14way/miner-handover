"""Starts and stops one copy of the miner."""
import asyncio
import os
import shlex
import signal
from pathlib import Path


class Miner:
    def __init__(self, cfg, start, port, address):
        self.cfg, self.start_cmd, self.port = cfg, start, port
        self.url = f"http://{cfg.miner_host}:{port}"
        self.address = address
        self.proc = None

    def _fill(self, text):
        for k, v in {"port": self.port, "public_ip": self.address[0], "public_port": self.address[1]}.items():
            text = text.replace("{" + k + "}", str(v))
        return text

    async def start(self):
        logs = Path(self.cfg.state_dir)
        logs.mkdir(parents=True, exist_ok=True)
        with open(logs / f"miner-{self.port}.log", "ab") as log:
            self.proc = await asyncio.create_subprocess_exec(
                *shlex.split(self._fill(self.start_cmd)), cwd=self.cfg.cwd, stdout=log, stderr=log,
                stdin=asyncio.subprocess.DEVNULL, start_new_session=True)

    @property
    def alive(self):
        return self.proc is not None and self.proc.returncode is None

    def last_line(self):
        try:
            lines = (Path(self.cfg.state_dir) / f"miner-{self.port}.log").read_text(errors="replace").strip().splitlines()
            return lines[-1][:200] if lines else "it printed nothing"
        except OSError:
            return "no log"

    async def ready(self):
        """Waits until the port answers, then runs the owner's own check if there is one."""
        end = asyncio.get_running_loop().time() + self.cfg.ready_timeout
        while True:
            if not self.alive:
                raise RuntimeError(f"miner exited with code {self.proc.returncode}: {self.last_line()} (full log: miner-{self.port}.log)")
            try:
                _, w = await asyncio.open_connection(self.cfg.miner_host, self.port)
                w.close()
                break
            except OSError:
                pass
            if asyncio.get_running_loop().time() > end:
                raise RuntimeError(f"new miner did not open port {self.port} within {self.cfg.ready_timeout:.0f} s")
            await asyncio.sleep(0.2)
        if self.cfg.check:
            p = await asyncio.create_subprocess_exec(*shlex.split(self._fill(self.cfg.check)), cwd=self.cfg.cwd)
            if await p.wait():
                raise RuntimeError(f"check failed with code {p.returncode}")

    async def stop(self, grace=15):
        if self.proc is None:
            return
        for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 5)):
            try:
                os.killpg(self.proc.pid, sig)
            except ProcessLookupError:
                break
            try:
                await asyncio.wait_for(self.proc.wait(), wait)
                break
            except asyncio.TimeoutError:
                pass
