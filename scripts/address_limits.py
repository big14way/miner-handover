"""Counts how long each live subnet makes a miner wait between two address changes. Reads the public chain; no wallet."""
import asyncio
from collections import Counter

import bittensor as bt


async def main():
    s = bt.storage.SubtensorModule
    async with bt.Subtensor("finney") as c:
        async def table(item):
            rows = await c.query_map(item)
            return {(k[0] if isinstance(k, (tuple, list)) else k): v for k, v in (rows.items() if hasattr(rows, "items") else rows)}
        nets = [n for n, on in (await table(s.NetworksAdded)).items() if on]
        limits = await table(s.ServingRateLimit)
        block = await c.block()
        # A subnet that never changed the setting is missing from the table; asking for it gives the chain's default.
        for n in nets:
            if n not in limits:
                limits[n] = await c.query(s.ServingRateLimit, [n])
    print(f"block {block}, {len(nets)} subnets")
    for blocks, n in sorted(Counter(int(limits[n]) for n in nets).items()):
        print(f"{n:4} subnets: {blocks} blocks (about {blocks * 12 / 60:.0f} min)")

asyncio.run(main())
