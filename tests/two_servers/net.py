"""Local subnet 2 with one miner and three validators. Public dev keys only."""
import asyncio, sys
import bittensor as bt
from bittensor.keyfiles import Keypair

K = lambda n: Keypair.create_from_uri("//" + n)


async def main():
    async with bt.Subtensor(sys.argv[1]) as c:
        async def do(intent, who):
            for _ in range(4):
                r = await c.execute(intent, who)
                if r.success:
                    return
                await asyncio.sleep(1)
            raise SystemExit(f"{type(intent).__name__}: {r.error}")
        await do(bt.Transfer(dest_ss58=K("Owner").ss58_address, amount_tao=100000), K("Alice"))
        await do(bt.RegisterSubnet(hotkey_ss58=K("OwnerHot").ss58_address), K("Owner"))
        for n in ("Miner", "ValFast", "ValMid", "ValSlow"):
            await do(bt.BurnedRegister(netuid=2, hotkey_ss58=K(n).ss58_address, rate_tolerance=0.9), K("Owner"))
        print("registered", [n.hotkey[:6] for n in await c.subnets.metagraph(netuid=2)])

asyncio.run(main())
