#!/bin/sh
# The official example miner on the public Bittensor testnet: a good update, a broken update, then a move to a second
# server once the chain allows it. About 18 minutes. Usage: tests/testnet/run.sh NETUID WALLETS_FOLDER
# WALLETS_FOLDER holds wallet "handover-test" with hotkeys miner, valfast, valmid, valslow, all registered on NETUID.
set -e
N=$1; W=$(cd "$2" && pwd); cd "$(dirname "$0")/../.."
clean() { docker rm -f ho_a ho_b ho_v >/dev/null 2>&1 || true; docker network rm ho_net >/dev/null 2>&1 || true; }
clean; trap clean EXIT
docker build -q -t handover-e2e -f tests/two_servers/Dockerfile . >/dev/null
docker network create --subnet 172.30.0.0/24 ho_net >/dev/null
RUN="docker run -d --network ho_net -v $W:/wallets:ro -v $PWD/tests/testnet:/t:ro -w /t"
$RUN --name ho_a --ip 172.30.0.10 handover-e2e sh server.sh 172.30.0.10 $N run >/dev/null
i=0; until docker logs ho_a 2>&1 | grep -q "miner is running"; do sleep 1; i=$((i+1)); [ $i -lt 120 ] && docker inspect -f '{{.State.Running}}' ho_a | grep -q true || { docker logs ho_a; exit 1; }; done
H="docker exec ho_a /tool/bin/handover -c /handover.toml"
$H check
$RUN --name ho_v handover-e2e /old/bin/python validators.py $N ${SECONDS_:-1050} >/dev/null
i=0; until [ "$(docker logs ho_v 2>&1 | grep -c 'now calls')" = 3 ]; do sleep 2; i=$((i+1)); [ $i -lt 90 ] || { docker logs ho_v; exit 1; }; done
sleep 10; echo "--- good update"; $H update
echo "--- broken update: the new version fails every request"
docker exec ho_a sh -c 'cp -r /template /broken && sed -i "s/synapse.dummy_output = synapse.dummy_input \* 2/raise RuntimeError(\"bad release\")/" /broken/neurons/miner.py && grep -q "bad release" /broken/neurons/miner.py'
START=$(docker exec ho_a sed -n 's/^start = "\(.*\)"$/\1/p' /handover.toml)
$H update --start "$(echo "$START" | sed 's#^env #env PYTHONPATH=/broken #; s#neurons/miner.py#/broken/neurons/miner.py#')" || true
echo "--- move to the second server"
$RUN --name ho_b --ip 172.30.0.11 handover-e2e sh server.sh 172.30.0.11 $N takeover --stop-old >/dev/null
docker wait ho_v >/dev/null
echo "--- server A"; docker logs ho_a 2>&1 | tail -20; echo "--- server B"; docker logs ho_b 2>&1 | tail -20
docker ps -a --filter name=ho_a --format 'server A: {{.Status}}'
docker exec ho_b /tool/bin/handover -c /handover.toml check
docker logs ho_v 2>&1 | grep -E "now calls|could not" ; docker logs ho_v 2>&1 | sed -n '/^{/,$p'
