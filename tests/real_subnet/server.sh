#!/bin/sh
# server.sh IP run|takeover [flags]
export PYTHONPATH=/synth BT_NO_PARSE_CLI_ARGS=false
/old/bin/python /e2e/wallet.py >/dev/null || exit 1
sed "s/PUBLIC_IP/$1/" handover.toml > /handover.toml; shift
exec /tool/bin/handover -c /handover.toml "$@"
