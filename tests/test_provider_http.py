import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from reelforge.providers import CompatibleAPI, RankRequest


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"fixture"}]}')

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert data["model"] == "fixture"
        assert "tools" not in data
        self.send_response(200)
        self.end_headers()
        self.wfile.write(
            json.dumps({"choices": [{"message": {"content": '{"ordered_ids":[1,0]}'}}]}).encode()
        )


def test_real_local_http_adapter():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        provider = CompatibleAPI(f"http://127.0.0.1:{server.server_port}/v1", "fixture")
        assert asyncio.run(provider.capabilities())["ranking"]
        assert asyncio.run(
            provider.rank(RankRequest([{"text": "One"}, {"text": "Two"}]))
        ).ordered_ids == [1, 0]
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_provider_cancellation(monkeypatch):
    provider = CompatibleAPI("http://127.0.0.1:12345/v1", "fixture")

    async def slow(*args, **kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(provider, "_request", slow)

    async def check():
        task = asyncio.create_task(provider.rank(RankRequest([{}])))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(check())
