import asyncio
import httpx

from bridge.config import Settings
from bridge.services.syncthing import SyncthingClient


class FakeAsyncClient:
    def __init__(self, **kwargs):
        self.headers = kwargs.get("headers", {})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get(self, url, params=None):
        endpoint = url.removeprefix("http://127.0.0.1:8384/rest/")
        responses = {
            "system/status": {"myID": "GAVRYAID-LOCAL", "startTime": "2026-01-01T00:00:00Z"},
            "config/folders": [{"id": "music", "label": "Music"}],
            "system/connections": {
                "connections": {
                    "PHONEID-REMOTE": {
                        "connected": True,
                        "address": "tcp://192.0.2.10:22000",
                        "clientVersion": "v1.29.0",
                        "inBytesTotal": 10,
                        "outBytesTotal": 20,
                    }
                }
            },
            "config/devices": [
                {"deviceID": "GAVRYAID-LOCAL", "name": "Gavrya"},
                {"deviceID": "PHONEID-REMOTE", "name": "Phone"},
            ],
            "system/version": {"version": "v1.29.0"},
            "events/disk": [
                {
                    "id": 101,
                    "type": "LocalChangeDetected",
                    "time": "2026-12-03T16:25:14+03:00",
                    "data": {
                        "action": "updated", "type": "file", "folder": "music",
                        "label": "Music", "path": r"Music\ATL - Весь в отца.mp3",
                    },
                },
                {
                    "id": 102,
                    "type": "RemoteChangeDetected",
                    "time": "2026-12-03T17:17:07+03:00",
                    "data": {
                        "action": "deleted", "type": "file", "folder": "music",
                        "label": "Music", "path": r"Music\old-track.mp3", "modifiedBy": "PHONEID",
                    },
                },
            ],
            "db/status": {
                "state": "syncing",
                "needTotalItems": 3,
                "needBytes": 2048,
                "globalTotalItems": 50,
                "globalBytes": 4096,
                "inSyncFiles": 47,
                "inSyncBytes": 2048,
                "pullErrors": 0,
                "stateChanged": "2026-01-01T00:00:00Z",
            },
        }
        response = httpx.Response(200, json=responses[endpoint], request=httpx.Request("GET", url))
        return response


def test_syncthing_overview_parses_current_api(monkeypatch):
    from bridge.services import syncthing

    syncthing._STATUS_CACHE.clear()
    monkeypatch.setattr("bridge.services.syncthing.httpx.AsyncClient", FakeAsyncClient)
    settings = Settings(
        BRIDGE_SYNCTHING_URL="http://127.0.0.1:8384",
        BRIDGE_SYNCTHING_API_KEY="secret",
    )
    result = asyncio.run(SyncthingClient(settings).overview())
    assert result["state"] == "syncing"
    assert result["version"] == "v1.29.0"
    assert result["devices"][0]["name"] == "Phone"
    assert result["devices"][0]["connected"] is True
    assert result["folders"][0]["need_items"] == 3
    assert result["summary"]["pending_bytes"] == 2048
    assert result["recent_changes"][0] == {
        "id": 102,
        "device": "Phone",
        "action": "deleted",
        "item_type": "file",
        "folder": "Music",
        "path": "Music\\old-track.mp3",
        "time": "2026-12-03T17:17:07+03:00",
    }
    assert result["recent_changes"][1]["device"] == "Gavrya"
    cached = asyncio.run(SyncthingClient(settings).overview())
    assert cached["cached"] is True


def test_syncthing_without_key_is_not_configured():
    settings = Settings(BRIDGE_SYNCTHING_API_KEY="")
    result = asyncio.run(SyncthingClient(settings).overview())
    assert result["state"] == "not_configured"
