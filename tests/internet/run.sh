#!/bin/bash
# The testnet run between two real servers with public addresses: a good update, a broken update, then a move from
# server A to server B. The validators run on this machine and call over the internet. About 22 minutes.
# Usage: SSH="ssh -i key.pem" tests/internet/run.sh NETUID WALLETS_FOLDER ubuntu@SERVER_A ubuntu@SERVER_B
# Both servers must have been prepared with tests/internet/setup.sh. Port 8091 (miner) and 8092 (plain web server) open.
set -e
N=$1; W=$(cd "$2" && pwd); A=$3; B=$4; SSH=${SSH:-ssh}; cd "$(dirname "$0")/../.."
say() { echo "$(date -u +%H:%M:%S) --- $*"; }
trap 'docker rm -f ho_iv >/dev/null 2>&1 || true' EXIT
docker rm -f ho_iv >/dev/null 2>&1 || true
start() { $SSH "$1" "setsid nohup tool/bin/handover -c handover.toml $2 > handover.log 2>&1 < /dev/null &"; }
say "server A starts the miner"
start "$A" run
i=0; until $SSH "$A" 'grep -q "miner is running" handover.log'; do sleep 3; i=$((i+1)); [ $i -lt 50 ] || { $SSH "$A" cat handover.log; exit 1; }; done
$SSH "$A" tool/bin/handover -c handover.toml check
docker run -d --name ho_iv -e TIMEOUT=${TIMEOUT:-12} -e CONTROL_PORT=8092 -v "$W:/wallets:ro" -v "$PWD/tests/testnet:/t:ro" -w /t handover-e2e /old/bin/python validators.py "$N" "${SECONDS_:-1200}" >/dev/null
i=0; until [ "$(docker logs ho_iv 2>&1 | grep -c 'now calls')" = 3 ]; do sleep 2; i=$((i+1)); [ $i -lt 120 ] || { docker logs ho_iv; exit 1; }; done
sleep 10
say "good update"; $SSH "$A" tool/bin/handover -c handover.toml update
say "broken update: the new version fails every request"
$SSH "$A" 'S=$(sed -n "s/^start = \"\(.*\)\"$/\1/p" handover.toml); tool/bin/handover -c handover.toml update --start "$(echo "$S" | sed "s#/template#/broken#g")"' || true
say "move to server B"
start "$B" "takeover --stop-old"
docker wait ho_iv >/dev/null
say "server A"; $SSH "$A" 'tail -25 handover.log; pgrep -fc "[n]eurons/miner.py" || true'
say "server B"; $SSH "$B" 'tail -25 handover.log; tool/bin/handover -c handover.toml check'
docker logs ho_iv 2>&1 | grep -E "now calls|could not" || true; docker logs ho_iv 2>&1 | sed -n '/^{/,$p'
