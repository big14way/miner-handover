"""Calls the same miner with and without Handover in front of it, at the same moment. argv: ip seconds gap"""
import asyncio, collections, json, sys, time
sys.path.insert(0, "/template")
import bittensor as bt
from template.protocol import Dummy

IP, SECONDS, GAP = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
W = lambda hot: bt.Wallet(name="handover-test", hotkey=hot, path="/wallets")
MINER = W("miner").hotkey.ss58_address
PATHS = {"with Handover": 8091, "without Handover": 8092}
sent, bad = collections.Counter(), collections.Counter()


async def main():
    end, jobs = time.time() + SECONDS, []

    async def one(d, path, i):
        a = bt.AxonInfo(version=1, ip=IP, port=PATHS[path], ip_type=4, hotkey=MINER, coldkey=MINER)
        r = await d.forward(a, Dummy(dummy_input=i), timeout=12, deserialize=False)
        sent[path] += 1
        if r.dummy_output != 2 * i:
            bad[f"{path}: {r.dendrite.status_code} {str(r.dendrite.status_message)[:90]}"] += 1

    async def validator(hot):
        ds, i = {p: bt.Dendrite(wallet=W(hot)) for p in PATHS}, 0
        while time.time() < end:
            i += 1
            jobs.extend(asyncio.create_task(one(d, p, i)) for p, d in ds.items())
            await asyncio.sleep(GAP)
    await asyncio.gather(*[validator(h) for h in ("valfast", "valmid", "valslow")])
    await asyncio.gather(*jobs)
    print(json.dumps({"requests": sent, "failures": bad}, indent=1))

asyncio.run(main())
