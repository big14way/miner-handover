"""Three old-SDK validators, each re-reading the miner list at its own pace. argv: chain seconds"""
import asyncio, collections, json, sys, time
sys.path.insert(0, "/template")
import bittensor as bt
from template.protocol import Dummy

CHAIN, SECONDS = sys.argv[1], float(sys.argv[2])
VALS = {"ValFast": 5, "ValMid": 12, "ValSlow": 25}
MINER = bt.Keypair.create_from_uri("//Miner").ss58_address
T0, log = time.time(), []


async def validator(name, refresh):
    st = await asyncio.to_thread(bt.Subtensor, network=CHAIN)
    d, now = bt.Dendrite(wallet=bt.Keypair.create_from_uri("//" + name)), lambda: time.time() - T0
    cur = {}

    async def sync():
        while now() < SECONDS:
            for a in (await asyncio.to_thread(st.metagraph, 2)).axons:
                if a.hotkey == MINER and a.port:
                    cur["a"] = a
            await asyncio.sleep(refresh)

    async def one(i):
        t, a = now(), cur["a"]
        r = await d.forward(a, Dummy(dummy_input=i), timeout=5, deserialize=False)
        log.append([round(t, 2), name, f"{a.ip}:{a.port}", r.dummy_output == 2 * i, r.dendrite.status_code])
    s, i, jobs = asyncio.create_task(sync()), 0, []
    while now() < SECONDS:
        if cur:
            i += 1
            jobs.append(asyncio.create_task(one(i)))
        await asyncio.sleep(0.25)
    await asyncio.gather(*jobs)
    s.cancel()


async def main():
    await asyncio.gather(*[validator(*v) for v in VALS.items()])
    bad = [x for x in log if not x[3]]
    print(json.dumps({"requests": len(log), "missed": len(bad),
                      "by_address": collections.Counter(f"{x[1]} {x[2]}" for x in log),
                      "failures": collections.Counter(f"{x[1]} {x[2]} {x[4]}" for x in bad), "first_failures": bad[:5]}, indent=1))

asyncio.run(main())
