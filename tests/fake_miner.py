"""python fake_miner.py PORT TAG MODE   modes: ok, bad (500 on work), slowbad (500 after 1.5 s), crash (exits at once), stream,
refuse (401), v11 (checks the signature with the v11 SDK)"""
import asyncio, sys
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

port, tag, mode = int(sys.argv[1]), sys.argv[2], sys.argv[3]
if mode == "crash":
    sys.exit(3)


async def work(r):
    body = await r.body()
    if mode == "slowbad":
        await asyncio.sleep(1.5)
    if mode in ("bad", "slowbad"):
        return JSONResponse({"error": "model failed"}, 500)
    if mode == "refuse":
        return JSONResponse({"error": "not allowed"}, 401)
    if mode == "v11":
        import bittensor as bt
        me = bt.keyfiles.Keypair.create_from_uri("//Test").ss58_address
        try:
            bt.http_auth.verify(r.headers, body, method=r.method, path=r.url.path, self_hotkey_ss58=me, expected_crypto_type=bt.CRYPTO_SR25519)
        except bt.http_auth.AuthError as e:
            return JSONResponse({"error": str(e)}, 401)
    if mode == "stream":
        async def parts():
            for i in range(20):
                yield f"{tag}{i};".encode()
                await asyncio.sleep(0.1)
        return StreamingResponse(parts())
    return JSONResponse({"tag": tag, "body": body.decode(), "target": r.scope["raw_path"].decode() + "?" + r.scope["query_string"].decode(),
                         "sig": r.headers.get("x-bittensor-signature")})

uvicorn.run(Starlette(routes=[Route("/{p:path}", work, methods=["GET", "POST"])]), host="127.0.0.1", port=port, log_level="error")
