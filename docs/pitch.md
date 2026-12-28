# Miner Handover: pitch and go-to-market

**In one sentence:** Miner Handover lets people who run Bittensor miners change the code or the server without missing validator requests, and keeps the old version if the new one fails.

[Demo video](https://youtu.be/EEAHi7F3IZc) · [Results](../README.md#test-results) · [Design](design.md)

## The problem

On many Bittensor subnets, validators send requests to miners over HTTP and score the replies. Those scores decide what the miner earns.

A miner who updates by stopping and restarting misses every request that arrives in the gap. In our demo, a toy miner that takes three seconds to load missed 102 of 165 requests during one restart by hand, and none with Handover. If the new version is broken, the misses go on until someone fixes it. We have not measured what this costs a real miner in earnings.

Moving to another server adds a second risk. The miner's address is on the chain, and after a change most subnets block another one for a while: about ten minutes on 138 of 146 live subnets on 27 December 2026 ([count it again](../scripts/address_limits.py)). So going back is slow. Validators also re-read the address in their own time, so some keep calling the old server after a good move.

## What the miner gets

`handover update` changes the code. `handover takeover` changes the server. Before the switch, the new version has to answer copies of real requests. If it crashes, returns errors or refuses them, the old version stays.

## Why not a proxy and a script?

Handover is also a proxy, and it adds about a millisecond to each request. A miner could build part of it with nginx and a health check. Handover adds the parts that belong to Bittensor: it tests with real signed requests, waits for the chain's limit before it changes the address, and tracks which validators have moved before the old server stops.

## Proof so far

We took one miner on public testnet through a good update, a deliberately broken update and a move between two servers. Three validators that we ran sent 7,092 requests over the internet.

- No request failed because of an update or the move.
- 11 were refused by the miner's own replay check, which [does the same without Handover](../README.md#the-11-refused-requests).

What this does not prove yet: there are no outside users and no mainnet results.

## Who it is for first

Someone who runs one or more miners alone, on a subnet whose validators call miners over HTTP, and who updates by stopping and restarting. Setup is one small file and one last restart by hand. The miner's code stays the same.

Miners that submit models or commitments instead of answering requests are not a fit.

## How it reaches them

1. **Direct contact first.** We will ask miners in subnet channels on the Bittensor Discord what their last update cost them, and offer to stay with them through the next one. We have not contacted any yet.
2. **One subnet at a time.** We will test Handover with a subnet's published miner and share the config that works. Synth, subnet 50, is the first: its miner went through both updates and a move on a local chain, not yet on mainnet.
3. **Then the subnet's mining guide.** We will offer the subnet team a short section with the tested config and the logs.

Miners whose GPU can't hold two copies need a second server for updates, so they come later.

## First 90 days after the hackathon

| Goal | How we will know |
|---|---|
| Install with one command | Published on PyPI |
| Tested configs for five subnets | In the repo, each with its log |
| Three miners using it on mainnet | They agree to be named, or to share their logs |
| One subnet guide links to it | A public link |

## How it keeps going

The tool is free and open source, and it has no servers to pay for. The main cost is time: keeping the subnet configs working as subnets change. Alerts across many servers could become a paid add-on for larger operators. That isn't built, and nobody has been asked to pay.

## Questions a miner will ask

- **What if Handover itself stops?** Validators get no answer until it is started again, so run it under pm2 or systemd. After a crash it cleans up the old miner process and starts it again.
- **Where does the hotkey live?** On each server that runs the miner, as today. During a move it is on both. The coldkey is not needed on either.
- **Does it check that answers are good?** It sees errors and crashes. To test the answers themselves, set `check` to a command of your own.
- **Does it need a bigger server?** An update runs two copies of the miner for a short time. If they don't both fit, use a second server.

## What would help most

Introductions to miners and subnet teams willing to try it on their next update.

Built by Godswill Idolor, during the hackathon.
