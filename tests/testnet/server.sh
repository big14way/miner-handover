#!/bin/sh
# server.sh IP NETUID run|takeover [flags]
export PYTHONPATH=/template
sed "s/PUBLIC_IP/$1/; s/NETUID/$2/" handover.toml > /handover.toml; shift 2
exec /tool/bin/handover -c /handover.toml "$@"
