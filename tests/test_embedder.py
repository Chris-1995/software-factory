import json
import socket
import threading

import pytest

from software_factory.kb import embedder as embedder_module
from software_factory.kb.embedder import Embedder


def _serve(socket_path, reply):
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(socket_path))
    server.listen(4)

    def run():
        try:
            while True:
                conn, _ = server.accept()
                with conn:
                    data = b""
                    while b"\n" not in data:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    request = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
                    conn.sendall(json.dumps({"vectors": reply(request)}).encode() + b"\n")
        except OSError:
            pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return server, thread


def test_embedder_uses_shared_service(tmp_path, monkeypatch):
    sock = tmp_path / "embed.sock"
    requests = []

    def reply(request):
        requests.append(request)
        width = len(request["prefix"]) + len(request["texts"][0])
        return [[float(width)] for _ in request["texts"]]

    server, _thread = _serve(sock, reply)
    try:
        cfg = {
            "model": "x",
            "dim": 2,
            "model_cache": str(tmp_path),
            "embed_socket": str(sock),
            "prefix_query": "query: ",
            "prefix_passage": "passage: ",
        }
        embedder = Embedder(cfg)
        monkeypatch.setattr(embedder, "_ensure", lambda: pytest.fail("local model loaded"))
        assert embedder.query("hallo") == [12.0]  # "query: " has 7 chars, plus 5
        assert embedder.passages(["a", "b"]) == [[10.0], [10.0]]
        assert requests[0]["texts"] == ["hallo"]
        assert requests[1]["prefix"] == "passage: "
    finally:
        server.close()


def test_embedder_falls_back_when_service_is_missing(tmp_path, monkeypatch):
    class FakeModel:
        def embed(self, texts, batch_size=8):
            for text in texts:
                yield [float(len(text))]

    cfg = {
        "model": "x",
        "dim": 2,
        "model_cache": str(tmp_path),
        "embed_socket": str(tmp_path / "fehlt.sock"),
        "embed_timeout_seconds": 1,
        "prefix_query": "q: ",
    }
    embedder = Embedder(cfg)
    monkeypatch.setattr(embedder, "_ensure", lambda: FakeModel())
    assert embedder.query("abc") == [6.0]
