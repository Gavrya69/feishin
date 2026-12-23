# Feishin Bridge

Локальный backend для web-версии Feishin. Bridge предоставляет редактирование тегов, статус Syncthing и интеграцию YouTube. Метаданные каналов и видео получает через YouTube Data API v3; `yt-dlp` используется для загрузки аудио в отдельный локальный кэш и для резервного извлечения списка публикаций, когда API не возвращает uploads-плейлист.

## Пути и данные

Все данные Bridge хранятся в `tools/bridge`:

- `.env` — локальные параметры и секреты;
- `.venv` — отдельное Python-окружение;
- `data/bridge.sqlite3` — база данных;
- `data/api-token.txt` — API-токен Bridge;
- `data/cache/youtube/` — аудиокэш, не индексируемый Navidrome;
- `data/backups/` — резервные копии до изменения тегов;
- `data/logs/` — журналы Bridge, консоли и службы.

Не добавляй `.env`, `cookies.txt`, `api-token.txt`, SQLite, кэш или логи в Git. `cookies.txt` при необходимости положи рядом с `.env`; файл игнорируется Git и передаётся `yt-dlp`, если существует.

## Настройка

После первого запуска открой `tools/bridge/.env`. Пример:

```dotenv
BRIDGE_MUSIC_ROOTS=music=C:/Users/Admin/Music,downloads=D:/Music
BRIDGE_SYNCTHING_URL=http://127.0.0.1:8384
BRIDGE_SYNCTHING_API_KEY=твой_api_ключ_syncthing
YOUTUBE_API_TOKEN=твой_ключ_YouTube_Data_API
```

`BRIDGE_MUSIC_ROOTS` перечисляет папки, в которых Bridge разрешено читать/изменять файлы. Формат `id=путь,id2=путь2`; ID корней должны быть уникальными. Если `BRIDGE_API_TOKEN` не задан, Bridge создаёт случайный токен в `data/api-token.txt`. Не публикуй этот токен.

Для запросов `/api/v1/*` нужен заголовок `X-Bridge-Token`; `/health` открыт для проверки доступности. Публичные renderer-маршруты YouTube/тегов ограничены `BRIDGE_ALLOWED_ORIGINS`. По умолчанию API слушает `127.0.0.1:8765`; не выставляй его в LAN или Интернет.

## Запуск в терминале

Из корня проекта Feishin:

```powershell
.\tools\bridge\start.ps1
.\tools\bridge\status.ps1
.\tools\bridge\stop.ps1
```

При первом запуске `start.ps1` подготавливает `.venv` и `.env.example`, после чего попросит настроить `.env` и повторить запуск. Для отладки в текущем терминале используй `run.ps1`; остановка — `Ctrl+C`.

## Windows Service (рекомендуемый способ)

Bridge регистрируется отдельной службой Windows через WinSW 2.x. Caddy (`tools\caddy\caddy.exe`) остаётся веб-сервером Feishin и не используется как service-wrapper. Открой PowerShell **от имени администратора** в корне проекта:

```powershell
.\tools\bridge\scripts\install-service.ps1
```

Если подходящий WinSW не обнаружен среди существующих служб, установщик автоматически скачает официальный WinSW v2.14.2 x64 с GitHub Releases и проверит SHA-256 перед использованием. Поэтому отдельный `CaddyService.exe` не требуется. При ручном/офлайн-установочном сценарии можно передать путь к скачанному WinSW: `-WinSWPath 'C:\path\to\WinSW-x64.exe'`. Не передавай в этот параметр `tools\caddy\caddy.exe`.

Служба называется `FeishinBridge` (отображаемое имя — `Feishin Bridge`). Для управления остаются те же команды `start.ps1`, `stop.ps1` и `status.ps1`; они определяют, установлен ли сервис. Удаление службы, при котором база, настройки и кэш сохраняются:

```powershell
.\tools\bridge\scripts\remove-service.ps1
```

Чтобы восстановить пользовательский VBS-автозапуск после удаления службы, добавь `-RestoreUserAutostart`. Старый автозапуск не следует устанавливать параллельно с `FeishinBridge`.

WinSW по умолчанию использует `LocalSystem`. Если музыка находится в пользовательских или сетевых каталогах, назначь службе пользователя, имеющего к ним доступ; для сетевых ресурсов используй UNC-пути. Состояние службы и журналы wrapper смотри в `data/logs/service/`; основной лог Bridge — `data/logs/bridge.log`.

## Автоматическая проверка YouTube-каналов

В Feishin открой YouTube → Кэш. Настройки применяются автоматически:

- `Автоматическая проверка каналов` — включить/отключить плановый проход;
- `Интервал проверки, часов` — 1–168, по умолчанию 6;
- `Задержка после запуска Bridge, секунд` — 0–3600, по умолчанию 30.

После задержки Bridge обновляет метаданные последних `N` публикаций (`quick_refresh_limit`), затем повторяет проход через указанный интервал после завершения предыдущего. Аудио при плановой проверке не скачивается. Уже активное ручное обновление не прерывается; планировщик пробует позже.

Другие параметры кэша: хранение аудио 7 дней, предзагрузка 3 элементов очереди, лимит 10 GiB, уведомления о кэшировании, ограничение первого импорта (`0` означает все публикации), и предел короткого обновления.

Для команды «Скачать MP3» Bridge преобразует уже закэшированное аудио через `ffmpeg` (кодек LAME, 192 кбит/с), ищет метаданные записи через MusicBrainz и добавляет найденные поля в ID3-теги скачиваемого MP3. Ищутся название, исполнитель, альбом, дата выпуска и доступные дополнительные поля релиза. Поиск выполняется только при скачивании и ограничен правилами MusicBrainz — не более одного запроса в секунду, с информативным User-Agent.

Feishin показывает отдельные уведомления «Ищу музыкальные теги», «Записываю теги и готовлю MP3» и итог поиска. При отсутствии надёжного совпадения или недоступности MusicBrainz скачивание не отменяется: в файл записываются базовые теги из названия YouTube, а в комментарии сохраняются исходная ссылка и канал. Чтобы не назначать неверные теги ремиксам и каверам, автоматическое совпадение принимается только при достаточном сходстве названия, исполнителя и длительности; иначе используется базовый вариант.

Bridge ищет FFmpeg в PATH процесса, а также в системном и загруженных пользовательских PATH в реестре Windows. Если служба всё равно не находит пользовательскую установку, укажи полный путь в `tools/bridge/.env`: `BRIDGE_FFMPEG_PATH=C:/ffmpeg/bin/ffmpeg.exe`, затем перезапусти Bridge. Скачивание недоступно, пока видео не закэшировано.

В этом же окне есть параметры журнала Bridge, которые также применяются сразу: уровень `DEBUG`/`INFO`/`WARNING`/`ERROR`, максимальный размер активного файла (1–10 МБ) и срок хранения архивов (1–90 дней). Журнал хранится в `data/logs/bridge.log`; ротация выполняется по размеру, старые архивы удаляются по сроку хранения, максимум сохраняется 50 архивных файлов.

## Обновление рабочей папки после Stage 4

После распаковки overlay из корня проекта один раз запусти скрипт уборки документации:

```powershell
.\tools\bridge\scripts\apply-stage4-cleanup.ps1
```

Он переносит исторические `README-YouTube-*.txt` в `docs/changelog`, удаляет только идентичные дубликаты в корне и удаляет старый модуль окна категорий только при отсутствии ссылок на него. Неодинаковые файлы не перезаписываются. Перед первым запуском Bridge после обновления рекомендуется сделать резервную копию `tools/bridge/data/bridge.sqlite3`; миграции выполняются автоматически при инициализации и сохраняют имеющиеся данные.

## База данных и миграции

Схема хранится в `data/bridge.sqlite3`. Версия схемы — `PRAGMA user_version`; `bridge_meta.schema_version` поддерживается для совместимости со старой версией Bridge. Миграции находятся в `bridge/database_migrations.py`. Они выполняются транзакционно и должны сохранять имеющиеся каналы, видео, пользовательские отметки, настройки и статусы кэша. Если база новее, чем поддерживает установленный Bridge, приложение останавливается с ошибкой вместо попытки понизить схему.

## API (кратко)

Основные защищённые маршруты доступны под `/api/v1`; маршруты для локального renderer используют `/public`. Swagger UI: `http://127.0.0.1:8765/docs`.

| Endpoint | Назначение |
|---|---|
| `GET /health` | Проверка доступности |
| `GET /api/v1/status` | Состояние модулей Bridge |
| `POST /api/v1/bridge/shutdown` | Штатное завершение управляемого процесса |
| `GET/POST/DELETE /public/youtube/subscriptions` | Управление каналами |
| `POST /public/youtube/subscriptions/{id}/refresh` | Обновление канала |
| `POST /public/youtube/subscriptions/refresh-all` | Обновление всех каналов |
| `GET /public/youtube/videos` | Список видео с пагинацией |
| `GET/PUT /public/youtube/cache/settings` | Настройки кэша и автоматической проверки |
| `GET/POST/DELETE /public/youtube/cache` | Очередь и записи кэша |
| `GET /public/youtube/cache/statuses` | Статусы выбранных видео |
| `GET /public/youtube/cache/{video_id}/audio` | Кэшированный аудиопоток |
| `POST /public/youtube/cache/{video_id}/autotag` | Поиск музыкальных метаданных в MusicBrainz |
| `GET/POST /public/youtube/cache/{video_id}/download` | Конвертация кэшированного аудио в MP3, запись ID3-тегов и скачивание |
| `POST /public/tags/write-path` | Запись тегов в разрешённом музыкальном корне |

## Разработка и тесты

Из корня проекта на Windows:

```powershell
.\tools\bridge\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest .\tools\bridge\tests -q
```

Установка/обновление зависимостей выполняется из `tools/bridge/requirements.txt`. Описание миграций, структуры проекта и правил ведения документации находится в `docs/development.md`.

### YouTube MP3 export and automatic tags

MP3 export performs a fresh `yt-dlp` best-audio download, then encodes the result at 320 kbit/s. If YouTube cannot be reached for a fresh source, Bridge falls back to the existing cache and returns a warning; re-encoding a low-bitrate source cannot restore lost detail. The maintained playback cache is not replaced by the export source.

Autotagging searches MusicBrainz for recording metadata, Genius first for a song/lyrics page and artwork, then LRCLIB for lyrics if Genius lyrics cannot be retrieved. Covers are preferred from Cover Art Archive for a matched MusicBrainz release, with Genius artwork as fallback. Genius search can work without a token through its public search endpoint; for improved results, `BRIDGE_GENIUS_ACCESS_TOKEN` may be set in `.env`. If service connectivity to these sites is unreliable, configure `BRIDGE_HTTP_PROXY` (for example `http://127.0.0.1:7890`) and restart the Bridge service. MusicBrainz requests are retried on transient failures and rate-limited to approximately one request per second.


## YouTube extractor / yt-dlp

After YouTube changes its player, refresh the extractor in the Bridge virtual environment while the service is stopped:

```powershell
.\tools\bridge\stop.ps1
.\tools\bridge\scripts\update-yt-dlp.ps1
.\tools\bridge\start.ps1
```

The updater installs `yt-dlp[default]` into `tools/bridge/.venv`, which keeps the matching `yt-dlp-ejs` challenge solver dependency aligned with yt-dlp. Current YouTube extraction requires a supported JavaScript runtime; Deno 2.3+ is recommended, but Node.js 22+ and QuickJS are also supported. Bridge detects runtimes from the service PATH, machine PATH and loaded user PATHs, validates the installed version, then passes the exact executable path to yt-dlp. To select a runtime explicitly, set `BRIDGE_YTDLP_JS_RUNTIME` in `.env`, for example `node:C:/Program Files/nodejs/node.exe`. A missing runtime is reported in `bridge.log`; Bridge does not install runtimes automatically.

`tools/bridge/cookies.txt` must be a readable Netscape-format cookie export. Bridge passes it explicitly to `yt-dlp` and ignores unrelated user/system `yt-dlp.conf` files. If YouTube rejects a present cookie file, the error explains that the file was passed and may be expired or invalid instead of asking to add the same file again. A `Requested format is not available` error is diagnosed separately because it can indicate an outdated extractor or a failed JavaScript challenge, not necessarily a cookie problem.

The Windows service stop command is bounded: it sends STOP asynchronously, waits for a stable stopped state, and only after timeout attempts to terminate the process tree after verifying that the service PID is the exact `FeishinBridge.exe` from this project directory. If Windows denies emergency termination, the script returns an explicit access error rather than hanging indefinitely; elevated PowerShell may be needed for that exceptional recovery path.
