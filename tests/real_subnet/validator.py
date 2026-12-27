"""One Synth validator, using Synth's own request and answer-checking code. argv: chain name refresh seconds every"""
import asyncio, collections, concurrent.futures, json, sys, time, uuid
sys.path.insert(0, "/synth")
import bittensor as bt
from synth.base import dendrite_multiprocess as dm
from synth.protocol import Simulation
from synth.simulation_input import SimulationInput
from synth.utils.helpers import get_current_time, round_time_to_minutes, timeout_from_start_time

CHAIN, NAME, REFRESH, SECONDS, EVERY = sys.argv[1], sys.argv[2], *map(float, sys.argv[3:6])
MINER = bt.Keypair.create_from_uri("//Miner").ss58_address
KEY = bt.Keypair.create_from_uri("//" + NAME)
T0, log, cur = time.time(), [], {}


def ask():
    start = round_time_to_minutes(get_current_time(), 60)       # Synth's 24-hour BTC prompt: 1,000 paths of 289 prices
    q = SimulationInput(asset="BTC", start_time=start.isoformat(), time_increment=300, time_length=86400, num_simulations=1000)
    a, t = cur["a"], time.time()
    # A new uuid each time, because these requests overlap and the SDK wants rising nonces per uuid.
    out, verdict, _, _ = dm.sync_forward_multiprocess(KEY, str(uuid.uuid4()), "10.9.9.9", [a], Simulation(simulation_input=q),
                                                      timeout_from_start_time(q.start_time), nprocs=1)[0]
    log.append([round(t - T0, 1), f"{a.ip}:{a.port}", verdict, round(time.time() - t, 1), len(json.dumps(out)) if out else 0])


async def main():
    st = await asyncio.to_thread(bt.Subtensor, network=CHAIN)
    dm._PROCESS_EXECUTOR = concurrent.futures.ProcessPoolExecutor(8)

    async def sync():
        while True:
            for a in (await asyncio.to_thread(st.metagraph, 2)).axons:
                if a.hotkey == MINER and a.port:
                    cur["a"] = a
            await asyncio.sleep(REFRESH)
    s, jobs = asyncio.create_task(sync()), []
    pool = concurrent.futures.ThreadPoolExecutor(8)
    while time.time() - T0 < SECONDS:
        if cur:
            jobs.append(asyncio.get_running_loop().run_in_executor(pool, ask))
        await asyncio.sleep(EVERY)
    await asyncio.gather(*jobs)
    s.cancel()
    bad = [x for x in log if x[2] != "CORRECT"]
    print("RESULT", json.dumps({"validator": NAME, "requests": len(log), "correct": len(log) - len(bad), "bad": bad[:4],
          "by_address": collections.Counter(x[1] for x in log), "slowest_s": max(x[3] for x in log),
          "median_s": sorted(x[3] for x in log)[len(log) // 2], "answer_mb": round(max(x[4] for x in log) / 1e6, 1)}), flush=True)

if __name__ == "__main__":
    asyncio.run(main())
