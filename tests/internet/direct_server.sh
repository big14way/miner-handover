#!/bin/bash
# On a prepared server: the same miner on port 8092 with no Handover in front of it, for direct_compare.py.
# It publishes the address that is already on chain, so nothing changes there.
cd ~; pkill -f '[h]ttp.server 8092'; sleep 1
S=$(sed -n 's/^start = "\(.*\)"$/\1/p' handover.toml); IP=$(sed -n 's/^public_ip = "\(.*\)"$/\1/p' handover.toml)
S=${S//--axon.port \{port\}/--axon.port 8092}; S=${S//\{public_ip\}/$IP}; S=${S//\{public_port\}/8091}; S=${S//\{port\}/8092}
setsid nohup $S > direct.log 2>&1 < /dev/null &
