from pathlib import Path
from bridge import runtime


def test_runtime_shutdown_callback_is_optional_and_registered():
    runtime.register_shutdown_callback(None)
    assert runtime.request_shutdown() is False

    calls: list[str] = []
    runtime.register_shutdown_callback(lambda: calls.append("stop"))
    try:
        assert runtime.request_shutdown() is True
        assert calls == ["stop"]
    finally:
        runtime.register_shutdown_callback(None)


def test_service_stop_helper_sends_authenticated_shutdown(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from bridge import service_stop

    monkeypatch.setattr(service_stop, "BRIDGE_ROOT", tmp_path)
    monkeypatch.setattr(
        service_stop,
        "get_settings",
        lambda: SimpleNamespace(data_dir="/tmp/bridge-data", api_token="configured-token"),
    )
    monkeypatch.setattr(service_stop, "get_or_create_api_token", lambda *_args: "service-token")
    captured = {}

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def read(self):
            return json.dumps({"requested": True}).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["token"] = request.get_header("X-bridge-token")
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(service_stop.urllib.request, "urlopen", fake_urlopen)

    monkeypatch.chdir(tmp_path.parent)
    assert service_stop.request_shutdown() is True
    assert Path.cwd() == tmp_path
    assert captured == {
        "url": "http://127.0.0.1:8765/api/v1/bridge/shutdown",
        "method": "POST",
        "token": "service-token",
        "timeout": 5,
    }
