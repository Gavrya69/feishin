"""Shared, deterministic yt-dlp command/runtime configuration for Bridge."""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger("bridge.youtube_tools")

# Runtime preference follows upstream recommendations. Node is intentionally
# supported as a first-class alternative: Bridge must not require Deno alone.
_RUNTIME_SPECS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("deno", ("deno.exe", "deno")),
    ("node", ("node.exe", "node")),
    ("quickjs", ("qjs.exe", "qjs")),
)
_MINIMUM_VERSIONS = {"deno": (2, 3, 0), "node": (22, 0, 0)}


def read_windows_path_entries() -> list[str]:
    """Return PATH entries from Bridge, machine PATH and loaded user profiles."""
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


def _runtime_kind(path: str) -> str | None:
    name = Path(path).name.casefold()
    if name in {"deno", "deno.exe"}:
        return "deno"
    if name in {"node", "node.exe"}:
        return "node"
    if name in {"qjs", "qjs.exe"}:
        return "quickjs"
    return None


def _version_tuple(value: str) -> tuple[int, ...] | None:
    match = re.search(r"(?<!\d)(\d+)\.(\d+)\.(\d+)(?!\d)", value)
    return tuple(int(part) for part in match.groups()) if match else None


def _probe_runtime(kind: str, path: str) -> str | None:
    """Return a supported runtime version; reject stale or unlaunchable binaries."""
    try:
        result = subprocess.run(
            [path, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    output = "\n".join(part for part in (result.stdout, result.stderr) if part).strip()

    if kind in {"deno", "node"}:
        version = _version_tuple(output)
        if not version or version < _MINIMUM_VERSIONS[kind]:
            return None
        if kind == "deno" and not re.search(r"\bdeno\b", output, re.IGNORECASE):
            return None
        if kind == "node" and not re.search(r"\bnode(?:\.js)?\b|^v?\d+\.\d+\.\d+", output, re.IGNORECASE | re.MULTILINE):
            return None
        return ".".join(str(part) for part in version[:3])

    # QuickJS runtimes have two common version styles. The original QuickJS
    # uses a date; QuickJS-NG uses a semantic version and supports all releases.
    if kind == "quickjs":
        if re.search(r"quickjs-ng", output, re.IGNORECASE):
            return output.splitlines()[0][:100]
        date_match = re.search(r"(\d{4})-(\d{2})-(\d{2})", output)
        if date_match:
            date = tuple(int(part) for part in date_match.groups())
            return "-".join(f"{part:02d}" for part in date) if date >= (2023, 12, 9) else None
    return None


def _runtime_candidates(configured: str) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    configured = (configured or "").strip().strip('"').strip("'")

    if configured:
        kind: str | None = None
        raw_path = configured
        prefix, separator, remainder = configured.partition(":")
        if separator and prefix.casefold() in {"deno", "node", "quickjs"}:
            kind, raw_path = prefix.casefold(), remainder.strip().strip('"').strip("'")

        if raw_path and (shutil.which(raw_path) or Path(os.path.expandvars(raw_path)).expanduser().exists()):
            located = shutil.which(raw_path)
            candidate = located or str(Path(os.path.expandvars(raw_path)).expanduser())
            path = Path(candidate)
            if path.is_dir():
                for runtime_kind, names in _RUNTIME_SPECS:
                    if kind and runtime_kind != kind:
                        continue
                    for name in names:
                        file_path = path / name
                        if file_path.is_file():
                            candidates.append((runtime_kind, str(file_path.resolve())))
            elif path.is_file():
                inferred = kind or _runtime_kind(str(path))
                if inferred:
                    candidates.append((inferred, str(path.resolve())))
                else:
                    logger.warning("BRIDGE_YTDLP_JS_RUNTIME must name deno, node or qjs; got %s", raw_path)
        else:
            logger.warning("BRIDGE_YTDLP_JS_RUNTIME does not point to an existing supported runtime: %s", configured)

    path_entries = read_windows_path_entries()
    # Prefer the process PATH, then machine/loaded-user PATH. Preserve runtime
    # preference so Deno is used when available, otherwise Node, then QuickJS.
    for kind, names in _RUNTIME_SPECS:
        for name in names:
            located = shutil.which(name)
            if located and Path(located).is_file():
                candidates.append((kind, str(Path(located).resolve())))
        found = find_executable_in_path_entries(path_entries, names)
        if found:
            candidates.append((kind, found))

    result: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for kind, path in candidates:
        key = (kind, os.path.normcase(os.path.normpath(path)).casefold())
        if key not in seen:
            seen.add(key)
            result.append((kind, path))
    return result


@lru_cache(maxsize=8)
def resolve_ytdlp_js_runtime(configured_path: str = "") -> tuple[str, str, str] | None:
    """Resolve a supported runtime for yt-dlp; Deno is recommended, not mandatory."""
    for kind, path in _runtime_candidates(configured_path):
        version = _probe_runtime(kind, path)
        if version:
            return kind, path, version
        logger.debug("Skipping unavailable or unsupported yt-dlp runtime: %s", path)
    return None


def describe_ytdlp_js_runtime(configured_path: str = "") -> str:
    runtime = resolve_ytdlp_js_runtime(configured_path)
    if runtime:
        kind, path, version = runtime
        label = "QuickJS" if kind == "quickjs" else kind.capitalize()
        return f"{label} {version}: {path}"
    return (
        "Совместимый JavaScript runtime не найден. Для актуального yt-dlp нужен Deno 2.3+ "
        "или Node.js 22+ (также поддерживается QuickJS). Deno не обязателен. "
        "Установи Node.js 22+ либо укажи BRIDGE_YTDLP_JS_RUNTIME=node:C:/path/to/node.exe в tools/bridge/.env."
    )


def build_ytdlp_command(
    bridge_root: Path,
    *,
    proxy: str = "",
    js_runtime: str = "",
) -> list[str]:
    """Use Bridge's pinned yt-dlp, explicit cookies/proxy and a detected JS runtime."""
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

    runtime = resolve_ytdlp_js_runtime(js_runtime)
    if runtime:
        kind, path, _version = runtime
        command += ["--js-runtimes", f"{kind}:{path}"]
    return command


def ytdlp_error_hint(
    stderr_text: str,
    cookies_path: Path,
    purpose: str,
    js_runtime: str = "",
) -> str | None:
    """Give actionable diagnostics while distinguishing auth from JS challenges."""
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
        "no supported javascript runtime", "js challenge", "signature extraction failed",
    )
    if any(marker in stderr for marker in format_markers):
        runtime = resolve_ytdlp_js_runtime(js_runtime)
        if not runtime:
            diagnosis = describe_ytdlp_js_runtime(js_runtime)
        else:
            kind, path, version = runtime
            diagnosis = (
                f"Совместимый JavaScript runtime обнаружен ({kind} {version}: {path}), но yt-dlp всё равно "
                "не получил форматы. Проверь предупреждения yt-dlp выше в журнале; возможны изменения YouTube, "
                "ограничения доступа, cookies или сетевой прокси."
            )
        return (
            f"yt-dlp не получил доступные медиаформаты для {purpose}. Это не обязательно проблема cookies. {diagnosis} "
            f"Исходная ошибка: {stderr_text[-1000:]}"
        )
    return None


def _print_runtime_check() -> int:
    """CLI used by the updater so PowerShell and Bridge share one detection path."""
    configured = ""
    try:
        from bridge.config import get_settings
        configured = get_settings().ytdlp_js_runtime
    except Exception:
        configured = os.environ.get("BRIDGE_YTDLP_JS_RUNTIME", "")
    runtime = resolve_ytdlp_js_runtime(configured)
    if runtime:
        kind, path, version = runtime
        print(f"JS runtime ready: {kind} {version} ({path})")
        return 0
    print(describe_ytdlp_js_runtime(configured))
    return 2


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--check-runtime":
        raise SystemExit(_print_runtime_check())
    print("Usage: python -m bridge.services.youtube_tools --check-runtime")
    raise SystemExit(2)
