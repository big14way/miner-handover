"""Three registered testnet validators, each re-reading the miner list at its own pace. argv: netuid seconds"""
import asyncio, collections, json, os, sys, time
sys.path.insert(0, "/template")
import aiohttp
import bittensor as bt
from template.protocol import Dummy

NETUID, SECONDS = int(sys.argv[1]), float(sys.argv[2])
VALS = {"valfast": 15, "valmid": 40, "valslow": 90}
W = lambda hot: bt.Wallet(name="handover-test", hotkey=hot, path="/wallets")
MINER = W("miner").hotkey.ss58_address
TIMEOUT = float(os.environ.get("TIMEOUT", 5))
CONTROL = os.environ.get("CONTROL_PORT")       # a plain web server beside the miner: its failures are the network's, not the miner's
T0, log, control = time.time(), [], []


async def validator(name, refresh):
    st = await asyncio.to_thread(bt.Subtensor, network="test")
    d, now = bt.Dendrite(wallet=W(name)), lambda: time.time() - T0
    cur = {}

    async def sync():
        nonlocal st
        while now() < SECONDS:
            try:
                axons = (await asyncio.to_thread(st.metagraph, NETUID)).axons
            except Exception as e:                  # the public endpoint drops connections now and then
                print("could not read the chain:", name, type(e).__name__, flush=True)
                axons = []
                st = await asyncio.to_thread(bt.Subtensor, network="test")
            for a in axons:
                if a.hotkey == MINER and a.port:
                    if cur.get("a") is None or cur["a"].ip != a.ip:
                        print(time.strftime("%H:%M:%S"), name, "now calls", a.ip, flush=True)
                    cur["a"] = a
            await asyncio.sleep(refresh)

    async def one(i):
        t, a = now(), cur["a"]
        r = await d.forward(a, Dummy(dummy_input=i), timeout=TIMEOUT, deserialize=False)
        log.append([round(t, 2), name, f"{a.ip}:{a.port}", r.dummy_output == 2 * i, r.dendrite.status_code])

    async def plain():
        t, ip = now(), cur["a"].ip
        try:
            async with web.get(f"http://{ip}:{CONTROL}/", timeout=aiohttp.ClientTimeout(total=TIMEOUT)) as r:
                await r.read()
                control.append([round(t, 2), name, ip, r.status == 200, r.status])
        except Exception as e:
            control.append([round(t, 2), name, ip, False, type(e).__name__])
    web = aiohttp.ClientSession()
    s, i, jobs = asyncio.create_task(sync()), 0, []
    while now() < SECONDS:
        if cur:
            i += 1
            jobs.append(asyncio.create_task(one(i)))
            if CONTROL:
                jobs.append(asyncio.create_task(plain()))
        await asyncio.sleep(0.5)
    await asyncio.gather(*jobs)
    s.cancel()
    await web.close()


async def main():
    await asyncio.gather(*[validator(*v) for v in VALS.items()])
    bad = [x for x in log if not x[3]]
    print(json.dumps({"requests": len(log), "missed": len(bad),
                      "by_address": collections.Counter(f"{x[1]} {x[2]}" for x in log),
                      "failures": collections.Counter(f"{x[1]} {x[2]} {x[4]}" for x in bad), "first_failures": bad[:8],
                      **({"control_requests": len(control), "control_missed": len(cbad := [x for x in control if not x[3]]),
                          "first_control_failures": cbad[:8]} if CONTROL else {})}, indent=1))

asyncio.run(main())
