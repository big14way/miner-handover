# Miner Handover

Miner Handover moves a running Bittensor miner to new code or a new server without missing validator requests, and goes back by itself if the new version fails.

## The problem

Validators only find a miner through the address it publishes on chain, and each validator re-reads that address in its own time. Stop the old miner too early and the slower validators keep calling a dead address.

Going back is slow too. After an address change, the chain refuses another one for a set number of blocks. On 27 December 2026 that was 50 blocks (about 10 minutes) on 138 of 146 live subnets.

## What it does

A small relay sits on the port validators call and passes their signed requests to your miner untouched.

- **`handover update`** starts the new version beside the old one and gives it copies of real requests while the old one keeps answering. It takes over only after it has answered three of them. A version that fails its trial never reaches a validator. After the switch the old one stays ready until the new one has proved itself, and anything the new one fails is resent to it.
- **`handover takeover`**, run on a new server, starts your miner there and asks the old server for copies of its requests as a trial. Then it waits until the chain allows the change and publishes the new address. The old server covers for the new one, and the move finishes only when every validator that used the old server has been answered by the new one.

It works with miners on the v10 and v11 SDKs, because it runs as a separate program and never re-signs a request.

## Test result

28 December 2026, two containers acting as separate servers, a local Bittensor chain (release v602) and the official example miner on the v10 SDK. Three validators re-read the miner's address every 5, 12 and 25 seconds and kept sending requests while the miner was updated on server A and then moved to server B.

**0 of 1,081 requests were missed.** Local blocks are 48 times faster than on the live network. It has not been tested on testnet or mainnet yet.

## Set up

Needs Python 3.11 or later, on Linux or macOS.

```sh
git clone https://github.com/big14way/miner-handover && cd miner-handover
python3 -m venv .venv && .venv/bin/pip install .
```

Write a `handover.toml`:

```toml
start = "python neurons/miner.py --netuid 1 --axon.port {port} --axon.external_ip {public_ip} --axon.external_port {public_port}"
cwd = "/home/me/my-subnet"
listen_port = 8091          # the port validators call
public_ip = "203.0.113.7"   # this server
netuid = 1
wallet = "my_coldkey"
hotkey = "my_hotkey"        # only the hotkey file is needed on the server
```

Keep `{port}`, `{public_ip}` and `{public_port}` in the command. Handover fills them in, so a miner that publishes its own address on start does not announce itself too early.

```sh
.venv/bin/handover check       # registration, published address, when it can next change
.venv/bin/handover run         # start the miner behind the relay
.venv/bin/handover update      # after pulling new code
.venv/bin/handover update --start "python neurons/miner_v2.py --axon.port {port}"
.venv/bin/handover status
```

On a new server, with the same hotkey file and its own `public_ip`:

```sh
.venv/bin/handover takeover --stop-old
```

## Limits

- During a trial your miner's work is done twice. If each request has a side effect, such as submitting a job, set `trial_requests = 0`.
- An update needs room for two copies of the miner at once. If your GPU can't hold both, use a second server.
- It sees errors and crashes, not wrong answers. Set `check` to a command that tests your miner's answers before the switch.
- A slow request is not resent unless you set `first_byte_timeout`, because the first miner may still finish it.
- If the old server doesn't run Handover, the new one can't see who still calls it, so you decide when to stop it.

## Tests

```sh
.venv/bin/pip install -e '.[dev]' && .venv/bin/pytest -n 5
tests/two_servers/run.sh       # needs Docker: two servers, a local chain and the official example miner
```

MIT licence.
