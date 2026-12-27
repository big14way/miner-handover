"""The few chain calls a handover needs."""
import ipaddress
from dataclasses import dataclass


@dataclass
class Published:
    ip: str
    port: int
    block: int          # when it was last changed
    limit: int          # blocks that must pass between changes
    now: int

    @property
    def blocks_to_wait(self):
        return 0 if not (self.block and self.limit) else max(0, self.block + self.limit - self.now)


async def published(client, netuid, hotkey) -> Published:
    import bittensor as bt
    s = bt.storage.SubtensorModule
    a = await client.query(s.Axons, [netuid, hotkey])
    limit = int(await client.query(s.ServingRateLimit, [netuid]) or 0)
    now = await client.block()
    if not a or not a["port"]:
        return Published("", 0, int(a["block"]) if a else 0, limit, now)
    return Published(str(ipaddress.ip_address(int(a["ip"]))), int(a["port"]), int(a["block"]), limit, now)


async def publish(client, netuid, ip, port, key):
    import bittensor as bt
    r = await client.execute(bt.ServeAxon(netuid=netuid, ip=ip, port=port), key)
    return bool(r.success), "" if r.success else str(r.error)
