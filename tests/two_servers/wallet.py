"""Writes the dev miner key as a normal wallet file, for the old SDK and for handover."""
import bittensor as bt
k = bt.Keypair.create_from_uri("//Miner")
w = bt.Wallet(name="miner", hotkey="default", path="/wallets")
w.set_hotkey(k, encrypt=False, overwrite=True)
w.set_coldkeypub(k, overwrite=True)
