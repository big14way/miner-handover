#!/bin/sh
# Two servers, one local chain, the official example miner. Usage: tests/two_servers/run.sh
set -e
cd "$(dirname "$0")/../.."
clean() { docker rm -f ho_chain ho_a ho_b ho_v >/dev/null 2>&1 || true; docker network rm ho_net >/dev/null 2>&1 || true; }
clean; trap clean EXIT
docker build -q -t handover-e2e -f tests/two_servers/Dockerfile . >/dev/null
docker network create --subnet 172.30.0.0/24 ho_net >/dev/null
docker run -d --name ho_chain --network ho_net --ip 172.30.0.5 ghcr.io/raofoundation/subtensor-localnet:v602 >/dev/null
C=ws://172.30.0.5:9944
R="docker run --rm --network ho_net handover-e2e"
$R python -c "
import socket, time
for _ in range(60):
    try: socket.create_connection(('172.30.0.5', 9944), 1); break
    except OSError: time.sleep(1)
"
$R /tool/bin/python net.py $C
docker run -d --name ho_a --network ho_net --ip 172.30.0.10 handover-e2e ./server.sh 172.30.0.10 run >/dev/null
until docker logs ho_a 2>&1 | grep -q "miner is running"; do sleep 1; docker logs ho_a 2>&1 | grep "^handover:" && exit 1; [ $((i=i+1)) -lt 60 ] || { docker logs ho_a; exit 1; }; done
docker exec ho_a /tool/bin/handover -c /handover.toml check
docker run -d --name ho_v --network ho_net handover-e2e /old/bin/python validators.py $C ${SECONDS_:-100} >/dev/null
sleep 15; echo "--- same-server update"; docker exec ho_a /tool/bin/handover -c /handover.toml update
echo "--- move to the second server"
docker run -d --name ho_b --network ho_net --ip 172.30.0.11 handover-e2e ./server.sh 172.30.0.11 takeover --stop-old >/dev/null
docker wait ho_v >/dev/null
echo "--- server A"; docker logs ho_a 2>&1 | tail -12; echo "--- server B"; docker logs ho_b 2>&1 | tail -20
docker ps -a --filter name=ho_a --format 'server A: {{.Status}}'
docker exec ho_b /tool/bin/handover -c /handover.toml check
docker logs ho_v 2>&1 | sed -n '/^{/,$p'
