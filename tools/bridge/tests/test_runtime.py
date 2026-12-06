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
