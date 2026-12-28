import argparse
import asyncio
import json
import sys

import httpx

from .config import load, signer


async def check(cfg):
    import bittensor as bt
    from . import chain
    me = signer(cfg).ss58_address
    async with bt.Subtensor(cfg.network) as client:
        mg = await client.subnets.metagraph(netuid=cfg.netuid)
        n = mg.by_hotkey(me)
        p = await chain.published(client, cfg.netuid, me)
    print(f"hotkey     {me}")
    print(f"subnet     {cfg.netuid}: " + (f"registered as UID {n.uid}" if n else "NOT registered"))
    print(f"published  {p.ip}:{p.port}" if p.port else "published  nothing yet")
    print(f"next address change allowed " + ("now" if not p.blocks_to_wait else
          f"in {p.blocks_to_wait} blocks (about {p.blocks_to_wait * 12 / 60:.0f} min)") + f"; limit is {p.limit} blocks")
    return 0 if n else 1


async def command(cfg, action, data=None, follow=False):
    from .daemon import call
    key, base = signer(cfg), f"http://127.0.0.1:{cfg.listen_port}"
    r = await call(key, base, action, data)
    if action == "status":
        print(json.dumps(r, indent=2))
    if action == "update":
        print("start command:", r["start"], flush=True)
    if action == "cancel":
        print("cancelling the update; the old miner stays")
    shown = 0
    while follow:
        await asyncio.sleep(0.5)
        s = await call(key, base, "status")
        if s["phase"] != shown:
            print(s["phase"], flush=True)
            shown = s["phase"]
        if not s["busy"]:
            return 0 if shown.startswith("update finished") else 1
    return 0


def main():
    a = argparse.ArgumentParser(prog="handover", description="Move a running Bittensor miner without missing requests.")
    a.add_argument("-c", "--config", default="handover.toml")
    s = a.add_subparsers(dest="cmd", required=True)
    s.add_parser("demo", help="see it work in under a minute: no chain, wallet or miner needed")
    s.add_parser("run", help="run the miner behind the relay")
    t = s.add_parser("takeover", help="on a new server: take over from the address published on chain")
    t.add_argument("--stop-old", action="store_true", help="stop the old server once every validator has moved")
    u = s.add_parser("update", help="switch to new code on this server")
    u.add_argument("--start", default="", help="new start command; default is the one in the config")
    s.add_parser("cancel", help="give up on the update that is running and keep the old version")
    s.add_parser("status", help="show what is running and which validators have called")
    s.add_parser("stop", help="stop handover and the miner")
    s.add_parser("check", help="show registration, published address and when it can change")
    o = a.parse_args()
    if o.cmd == "demo":
        from .demo import demo
        return asyncio.run(demo())
    cfg = load(o.config)
    if o.cmd in ("check", "takeover") and not cfg.netuid:
        print(f"handover: set netuid in {o.config} first", file=sys.stderr)
        return 1
    try:
        if o.cmd in ("run", "takeover"):
            from .daemon import Daemon

            async def go():
                await Daemon(cfg, takeover=o.cmd == "takeover", stop_old=getattr(o, "stop_old", False)).run()
            asyncio.run(go())
            return 0
        if o.cmd == "check":
            return asyncio.run(check(cfg))
        return asyncio.run(command(cfg, o.cmd, {"start": o.start, "config_start": cfg.start} if o.cmd == "update" else None, o.cmd == "update"))
    except KeyboardInterrupt:
        return 0
    except httpx.ConnectError:
        print(f"handover: nothing is running on port {cfg.listen_port}. Start it with `handover run`.", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"handover: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
