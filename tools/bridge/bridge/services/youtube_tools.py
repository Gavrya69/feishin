"""Shared yt-dlp invocation helpers for the Bridge service process."""

from __future__ import annotations

import logging
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("bridge.youtube_tools")


def read_windows_path_entries() -> list[str]:
    """Return PATH entries from the service, machine and loaded user profiles."""
    if os.name != "nt":
        return []

    try:
        import winreg
    except ImportError:
        return []

    entries: list[str] = []
    env: dict[str, str] = {key.casefold(): value for key, value in os.environ.items()}
    path_values: list[tuple[str, dict[str, str]]] = []

    def read_key(root: Any, subkey: str) -> dict[str, str]:
        values: dict[str, str] = {}
        try:
            with winreg.OpenKey(root, subkey) as key:
                index = 0
                while True:
                    try:
                        name, value, _kind = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    values[name.casefold()] = str(value)
                    index += 1
        except OSError:
            pass
        return values

    system_env = read_key(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
    )
    env.update(system_env)
    if "path" in system_env:
        path_values.append((system_env["path"], dict(env)))

    current_user_env = read_key(winreg.HKEY_CURRENT_USER, "Environment")
    current_user_env.update(read_key(winreg.HKEY_CURRENT_USER, r"Volatile Environment"))
    if "path" in current_user_env:
        expanded_env = dict(env)
        expanded_env.update(current_user_env)
        path_values.append((current_user_env["path"], expanded_env))

    try:
        hive_index = 0
        while True:
            try:
                sid = winreg.EnumKey(winreg.HKEY_USERS, hive_index)
            except OSError:
                break
            hive_index += 1
            if not sid.startswith("S-1-5-21-"):
                continue
            user_env = read_key(winreg.HKEY_USERS, sid + r"\Environment")
            volatile_env = read_key(winreg.HKEY_USERS, sid + r"\Volatile Environment")
            expanded_env = dict(env)
            expanded_env.update(user_env)
            expanded_env.update(volatile_env)
            if "path" in user_env:
                path_values.append((user_env["path"], expanded_env))
    except OSError:
        pass

    pattern = re.compile(r"%([^%]+)%")
    for raw_path, values in path_values:
        expanded = raw_path
        for _ in range(8):
            new_value = pattern.sub(lambda match: values.get(match.group(1).casefold(), match.group(0)), expanded)
            if new_value == expanded:
                break
            expanded = new_value
        entries.extend(item.strip().strip('"') for item in expanded.split(";") if item.strip())

    entries.extend(item.strip().strip('"') for item in os.environ.get("PATH", "").split(os.pathsep) if item.strip())
    unique: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        key = os.path.normcase(os.path.normpath(entry)).casefold()
        if key and key not in seen:
            seen.add(key)
            unique.append(entry)
    return unique


def find_executable_in_path_entries(entries: list[str], executable_names: tuple[str, ...]) -> str | None:
    for entry in entries:
        directory = Path(os.path.expandvars(entry.strip().strip('"').strip("'"))).expanduser()
        for name in executable_names:
            candidate = directory / name
            if candidate.is_file():
                return str(candidate.resolve())
    return None


def resolve_deno_executable(configured_path: str = "") -> str | None:
    """Find Deno in the current or interactive user's PATH, despite service isolation."""
    configured_path = (configured_path or "").strip().strip('"').strip("'")
    if configured_path:
        if configured_path.lower().startswith("deno:"):
            configured_path = configured_path.split(":", 1)[1].strip().strip('"').strip("'")
        candidate = Path(os.path.expandvars(configured_path)).expanduser()
        if candidate.is_dir():
            candidate = candidate / ("deno.exe" if os.name == "nt" else "deno")
        if candidate.is_file():
            return str(candidate.resolve())
        logger.warning("BRIDGE_YTDLP_JS_RUNTIME is set but Deno was not found at %s", configured_path)

    for name in (("deno.exe", "deno") if os.name == "nt" else ("deno",)):
        found = shutil.which(name)
        if found and Path(found).is_file():
            return str(Path(found).resolve())
    names = ("deno.exe", "deno") if os.name == "nt" else ("deno",)
    return find_executable_in_path_entries(read_windows_path_entries(), names)


def build_ytdlp_command(
    bridge_root: Path,
    *,
    proxy: str = "",
    js_runtime: str = "",
) -> list[str]:
    """Use the Bridge venv's yt-dlp and explicitly controlled auth/runtime options."""
    command = [sys.executable, "-m", "yt_dlp", "--ignore-config"]
    cookies_path = bridge_root / "cookies.txt"
    if cookies_path.exists():
        if not cookies_path.is_file():
            raise OSError(f"Ожидался файл cookies.txt, но путь не является файлом: {cookies_path}")
        try:
            with cookies_path.open("rb") as handle:
                first_byte = handle.read(1)
        except OSError as exc:
            raise OSError(f"Не удалось прочитать cookies.txt: {cookies_path}: {exc}") from exc
        if not first_byte:
            raise OSError(f"Файл cookies.txt пуст: {cookies_path}")
        command += ["--cookies", str(cookies_path.resolve())]

    if proxy and proxy.strip():
        command += ["--proxy", proxy.strip()]

    deno = resolve_deno_executable(js_runtime)
    if deno:
        command += ["--js-runtimes", f"deno:{deno}"]
    return command


def ytdlp_error_hint(stderr_text: str, cookies_path: Path, purpose: str) -> str | None:
    """Return a concise diagnosis without incorrectly asking for an existing cookie file."""
    stderr = (stderr_text or "").casefold()
    auth_markers = (
        "sign in to confirm", "use --cookies", "cookies are no longer valid",
        "confirm you're not a bot", "confirm you’re not a bot", "login required",
    )
    if any(marker in stderr for marker in auth_markers):
        if cookies_path.is_file():
            return (
                f"YouTube отклонил авторизацию при попытке {purpose}, хотя cookies.txt найден и передан yt-dlp. "
                "Повторно добавлять файл не нужно: вероятно, сессия истекла, экспорт неполный или cookies "
                "не соответствуют текущей сессии/IP. Экспортируй их заново в формате Netscape и проверь вход "
                f"в YouTube. Исходная ошибка: {stderr_text[-700:]}"
            )
        return (
            f"YouTube требует авторизацию для {purpose}, но tools/bridge/cookies.txt не найден. "
            "Экспортируй cookies в формате Netscape и положи файл рядом с .env. "
            f"Исходная ошибка: {stderr_text[-700:]}"
        )

    format_markers = (
        "requested format is not available", "only images are available",
        "nsig extraction failed", "challenge solving failed", "javascript challenge",
        "no supported javascript runtime", "js challenge",
    )
    if any(marker in stderr for marker in format_markers):
        return (
            f"yt-dlp не получил доступные медиаформаты для {purpose}. Это не обязательно проблема cookies: "
            "частая причина — устаревший yt-dlp или неразрешённая JavaScript-проверка YouTube. "
            "Останови Bridge и выполни tools/bridge/scripts/update-yt-dlp.ps1. Для актуального YouTube extractor "
            "также требуется Deno 2.3+; при нестандартном расположении укажи BRIDGE_YTDLP_JS_RUNTIME в .env. "
            f"Исходная ошибка: {stderr_text[-700:]}"
        )
    return None
