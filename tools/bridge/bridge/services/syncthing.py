from __future__ import annotations

from typing import Any
import time

import httpx

from bridge.config import Settings


_STATUS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_STATUS_CACHE_TTL = 10.0
_SPEED_SAMPLES: dict[str, tuple[float, int, int]] = {}


class SyncthingClient:
    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.syncthing_url
        self.api_key = settings.syncthing_api_key
        self.timeout = settings.syncthing_timeout

    async def _get(self, client: httpx.AsyncClient, endpoint: str, **params: str) -> Any:
        response = await client.get(f"{self.base_url}/rest/{endpoint}", params=params)
        response.raise_for_status()
        return response.json()

    async def overview(self) -> dict[str, Any]:
        if not self.api_key:
            return {"state": "not_configured", "message": "Syncthing API key is not configured", "cached": False}

        cached = _STATUS_CACHE.get(self.base_url)
        if cached and time.monotonic() - cached[0] < _STATUS_CACHE_TTL:
            return {**cached[1], "cached": True}

        headers = {"X-API-Key": self.api_key}
        try:
            async with httpx.AsyncClient(headers=headers, timeout=self.timeout) as client:
                system, configured_folders, connections, configured_devices, version_info = await self._fetch_base(client)
                folder_states = await self._fetch_folders(client, configured_folders)
                recent_changes = await self._fetch_recent_changes(client)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            return self._remember({
                "state": "offline",
                "message": "Syncthing API is unavailable or returned an invalid response",
                "error_type": type(exc).__name__,
            })

        device_names = {
            str(device.get("deviceID")): str(device.get("name") or "")
            for device in configured_devices
            if device.get("deviceID")
        }
        devices = []
        total_in = 0
        total_out = 0
        # Актуальный Syncthing возвращает устройства внутри поля "connections".
        for device_id, info in (connections.get("connections") or connections.get("devices") or {}).items():
            total_in += int(info.get("inBytesTotal", 0) or 0)
            total_out += int(info.get("outBytesTotal", 0) or 0)
            devices.append({
                "id": device_id,
                "name": device_names.get(device_id) or None,
                "connected": bool(info.get("connected", False)),
                "address": info.get("address"),
                "client_version": info.get("clientVersion"),
                "in_bytes_total": info.get("inBytesTotal"),
                "out_bytes_total": info.get("outBytesTotal"),
            })

        errors = [folder for folder in folder_states if folder["state"] == "error" or folder.get("pull_errors", 0) > 0]
        pending = [
            folder for folder in folder_states
            if folder.get("state") != "paused"
            and (
                (folder.get("need_items") or 0) > 0
                or (folder.get("need_bytes") or 0) > 0
                or folder.get("state") not in ("idle", "unknown")
            )
        ]
        paused = any(folder["state"] == "paused" for folder in folder_states)
        if errors:
            state = "error"
        elif pending:
            state = "syncing"
        elif paused:
            state = "paused"
        else:
            state = "synced"

        now = time.monotonic()
        previous = _SPEED_SAMPLES.get(self.base_url)
        download_speed = upload_speed = 0.0
        if previous:
            elapsed = now - previous[0]
            if elapsed > 0:
                download_speed = max(0.0, (total_in - previous[1]) / elapsed)
                upload_speed = max(0.0, (total_out - previous[2]) / elapsed)
        _SPEED_SAMPLES[self.base_url] = (now, total_in, total_out)

        return self._remember({
            "state": state,
            "my_id": system.get("myID"),
            "version": version_info.get("version"),
            "start_time": system.get("startTime"),
            "devices": devices,
            "folders": folder_states,
            "speed": {"download": download_speed, "upload": upload_speed},
            "recent_changes": recent_changes,
            "summary": {
                "folder_count": len(folder_states),
                "connected_devices": sum(device["connected"] for device in devices),
                "pending_items": sum(folder.get("need_items") or 0 for folder in folder_states),
                "pending_bytes": sum(folder.get("need_bytes") or 0 for folder in folder_states),
            },
        })

    def _remember(self, result: dict[str, Any]) -> dict[str, Any]:
        _STATUS_CACHE[self.base_url] = (time.monotonic(), result)
        return {**result, "cached": False}

    async def _fetch_recent_changes(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        try:
            events = await self._get(client, "events", since="0", limit="100")
        except (httpx.HTTPError, ValueError, KeyError):
            return []
        if not isinstance(events, list):
            return []

        allowed = {
            "LocalChangeDetected", "RemoteChangeDetected", "ItemStarted", "ItemFinished",
            "StateChanged", "DeviceConnected", "DeviceDisconnected",
        }
        result: list[dict[str, Any]] = []
        for event in reversed(events):
            if not isinstance(event, dict) or event.get("type") not in allowed:
                continue
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            path = data.get("item") or data.get("path") or data.get("folder")
            result.append({
                "type": str(event.get("type")),
                "path": str(path) if path else None,
                "time": str(event.get("time")) if event.get("time") else None,
            })
            if len(result) >= 20:
                break
        return result

    async def _fetch_base(self, client: httpx.AsyncClient) -> tuple[dict, list, dict, list, dict]:
        # Базовые сведения запрашиваются параллельно; статистика папок — после получения ID.
        import asyncio

        system_task = self._get(client, "system/status")
        folders_task = self._get(client, "config/folders")
        connections_task = self._get(client, "system/connections")
        devices_task = self._get(client, "config/devices")
        version_task = self._get(client, "system/version")
        system, folders, connections, devices, version = await asyncio.gather(
            system_task, folders_task, connections_task, devices_task, version_task
        )
        if (
            not isinstance(system, dict)
            or not isinstance(folders, list)
            or not isinstance(connections, dict)
            or not isinstance(devices, list)
            or not isinstance(version, dict)
        ):
            raise ValueError("Unexpected Syncthing response shape")
        return system, folders, connections, devices, version

    async def _fetch_folders(self, client: httpx.AsyncClient, configured_folders: list) -> list[dict]:
        import asyncio

        async def get_one(folder: dict) -> dict:
            folder_id = str(folder.get("id", ""))
            label = str(folder.get("label") or folder_id)
            if not folder_id:
                return {"id": "", "label": label, "state": "error", "error": "Folder has no ID"}
            try:
                status = await self._get(client, "db/status", folder=folder_id)
                if not isinstance(status, dict):
                    raise ValueError("Unexpected folder status response")
                return {
                    "id": folder_id,
                    "label": label,
                    "state": status.get("state", "unknown"),
                    "need_items": int(status.get("needTotalItems", status.get("needItems", 0)) or 0),
                    "need_bytes": int(status.get("needBytes", 0) or 0),
                    "global_items": int(status.get("globalTotalItems", status.get("globalItems", 0)) or 0),
                    "global_bytes": int(status.get("globalBytes", 0) or 0),
                    "in_sync_files": int(status.get("inSyncFiles", status.get("inSyncItems", 0)) or 0),
                    "in_sync_bytes": int(status.get("inSyncBytes", 0) or 0),
                    "state_changed": status.get("stateChanged"),
                    "pull_errors": int(status.get("pullErrors", status.get("errors", 0)) or 0),
                }
            except (httpx.HTTPError, ValueError) as exc:
                return {"id": folder_id, "label": label, "state": "error", "error": type(exc).__name__}

        return await asyncio.gather(*(get_one(folder) for folder in configured_folders))
