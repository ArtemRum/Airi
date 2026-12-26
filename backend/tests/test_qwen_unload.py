"""Тест выгрузки единственного native-контекста Qwen3-TTS runtime."""

import importlib
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

RUNTIME_DIR = Path(__file__).resolve().parents[2] / "tts-runtime"
if str(RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(RUNTIME_DIR))
qwen_ggml_service = importlib.import_module("qwen_ggml_service")


class FakeContext:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_unload_runtime_releases_context_and_references() -> None:
    context = FakeContext()
    qwen_ggml_service._tts = context
    qwen_ggml_service._runtime_mode = "base"
    qwen_ggml_service._talker_path = Path("talker.gguf")
    qwen_ggml_service._codec_path = Path("codec.gguf")
    qwen_ggml_service._voice_refs.clear()
    qwen_ggml_service._voice_refs["standard"] = object()

    qwen_ggml_service._unload_runtime()

    assert context.closed is True
    assert qwen_ggml_service._tts is None
    assert qwen_ggml_service._runtime_mode is None
    assert qwen_ggml_service._talker_path is None
    assert qwen_ggml_service._codec_path is None
    assert qwen_ggml_service._voice_refs == {}


def test_unload_runtime_is_idempotent() -> None:
    qwen_ggml_service._tts = None
    qwen_ggml_service._runtime_mode = None
    qwen_ggml_service._unload_runtime()
    assert qwen_ggml_service._tts is None


def _request(url: str, *, method: str = "POST") -> tuple[int, dict]:
    request = urllib.request.Request(
        url,
        data=json.dumps({}).encode() if method == "POST" else None,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_unload_and_health_http_endpoints() -> None:
    context = FakeContext()
    qwen_ggml_service._tts = context
    qwen_ggml_service._runtime_mode = "base"
    qwen_ggml_service._user_requests_pending = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), qwen_ggml_service.QwenHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, body = _request(f"{base}/unload")
        assert status == 200 and body["status"] == "unloaded"
        assert context.closed is True

        status, body = _request(f"{base}/unload")
        assert status == 200 and body["status"] == "idle"

        status, body = _request(f"{base}/health", method="GET")
        assert status == 200
        assert body["status"] == "ok"
        assert body["model_loaded"] is False

        qwen_ggml_service._tts = FakeContext()
        qwen_ggml_service._runtime_mode = "base"
        qwen_ggml_service._synthesis_lock.acquire()
        try:
            status, body = _request(f"{base}/unload")
            assert status == 409 and body["status"] == "busy"
            assert qwen_ggml_service._tts is not None
        finally:
            qwen_ggml_service._synthesis_lock.release()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        qwen_ggml_service._tts = None
        qwen_ggml_service._runtime_mode = None
        qwen_ggml_service._user_requests_pending = 0
