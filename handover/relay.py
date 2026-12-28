"""The front door. Passes signed requests through byte for byte and resends to the fallback when the miner fails."""
import asyncio
import time
from collections import Counter

import httpx
from starlette.responses import Response, StreamingResponse

HOP = {b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization", b"te", b"trailer",
       b"transfer-encoding", b"upgrade"}
VIA = b"x-handover-via"
CALLERS = (b"x-bittensor-hotkey", b"bt_header_dendrite_hotkey")   # v11 and v10 SDK


class Trial:
    """Sends copies of real requests to a miner that is not in charge yet, and throws its answers away."""
    MAX_OPEN = 8

    def __init__(self, url, timeout):
        self.url, self.timeout = url, timeout
        self.good = self.bad = self.bad_in_a_row = 0
        self.tasks = set()

    def copy(self, relay, request, body, live):
        if len(self.tasks) < self.MAX_OPEN:
            t = asyncio.create_task(self._run(relay, request, body, live))
            self.tasks.add(t)
            t.add_done_callback(self.tasks.discard)

    async def _run(self, relay, request, body, live):
        ok = False
        try:
            async with asyncio.timeout(self.timeout):
                up = await relay._send(self.url, request, body)
                try:
                    async for _ in up.aiter_raw():
                        pass
                    if 400 <= up.status_code < 500 and not 0 < await live < 400:
                        return              # the live miner did not accept this caller either
                    ok = up.status_code < 400
                finally:
                    await up.aclose()
        except (httpx.HTTPError, TimeoutError):
            pass
        self.good += ok
        self.bad += not ok
        self.bad_in_a_row = 0 if ok else self.bad_in_a_row + 1

    def close(self):
        for t in list(self.tasks):
            t.cancel()


class Relay:
    def __init__(self, first_byte_timeout=0.0, max_failures=3):
        self.primary = None
        self.trial = None
        self.fallback = None
        self.max_failures = max_failures
        self.failures = 0               # in a row, on the primary
        self.good = 0                   # answered by the primary since the last switch
        self.on_revert = None           # called once when the primary is given up
        self.revert_allowed = False
        self.seen = {}                  # caller hotkey -> last request answered by the primary
        self.last_failure = 0.0
        self.inflight = Counter()
        self.stats = Counter()
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(None, connect=5, read=first_byte_timeout or None),
            limits=httpx.Limits(max_connections=None, max_keepalive_connections=100), trust_env=False)

    def point(self, primary, fallback=None, revert=False):
        self.primary, self.fallback, self.revert_allowed, self.failures, self.good = primary, fallback, revert, 0, 0

    async def _send(self, base, request, body):
        s = request.scope
        path = s.get("raw_path") or s["path"].encode()
        if s["query_string"]:
            path += b"?" + s["query_string"]
        headers = [(k, v) for k, v in request.headers.raw if k not in HOP and k not in (b"host", b"content-length", VIA)]
        headers.append((VIA, b"1"))
        req = self.client.build_request(request.method, httpx.URL(base).copy_with(raw_path=path),
                                        headers=headers, content=body)
        return await self.client.send(req, stream=True)

    def _failed(self, base):
        if base != self.primary:
            return
        self.failures += 1
        self.last_failure = time.time()
        if self.revert_allowed and self.fallback and self.failures >= self.max_failures:
            self.point(self.fallback)
            self.stats["reverts"] += 1
            if self.on_revert:
                self.on_revert()

    async def handle(self, request):
        body = await request.body()
        self.stats["requests"] += 1
        live = asyncio.get_running_loop().create_future()       # the status the caller gets
        if self.trial and VIA not in dict(request.headers.raw):
            self.trial.copy(self, request, body, live)
        try:
            r = await self._answer(request, body)
            live.set_result(r.status_code)
            return r
        finally:
            if not live.done():
                live.set_result(0)

    async def _answer(self, request, body):
        targets = [t for t in (self.primary, self.fallback) if t]
        for i, base in enumerate(targets):
            last = i == len(targets) - 1
            self.inflight[base] += 1
            try:
                up = await self._send(base, request, body)
            except httpx.HTTPError:
                self.inflight[base] -= 1
                self._failed(base)
                continue
            if up.status_code >= 500:
                self._failed(base)
                if not last:
                    await up.aclose()
                    self.inflight[base] -= 1
                    continue
            elif base == self.primary:
                self.failures = 0
                self.good += up.status_code < 400
            if i:
                self.stats["rescued" if up.status_code < 500 else "failed"] += 1
            elif up.status_code >= 500:
                self.stats["failed"] += 1
            if i == 0 and up.status_code < 400 and VIA not in dict(request.headers.raw):
                for h in CALLERS:
                    who = request.headers.get(h.decode())
                    if who:
                        self.seen[who] = time.time()
            return self._stream(up, base)
        self.stats["failed"] += 1
        return Response("no miner is answering", 503)

    def _stream(self, up, base):
        async def chunks():
            try:
                async for c in up.aiter_raw():
                    yield c
            finally:
                await up.aclose()
                self.inflight[base] -= 1
        r = StreamingResponse(chunks(), up.status_code)
        r.raw_headers = [(k.lower(), v) for k, v in up.headers.raw if k.lower() not in HOP]
        return r
