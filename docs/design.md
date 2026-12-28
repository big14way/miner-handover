# Miner Handover: solution, architecture, Bittensor integration and roadmap

2026 Bittensor Global Hackathon, Track 2: Developer Tools & Infrastructure. By Godswill Idolor.

Miner Handover is a command-line tool for people who run Bittensor miners. It moves a running miner to new code or a new server without missing validator requests, and keeps the old version if the new one fails.

## 1. Proposed solution

### The problem

Validators find a miner through the address it publishes on chain, and each validator re-reads that address in its own time. This makes two routine jobs risky:

- **Updating the code.** Restarting the miner means requests fail while the new version loads. If the new version is broken, they keep failing until someone notices.
- **Moving to another server.** If the old server stops too early, slower validators keep calling a dead address. If the new server turns out to be broken, the chain refuses another address change for a set number of blocks. On 27 December 2026 that was 50 blocks, about 10 minutes, on 138 of 146 live subnets.

### Who it is for

Anyone running a miner that answers validator requests over HTTP on its published address, on a subnet that uses the Bittensor SDK's v10 or v11 request format.

### What the operator does

| Job | Command | What Handover does |
|---|---|---|
| Run the miner | `handover run` | Starts the miner behind a relay and restarts it if it stops |
| Change the code | `handover update` | Tests the new version on copies of real requests, switches, and goes back if it fails |
| Change the server | `handover takeover --stop-old`, on the new server | Tests the new server, changes the address when the chain allows it, waits for every validator to move, then stops the old server |

The miner's own code does not change. The operator puts `{port}`, `{public_ip}` and `{public_port}` in the start command, and Handover fills them in.

## 2. Technical architecture

```mermaid
flowchart LR
  V[Validators] -->|signed requests| R[Relay on the published port]
  R -->|every request| M1[Live miner]
  R -.->|copies, answers thrown away| M2[New miner on trial]
  R -.->|only if the live miner fails| F[Previous miner or old server]
  D[Handover process] --> R
  D -->|start, watch, stop| M1
  D -->|start, watch, stop| M2
  D <-->|read and publish the address| C[Bittensor chain]
```

It is one Python program of about 1,000 lines, with these parts:

- **Relay** (`handover/relay.py`). Listens on the port validators call and passes each request to the miner byte for byte. If the live miner fails a request during a handover, the relay resends it to the previous one. It records which validator hotkeys it has answered.
- **Trial** (also in `relay.py`). Sends copies of real requests to a miner that is not in charge yet and throws its answers away. Validators never see them.
- **Handover process** (`handover/daemon.py`). Carries out updates and moves one step at a time, and restarts a miner that stops.
- **Miner control** (`handover/miner.py`). Starts and stops the miner's processes, and cleans up one left behind by a crash.
- **Chain** (`handover/chain.py`). Reads the published address and the limit on changing it, and publishes the new address.

### An update on one server

1. Start the new version on a second local port. The old one keeps answering.
2. Send it copies of real requests until it has answered three. Three failures in a row end the update, and the old version stays.
3. Switch. The old version stays ready, and anything the new one fails is resent to it. Three failures in a row switch back.
4. Once the new version has proved itself, let the old one finish its open requests and stop it.

### A move to a new server

1. Start the miner on the new server. The old server sends it copies of real requests.
2. After three good answers, wait until the chain allows an address change, then publish the new address.
3. Both servers now answer. The new one passes anything it fails back to the old one.
4. The move finishes when every validator the old server answered in the last 24 hours has been answered by the new one, and the old server has been quiet for a minute.

### Security

- Only the hotkey file is needed, which the miner already uses. The coldkey is never needed.
- Commands between servers are signed with the miner's hotkey, and any other key is refused.
- A command that starts a program is accepted only from the same server.
- Validators' signatures are passed on untouched, so the miner still checks them itself.

## 3. Bittensor integration plan

All of this is built and working:

| Bittensor feature | How Handover uses it |
|---|---|
| `SubtensorModule.Axons` | Finds the miner's published address and the block it last changed |
| `SubtensorModule.ServingRateLimit` | Works out when the subnet will accept the next address change |
| `ServeAxon` | Publishes the new server's address, signed by the hotkey |
| SDK request signatures (v11 `http_auth`) | Signs and checks the commands between two Handover servers |
| Validator hotkey headers, v10 and v11 | Shows which validators have moved to the new server |

Handover runs beside the miner as a separate program, so it does not depend on the subnet's code or on the SDK version the miner uses.

It has been tested with the official example miner on public testnet (subnet 753, UID 6), including a move between two real servers over the internet, and with the published miner of Synth, subnet 50, on a local chain. Results and raw logs are in the [README](../README.md#test-results).

## 4. Initial roadmap

**Built during the hackathon**

- Relay, updates, trials and server moves
- A 30-second demo that needs no wallet or chain
- [Demo video](https://youtu.be/EEAHi7F3IZc)
- Tests on a local chain and on public testnet
- A move between two real servers over the internet, on public testnet

**Before the final submission, 19 January 2027**

- Written pitch
- Another check of the install and demo by someone starting from the README

**After the hackathon**

- Release on PyPI, so it installs with one command
- Try it with miners from more subnets and publish which ones work
- First mainnet use with a miner operator who agrees to it
- Alerts when an update is refused or a move is waiting on a validator
- A tested guide for miners whose model fills the GPU, where two copies do not fit on one server

## Known limits

- A trial needs real requests, so an update on a quiet subnet waits until enough arrive.
- A trial does the miner's work twice.
- Handover sees errors and crashes, not wrong answers, unless the operator supplies a `check` command.
- It has not been used on mainnet.
