# Miner Handover

Miner Handover is a command-line tool for people who run Bittensor miners. It moves a running miner to new code or a new server without missing validator requests, and keeps the old version if the new one fails.

On the public testnet, it took a miner through a good update, a broken update and a move between two real servers while three validators sent 7,092 requests over the internet. The changes caused none of them to fail. The miner's own replay check refused 11, and it does the same without Handover. [Results](#test-results), [raw log](results/internet-2026-12-28.txt) and [the miner on the chain](#test-results).

**[Watch the demo video](https://youtu.be/EEAHi7F3IZc)** (2 min 15 s): an update by hand, the same update with Handover, a broken update, and the real server move. [Pitch and go-to-market](docs/pitch.md). [Design and roadmap](docs/design.md).

## Try it

Needs Python 3.11 or later, on Linux or macOS. No wallet, chain or miner. The install downloads the Bittensor SDK (about 160 MB in all); the demo then takes 30 to 45 seconds.

```sh
git clone https://github.com/big14way/miner-handover && cd miner-handover
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/handover demo
```

It updates a toy miner three ways while pretend validators keep asking. Counts vary a little from run to run:

```
1. Update by hand: stop v1, start v2
   => 102 of 165 requests missed (30 by v1, 33 by v2)
2. handover update: v1 to v2
   => 0 of 249 requests missed (135 by v1, 114 by v2)
3. handover update: v2 to v3, and v3 fails every request
   => 0 of 165 requests missed (165 by v2)
```

## For judges

Track 2, Developer Tools & Infrastructure. All the code was written during the hackathon.

| Criterion | Where to look |
|---|---|
| Problem relevance | [The problem](#the-problem): the chain blocks a quick second address change on 138 of 146 live subnets |
| Practical utility | `handover demo`, then [What it does](#what-it-does) |
| Technical execution and reliability | [Test results](#test-results) on public testnet and with a live subnet's miner; [Security](#security); [`tests/`](tests) |
| Originality | [How it is done today](#how-it-is-done-today) |
| Developer experience | One config file and a few commands: [Set up](#set-up) |
| Interoperability | Works with v10 and v11 SDK miners without changing their code; any miner you can start with one command and a `{port}` |

## The problem

Validators only find a miner through the address it publishes on chain, and each validator re-reads that address in its own time. Stop the old miner too early and the slower validators keep calling a dead address.

Going back is slow too. After an address change, the chain refuses another one for a set number of blocks. On 27 December 2026 that was 50 blocks (about 10 minutes) on 138 of 146 live subnets. `.venv/bin/python scripts/address_limits.py` counts it again from the chain.

## How it is done today

Bittensor's [mining guide](https://bittensor.com/docs/guides/mining) gives the right order for a move: start the miner on the new machine, publish the new address, wait until the old machine stops receiving validator traffic, then stop it. Done by hand, that means watching logs on two servers. For a code update on one server, the usual way is to restart the process, and requests fail while it loads. A process manager such as pm2 restarts a miner that stops; it does not keep the old version answering while the new one is tested.

Handover carries out those steps and checks each one before the next. It also tests the new version on copies of real requests before any validator depends on it.

## What it does

A small relay sits on the port validators call and passes their signed requests to your miner untouched.

- **`handover update`** starts the new version beside the old one and gives it copies of real requests while the old one keeps answering. It takes over only after it has answered three of them. A version that crashes, returns errors or refuses requests the old one accepts fails its trial and never reaches a validator. After the switch the old one stays ready until the new one has proved itself, and anything the new one fails is resent to it.
- **`handover takeover`**, run on a new server, starts your miner there and asks the old server for copies of its requests as a trial. Then it waits until the chain allows the change and publishes the new address. The old server covers for the new one, and the move finishes only when every validator the old server answered in the last 24 hours has been answered by the new one.

It works with miners on the v10 and v11 SDKs, because it runs as a separate program and never re-signs a request.

## Test results

28 December 2026. Three validators kept asking throughout. In the first run the miner was on two servers with public addresses in Stockholm, and the validators called from another country. In the others, containers on one computer acted as the servers.

| Chain | Miner | What happened to it | Correct answers |
|---|---|---|---|
| **Public testnet, over the internet** | Official example miner | a good update, a broken update, then a move to a second server | **7,081 of 7,092**, [none lost to a change](#the-11-refused-requests) ([log](results/internet-2026-12-28.txt)) |
| Public testnet, one computer | Official example miner | the same | **6,177 of 6,177** ([log](results/testnet-2026-12-28.txt)) |
| Local | [Synth](https://github.com/mode-network/synth-subnet) (subnet 50), published code | a good update, a broken update, then a move to a second server | **162 of 162** ([log](results/synth-2026-12-28.txt)) |
| Local | Official example miner | a good update, then a move to a second server | **1,144 of 1,144** ([log](results/example-miner-2026-12-28.txt)) |

The Synth requests were sent and checked by Synth's own validator code. Each answer is 1,000 simulated price paths, about 3 MB, built from a live price. The broken update could not reach its price source. It failed its trial and no validator saw it.

An earlier version of Handover had no trial and missed 24 of 147 Synth requests during the same broken update, because the new version took too long to fail ([log](results/synth-before-trial-2026-12-28.txt)). That is why the trial exists.

On testnet the chain made Handover wait its real 50 blocks, about 9 minutes, before the move. The validators re-read the address every 15, 40 and 90 seconds, and the last one was still calling the old server about a minute after the first had moved. Handover kept the old server answering until it had moved.

### The 11 refused requests

A Bittensor miner refuses a request that arrives after a newer one from the same validator, as protection against replays. On a bumpy connection, requests sometimes overtake each other. The miner's log gives that reason for all 11. Four came while the new server was waiting for the chain, over five minutes before the address changed, and seven came about six minutes after the move had finished.

To check that Handover does not cause it, the same miner was called with and without Handover at the same moments, with 8% packet loss added. It refused 80 of 1,952 requests with Handover and 84 of 1,952 without, all for that reason ([script](tests/internet/direct_compare.py)).

The log also shows 70 timeouts on a plain web server beside the miner. It was there to show when the connection itself was dropping requests.

You can check the miner on the chain: testnet subnet 753, UID 6, hotkey `5CDftHaBJE6gaLmHYbo7oLYyuYBoBo6TvFSupkqs7NyTK6ha`. Its published address is the second server's, `56.228.27.35:8091`. The test is over and that server has been deleted, so it no longer answers.

The two local runs are on the current version. The testnet runs were made earlier the same day. After them, Handover learned to fail a new version that refuses every request, to cancel an update, and to remember validators across a restart.

In the local runs a block takes about 0.3 seconds instead of 12, and the validators re-read the address every 5, 12 and 25 seconds.

**Not done yet:** mainnet, two servers in different countries, validators run by other people, and miners that need a GPU.

## Set up

Install it as in [the demo](#try-it), then write a `handover.toml` next to it:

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
.venv/bin/handover update      # after pulling new code, or after editing `start`
.venv/bin/handover update --start "python neurons/miner_v2.py --netuid 1 --axon.port {port} --axon.external_ip {public_ip} --axon.external_port {public_port}"
.venv/bin/handover cancel      # give up on a running update and keep the old version
.venv/bin/handover status
```

Handover remembers the start command of the last finished update and uses it after a restart, until you edit `start` in the file. Stop it with Ctrl-C, `handover stop` or a normal stop signal, and the miner stops too.

To try your own miner on this computer without a wallet or chain, set `hotkey_uri = "//Test"` instead of `wallet` and `hotkey`. That key is public, so never use it on a real server.

Other settings:

| Setting | Default | What it does |
|---|---|---|
| `network` | `"finney"` | `"test"` for testnet, or a chain address |
| `miner_ports` | `[9101, 9102]` | the two local ports your miner takes turns using |
| `trial_requests` | `3` | copies of real requests a new version must answer |
| `watch_seconds` | `120` | how long the old version stays ready after a switch |
| `check` | none | your own command that tests a new version; exit code 0 means good |

Your miner's output is in `.handover/`, one log per port.

On a new server, with the same hotkey file and its own `public_ip`:

```sh
.venv/bin/handover takeover --stop-old
```

## Security

- Handover needs the hotkey file, which the miner already uses. It never needs the coldkey.
- Its own commands are signed with the miner's hotkey, and any other key is refused. A command that starts a program (`update`) is also accepted only from the same server.
- Validators' signed requests are passed on byte for byte, so the miner still checks every signature itself.

## Limits

- Requests take slightly longer: about 1 ms more, for requests of 1 KB and 1 MB on one computer.
- If Handover itself stops, validators get no answer until it is started again. Run it under pm2 or systemd. After a crash it cleans up the old miner process and starts it again.
- The first setup needs one restart of your miner, because Handover takes over the port validators call.
- A trial needs real requests. On a quiet subnet, an update waits until enough have arrived. `handover cancel` ends the wait.
- During a trial your miner's work is done twice. If each request has a side effect, such as submitting a job, set `trial_requests = 0`.
- An update needs room for two copies of the miner at once. If your GPU can't hold both, use a second server.
- It sees errors and crashes, not wrong answers. Set `check` to a command that tests your miner's answers before the switch.
- A slow request is not resent unless you set `first_byte_timeout`, because the first miner may still finish it.
- If the old server doesn't run Handover, the new one can't see who still calls it, so you decide when to stop it.

## Tests

```sh
.venv/bin/pip install -e '.[dev]' && .venv/bin/pytest -n 8
tests/two_servers/run.sh       # needs Docker, about 3 minutes: the official example miner
tests/testnet/run.sh NETUID WALLETS   # needs Docker and four registered testnet keys, about 18 minutes
tests/internet/run.sh NETUID WALLETS SERVER_A SERVER_B   # two Ubuntu servers prepared with tests/internet/setup.sh, about 22 minutes
tests/real_subnet/run.sh       # needs Docker and internet, about 7 minutes: Synth's miner
```

[MIT licence](LICENSE).
