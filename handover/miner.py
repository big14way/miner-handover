"""Starts and stops one copy of the miner."""
import asyncio
import os
import shlex
import signal
import subprocess
from pathlib import Path


def born(pid):
    """When a process started, or "" if it is gone. Tells our miner apart from a later process that got the same number."""
    if Path("/proc/self/stat").exists():        # Linux, where small images often have no ps
        try:
            state, *rest = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            return "" if state == "Z" else rest[18]
        except (OSError, IndexError):
            return ""
    return subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


async def port_open(host, port):
    try:
        _, w = await asyncio.open_connection(host, port)
        w.close()
        return True
    except OSError:
        return False


class Miner:
    def __init__(self, cfg, start, port, address):
        self.cfg, self.start_cmd, self.port = cfg, start, port
        self.url = f"http://{cfg.miner_host}:{port}"
        self.address = address
        self.proc = None
        self.retired = False            # set by stop(); a stopped copy is never started again
        self.lock = asyncio.Lock()

    def _fill(self, text):
        for k, v in {"port": self.port, "public_ip": self.address[0], "public_port": self.address[1]}.items():
            text = text.replace("{" + k + "}", str(v))
        return text

    async def start(self):
        async with self.lock:
            if self.retired:
                return
            if await port_open(self.cfg.miner_host, self.port):
                raise RuntimeError(f"port {self.port} is already used by another program; stop it or change miner_ports")
            logs = Path(self.cfg.state_dir)
            logs.mkdir(parents=True, exist_ok=True)
            with open(logs / f"miner-{self.port}.log", "ab") as log:
                self.proc = await asyncio.create_subprocess_exec(
                    *shlex.split(self._fill(self.start_cmd)), cwd=self.cfg.cwd, stdout=log, stderr=log,
                    stdin=asyncio.subprocess.DEVNULL, start_new_session=True)
            (logs / f"miner-{self.port}.pid").write_text(f"{self.proc.pid} {born(self.proc.pid)}")

    async def clear_leftover(self):
        """Stops a miner that an earlier handover started on this port and could not stop, for example after kill -9."""
        f = Path(self.cfg.state_dir) / f"miner-{self.port}.pid"
        try:
            pid, when = f.read_text().split(" ", 1)
        except (OSError, ValueError):
            return False
        f.unlink()
        if not when or born(int(pid)) != when:
            return False
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(int(pid), sig)
            except ProcessLookupError:
                break
            for _ in range(50):
                if not born(int(pid)):
                    return True
                await asyncio.sleep(0.1)
        return True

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
                raise RuntimeError(f"miner exited with code {self.proc.returncode}: {self.last_line()} (full log: {Path(self.cfg.state_dir) / f'miner-{self.port}.log'})")
            if await port_open(self.cfg.miner_host, self.port):
                break
            if asyncio.get_running_loop().time() > end:
                raise RuntimeError(f"new miner did not open port {self.port} within {self.cfg.ready_timeout:.0f} s")
            await asyncio.sleep(0.2)
        if self.cfg.check:
            p = await asyncio.create_subprocess_exec(*shlex.split(self._fill(self.cfg.check)), cwd=self.cfg.cwd)
            if await p.wait():
                raise RuntimeError(f"check failed with code {p.returncode}")

    async def stop(self, grace=15):
        self.retired = True
        async with self.lock:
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
            (Path(self.cfg.state_dir) / f"miner-{self.port}.pid").unlink(missing_ok=True)
