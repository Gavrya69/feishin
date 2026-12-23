from bridge.services import ytdlp_updates
from bridge.services.ytdlp_updates import YtDlpUpdateChecker, _is_newer, _version_key


def test_yt_dlp_numeric_version_comparison():
    assert _version_key("2026.12.12") == (2026, 12, 12)
    assert _is_newer("2026.12.13", "2026.12.12")
    assert not _is_newer("2026.12.12", "2026.12.12")
    assert not _is_newer("2026.11.23", "2026.12.12")


def test_checker_reports_update_without_installing(monkeypatch):
    monkeypatch.setattr(ytdlp_updates.importlib.metadata, "version", lambda _package: "2026.12.12")
    monkeypatch.setattr(ytdlp_updates, "_fetch_latest_version", lambda: "2026.12.24")
    checker = YtDlpUpdateChecker()

    result = checker.check_now()

    assert result["status"] == "update_available"
    assert result["installed_version"] == "2026.12.12"
    assert result["latest_version"] == "2026.12.24"
    assert result["update_available"] is True
    assert result["checked_at"]


def test_checker_reports_current_version(monkeypatch):
    monkeypatch.setattr(ytdlp_updates.importlib.metadata, "version", lambda _package: "2026.12.24")
    monkeypatch.setattr(ytdlp_updates, "_fetch_latest_version", lambda: "2026.12.24")
    checker = YtDlpUpdateChecker()

    result = checker.check_now()

    assert result["status"] == "current"
    assert result["update_available"] is False


def test_checker_handles_pypi_unavailable(monkeypatch):
    monkeypatch.setattr(ytdlp_updates.importlib.metadata, "version", lambda _package: "2026.12.12")
    def fail():
        raise OSError("network unavailable")
    monkeypatch.setattr(ytdlp_updates, "_fetch_latest_version", fail)
    checker = YtDlpUpdateChecker()

    result = checker.check_now()

    assert result["status"] == "error"
    assert result["update_available"] is None
    assert result["latest_version"] is None



def test_fetch_latest_version_reads_complete_pypi_json_larger_than_one_megabyte(monkeypatch):
    import json

    padding = "x" * (1_100_000)
    payload = json.dumps({"info": {"version": "2026.12.24"}, "padding": padding}).encode("utf-8")

    class FakeResponse:
        headers = {"Content-Length": str(len(payload))}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, size=-1):
            return payload if size < 0 else payload[:size]

    monkeypatch.setattr(ytdlp_updates, "urlopen", lambda *_args, **_kwargs: FakeResponse())
    assert ytdlp_updates._fetch_latest_version() == "2026.12.24"
