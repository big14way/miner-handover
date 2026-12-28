"""Reads handover.toml."""
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Config:
    start: str                          # command that starts the miner; {port} {public_ip} {public_port} are filled in
    listen_port: int                    # the port validators call
    netuid: int = 0
    network: str = "finney"
    wallet: str = "default"
    hotkey: str = "default"
    wallet_path: str = "~/.bittensor/wallets"
    hotkey_uri: str = ""                # dev keys on a local chain only
    listen_host: str = "0.0.0.0"
    public_ip: str = ""
    miner_host: str = "127.0.0.1"
    miner_ports: list[int] = field(default_factory=lambda: [9101, 9102])
    cwd: str = "."
    state_dir: str = ".handover"
    check: str = ""                     # optional command; exit code 0 means the new miner is good
    ready_timeout: float = 600          # large models load slowly
    watch_seconds: float = 120          # how long the old miner stays as a safety net after a switch
    trial_requests: int = 3             # copies of real requests the new miner must answer before it takes over; 0 = no trial
    trial_timeout: float = 120          # a copy that takes longer than this counts as a failure
    min_good: int = 3                   # real answers the new miner must give before the old one is stopped
    max_failures: int = 3               # failures in a row before going back
    first_byte_timeout: float = 0       # 0 = never resend a slow request
    drain_seconds: float = 60
    quiet_seconds: float = 60           # after a move, old server must be idle this long


def load(path) -> Config:
    path = Path(path).resolve()
    try:
        raw = tomllib.loads(path.read_text())
    except FileNotFoundError:
        raise SystemExit(f"handover: {path} not found. Write one (see the README) or pass -c FILE.")
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"handover: {path.name} is not valid TOML: {e}")
    known = Config.__dataclass_fields__
    unknown = set(raw) - set(known)
    if unknown:
        raise SystemExit(f"{path.name}: unknown setting {', '.join(sorted(unknown))}")
    missing = [k for k in ("start", "listen_port") if k not in raw]
    if missing:
        raise SystemExit(f"{path.name}: missing {', '.join(missing)}")
    for k, v in raw.items():
        want = {int: (int,), float: (int, float), str: (str,), bool: (bool,)}.get(known[k].type, (list,))
        if not isinstance(v, want) or isinstance(v, bool) and bool not in want:
            raise SystemExit(f"{path.name}: {k} should be {'a list of numbers' if want == (list,) else {int: 'a whole number', float: 'a number', str: 'text in quotes'}[known[k].type]}, not {v!r}")
    c = Config(**raw)
    c.cwd = str((path.parent / c.cwd).resolve())
    if not Path(c.cwd).is_dir():
        raise SystemExit(f"{path.name}: cwd points to a folder that does not exist: {c.cwd}")
    c.state_dir = str((path.parent / c.state_dir).resolve())
    if len(set(c.miner_ports)) != 2 or c.listen_port in c.miner_ports:
        raise SystemExit("miner_ports needs two different ports, neither of them listen_port")
    if "{port}" not in c.start:
        raise SystemExit("start must contain {port}, so two copies can run side by side")
    return c


def signer(c: Config):
    import bittensor as bt
    if c.hotkey_uri:
        from bittensor.keyfiles import Keypair
        return Keypair.create_from_uri(c.hotkey_uri)
    folder = Path(c.wallet_path).expanduser()
    if not (f := folder / c.wallet / "hotkeys" / c.hotkey).exists():
        raise SystemExit(f"handover: no hotkey file at {f}. Set wallet, hotkey and wallet_path, "
                         'or set hotkey_uri = "//Test" to try your miner on this computer without a wallet.')
    return bt.Wallet(name=c.wallet, hotkey=c.hotkey, path=str(folder)).hotkey
