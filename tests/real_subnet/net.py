"""Local subnet 2 with validators that meet Synth's rules: over 65,000 stake, a validator permit, a published address."""
import asyncio, sys
import bittensor as bt
from bittensor.keyfiles import Keypair

K = lambda n: Keypair.create_from_uri("//" + n)
VALS = {"ValFast": "172.30.0.21", "ValMid": "172.30.0.22", "ValSlow": "172.30.0.23"}


async def main():
    async with bt.Subtensor(sys.argv[1]) as c:
        async def do(what, who, name):
            for _ in range(30):         # the chain refuses admin changes for a few blocks in every epoch
                r = await (c.execute(what, who) if hasattr(what, "op") or isinstance(what, bt.Intent) else c.submit_call(what, who))
                if r.success:
                    return
                await asyncio.sleep(1)
            raise SystemExit(f"{name}: {r.error}")
        await do(bt.Transfer(dest_ss58=K("Owner").ss58_address, amount_tao=100000), K("Alice"), "fund owner")
        await do(bt.RegisterSubnet(hotkey_ss58=K("OwnerHot").ss58_address), K("Owner"), "subnet")
        for n in ("Miner", *VALS):
            await do(bt.BurnedRegister(netuid=2, hotkey_ss58=K(n).ss58_address, rate_tolerance=0.9), K("Owner"), "register " + n)
        give = await c.compose(bt.calls.Balances.force_set_balance(who=K("Owner").ss58_address, new_free=6_000_000 * 10**9))
        await do(bt.calls.Sudo.sudo(call=give), K("Alice"), "balance")
        await do(bt.StartCall(netuid=2), K("Owner"), "start")
        root = await c.compose(bt.calls.AdminUtils.sudo_set_subtoken_enabled(netuid=0, subtoken_enabled=True))
        await do(bt.calls.Sudo.sudo(call=root), K("Alice"), "root staking")
        for n, ip in VALS.items():
            await do(bt.AddStake(hotkey_ss58=K(n).ss58_address, netuid=0, amount_tao=1500000), K("Owner"), "stake " + n)
            await do(bt.ServeAxon(netuid=2, ip=ip, port=8091), K(n), "address " + n)
        want = {K(n).ss58_address for n in VALS}
        for _ in range(120):
            mg = await c.subnets.metagraph(netuid=2)
            if all(n.validator_permit for n in mg if n.hotkey in want):
                break
            await asyncio.sleep(2)
        print([(n.uid, str(n.total_stake), n.validator_permit) for n in mg])

asyncio.run(main())
