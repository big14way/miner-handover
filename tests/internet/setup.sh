#!/bin/bash
# Prepares one Ubuntu 24.04 server: the official example miner on SDK 10.5.0, and handover installed from ~/miner-handover.
# setup.sh PUBLIC_IP NETUID   (the wallet "handover-test", hotkey "miner", is expected in ~/wallets)
set -e
cd ~
python3 -m venv old && old/bin/pip install -q "bittensor==10.5.0"
git clone -q --depth 1 https://github.com/opentensor/bittensor-subnet-template template
# v10 renamed bt.axon to bt.Axon and so on; the miner is otherwise untouched.
find template -name '*.py' | xargs perl -pi -e 's/\bbt\.(axon|subtensor|metagraph|wallet|config|dendrite)\b/"bt.".ucfirst($1)/ge'
cp -r template broken
sed -i 's/synapse.dummy_output = synapse.dummy_input \* 2/raise RuntimeError("bad release")/' broken/neurons/miner.py
grep -q "bad release" broken/neurons/miner.py
python3 -m venv tool && tool/bin/pip install -q ./miner-handover
cat > handover.toml <<T
start = "env BT_NO_PARSE_CLI_ARGS=false PYTHONPATH=$HOME/template $HOME/old/bin/python $HOME/template/neurons/miner.py --netuid $2 --subtensor.network test --wallet.name handover-test --wallet.hotkey miner --wallet.path $HOME/wallets --axon.port {port} --axon.external_ip {public_ip} --axon.external_port {public_port} --logging.logging_dir /tmp/l{port}"
listen_port = 8091
public_ip = "$1"
netuid = $2
network = "test"
wallet = "handover-test"
hotkey = "miner"
wallet_path = "$HOME/wallets"
watch_seconds = 30
quiet_seconds = 60
T
mkdir -p control && echo ok > control/index.html
(cd control && setsid nohup python3 -m http.server 8092 < /dev/null > /dev/null 2>&1 &)
echo "setup done"
