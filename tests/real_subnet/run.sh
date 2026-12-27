#!/bin/sh
# Synth's published miner behind Handover, asked by Synth's own validator code. Usage: tests/real_subnet/run.sh
# A good update, a broken update, then a move to a second server. Needs internet: the miner reads live prices.
set -e
cd "$(dirname "$0")/../.."
clean() { docker rm -f ho_chain ho_a ho_b ho_v1 ho_v2 ho_v3 >/dev/null 2>&1 || true; docker network rm ho_net >/dev/null 2>&1 || true; }
clean; trap clean EXIT
docker build -q -t handover-e2e -f tests/two_servers/Dockerfile . >/dev/null
docker build -q -t handover-real -f tests/real_subnet/Dockerfile . >/dev/null
docker network create --subnet 172.30.0.0/24 ho_net >/dev/null
docker run -d --name ho_chain --network ho_net --ip 172.30.0.5 ghcr.io/raofoundation/subtensor-localnet:v602 >/dev/null
C=ws://172.30.0.5:9944; T=${SECONDS_:-330}
until docker inspect -f '{{.State.Health.Status}}' ho_chain | grep -q '^healthy'; do sleep 1; done
docker run --rm --network ho_net handover-real /tool/bin/python net.py $C
docker run -d --name ho_a --network ho_net --ip 172.30.0.10 handover-real ./server.sh 172.30.0.10 run >/dev/null
until docker logs ho_a 2>&1 | grep -q "miner is running"; do sleep 1; docker logs ho_a 2>&1 | grep "^handover:" && exit 1; done
V="docker run -d --network ho_net"; P="handover-real /synthenv/bin/python -W ignore validator.py $C"
$V --name ho_v1 --ip 172.30.0.21 $P ValFast 5 $T 6 >/dev/null
$V --name ho_v2 --ip 172.30.0.22 $P ValMid 12 $T 6 >/dev/null
$V --name ho_v3 --ip 172.30.0.23 $P ValSlow 25 $T 6 >/dev/null
H="docker exec ho_a /tool/bin/handover -c /handover.toml"
START=$(docker exec ho_a sed -n 's/^start = "\(.*\)"$/\1/p' /handover.toml)
sleep 15; echo "--- good update"; $H update --start "$START --logging.debug"
echo "--- broken update: the new version cannot reach its price source"; $H update --start "env BINANCE_API_HOST=http://127.0.0.1:9 $START" || true
echo "--- move to the second server"
docker run -d --name ho_b --network ho_net --ip 172.30.0.11 handover-real ./server.sh 172.30.0.11 takeover --stop-old >/dev/null
docker wait ho_v1 ho_v2 ho_v3 >/dev/null
echo "--- server A"; docker logs ho_a 2>&1 | tail -20; echo "--- server B"; docker logs ho_b 2>&1 | tail -20
docker ps -a --filter name=ho_a --format 'server A: {{.Status}}'
docker exec ho_b /tool/bin/handover -c /handover.toml status | grep -A6 '"stats"'
for v in 1 2 3; do docker logs ho_v$v 2>&1 | grep -E "^RESULT|Traceback|Error" | tail -3; done
