# Feishin Bridge

Локальный backend-сервис для расширения Feishin. Первая версия включает базовый API, мониторинг Syncthing и безопасное чтение/изменение тегов аудиофайлов.

## Расположение в проекте

Распакуй содержимое архива с сохранением путей в корень проекта Feishin. Сервис должен лежать в `tools/bridge`, а не внутри `src`.

Все файлы Bridge, настройки и данные остаются внутри `tools/bridge`:

- `.env` — настройки;
- `.venv` — отдельное окружение Python;
- `data/bridge.sqlite3` — база состояния;
- `data/api-token.txt` — API-токен;
- `data/backups/` — резервные копии файлов до редактирования;
- `data/logs/` — логи сервиса и консоли.

## Запуск и остановка

В PowerShell из корня проекта Feishin:

```powershell
.\tools\bridge\start.ps1
.\tools\bridge\status.ps1
.\tools\bridge\stop.ps1
```

При первом запуске `start.ps1` создаст `.venv`, установит зависимости и скопирует `.env.example` в `.env`, после чего завершится. Настрой `.env` и запусти `start.ps1` повторно.

`start.ps1` запускает Bridge в отдельном скрытом процессе через `bridge.runner`, записывает PID и ждёт ответа `/health`. Повторный запуск не создаёт второй экземпляр. `stop.ps1` проверяет PID, путь Python и командную строку, запрашивает штатное завершение, а принудительное завершение использует только как запасной вариант. Неизвестные процессы на том же порту скрипт автоматически не завершает.

Для отладки в текущем окне терминала используй `run.ps1`; остановка — `Ctrl+C`. Такой запуск не управляется `stop.ps1`.

Адрес API: `http://127.0.0.1:8765`, Swagger UI: `http://127.0.0.1:8765/docs`.

## Настройка

После первого запуска открой `tools/bridge/.env`. Пример настроек:

```dotenv
BRIDGE_MUSIC_ROOTS=music=C:/Users/Admin/Music,downloads=D:/Music
BRIDGE_SYNCTHING_URL=http://127.0.0.1:8384
BRIDGE_SYNCTHING_API_KEY=твой_api_ключ_syncthing
```

В `BRIDGE_MUSIC_ROOTS` укажи только те папки, в которых Bridge разрешено читать и изменять файлы. Формат: `id=путь,id2=путь2`. Идентификаторы корней используются в API и не должны повторяться.

Ключ Syncthing находится в `Actions -> Settings -> GUI -> API Key`. Оставь Syncthing на локальном интерфейсе, если удалённый доступ не нужен. API-ключ хранится только в `.env` и не возвращается клиенту.

Если `BRIDGE_API_TOKEN` пуст, при первом запуске Bridge создаст случайный токен в `tools/bridge/data/api-token.txt`. Не публикуй его и не добавляй в Git. Все `/api/v1/*` endpoint-ы требуют заголовок `X-Bridge-Token`; `/health` открыт для проверки доступности.

## Windows Service и автозапуск

Рекомендуемый вариант — зарегистрировать Bridge как настоящую Windows-службу через WinSW 2.x. В комплекте Feishin/Caddy уже используется WinSW для службы `FeishinWeb`; установщик Bridge пытается найти тот же `CaddyService.exe` через реестр Windows Services и копирует его в `tools/bridge/FeishinBridge.exe`. Конфигурация `FeishinBridge.xml` лежит рядом с wrapper, как требует WinSW.

Открой PowerShell **от имени администратора** в корне проекта и выполни:

```powershell
.\tools\bridge\scripts\install-service.ps1
```

Если автоматическое обнаружение службы `FeishinWeb` не сработало, укажи путь к установленному wrapper вручную:

```powershell
.\tools\bridge\scripts\install-service.ps1 -WinSWPath 'C:\MY\Services\Caddy\CaddyService.exe'
```

Установщик проверяет, что источник похож на WinSW 2.x, заранее подготавливает `.venv`, регистрирует службу `FeishinBridge` с типом запуска `Automatic`, запускает её и проверяет `/health`. Старый `Feishin Bridge.vbs` удаляется только после успешной установки, поэтому при ошибке старый автозапуск остаётся. При обновлении существующей службы установщик сохраняет временную резервную копию wrapper/XML и пытается восстановить прежнюю регистрацию при ошибке.

Для управления продолжай использовать привычные скрипты — они автоматически обнаруживают Windows-службу и вызывают WinSW вместо запуска второго процесса:

```powershell
.\tools\bridge\start.ps1
.\tools\bridge\stop.ps1
.\tools\bridge\status.ps1
```

Остановка службы выполняется через отдельный Python stop-helper, который отправляет аутентифицированный запрос локальному Bridge. WinSW ожидает завершения основной программы и даёт ей до 70 секунд на остановку планировщика, текущей проверки каналов и worker аудиокэша.

Удаление службы (база, `.env`, кэш и логи сохраняются):

```powershell
.\tools\bridge\scripts\remove-service.ps1
```

Чтобы после удаления службы вернуть старый автозапуск текущего пользователя:

```powershell
.\tools\bridge\scripts\remove-service.ps1 -RestoreUserAutostart
```

**Учётная запись службы.** По умолчанию WinSW запускает службу от `LocalSystem`. Это подходит для локальных каталогов, к которым у системной учётной записи есть доступ. Если `BRIDGE_MUSIC_ROOTS` указывает на пользовательские папки или сетевые диски, открой `services.msc` → `FeishinBridge` → Свойства → «Вход в систему» и назначь отдельную учётную запись Windows, которой доступны эти каталоги. Подключённые в пользовательской сессии сетевые буквы дисков обычно не видны службе; для сетевых ресурсов используй UNC-путь и подходящую учётную запись.

WinSW перезапускает Bridge при аварийном завершении процесса (последовательность задержек 5, 15 и 60 секунд, затем повтор последней задержки). Логи wrapper сохраняются в `tools/bridge/data/logs/service`, основной журнал Bridge — `tools/bridge/data/logs/bridge.log`.

### Старый автозапуск пользователя

Скрипты `install-autostart.ps1` и `remove-autostart.ps1` оставлены для тех, кому не нужна системная служба. Этот режим создаёт VBS в папке автозапуска **текущего пользователя**, а не Windows Service. `install-autostart.ps1` откажется создавать VBS, если уже установлена служба `FeishinBridge`, чтобы не запускать два экземпляра.

Установить/удалить старый вариант:

```powershell
.\tools\bridge\scripts\install-autostart.ps1
.\tools\bridge\scripts\remove-autostart.ps1
```

## Автоматическая проверка YouTube-каналов

В окне настроек YouTube → Кэш есть блок «Автоматическая проверка каналов»:

- Включение/отключение плановой проверки.
- Интервал: от 1 до 168 часов (по умолчанию 6 часов).
- Задержка после запуска Bridge: от 0 до 3600 секунд (по умолчанию 30 секунд).

Проверка запускается после заданной задержки при старте Bridge, далее повторяется с указанным интервалом после завершения предыдущего прохода. Она использует обычное короткое обновление последних `N` видео (`quick_refresh_limit`), обновляет метаданные и не скачивает аудио. Если канал уже обновляется вручную, автоматический проход его не перебивает и повторяет попытку через пять минут. Изменения настроек применяются без перезапуска Bridge.

## Что реализовано в 0.1.0

- FastAPI на `127.0.0.1:8765`.
- Защита API заголовком `X-Bridge-Token`.
- SQLite и начальная схема для будущих подписок, внешних элементов и прогресса воспроизведения.
- Список разрешённых музыкальных корней; API не принимает абсолютные пути и блокирует выход за пределы корня.
- Чтение и запись основных текстовых тегов через Mutagen.
- Резервная копия файла перед записью; при ошибке записи Bridge пытается восстановить исходник.
- Сводный статус Syncthing через REST API, кэширование на 20 секунд.
- Скрипты запуска, остановки, проверки статуса и автозапуска.

Поддерживаемые поля тегов: `title`, `artist`, `album`, `album_artist`, `track_number`, `disc_number`, `date`, `genre`, `composer`, `comment`. Доступные поля зависят от формата файла. Базовые операции проверялись на MP3, FLAC, M4A, Ogg Vorbis, Opus, WAV и WavPack.

Интеграция YouTube добавлена в отдельный раздел Feishin: можно подписываться на каналы, обновлять публикации, скачивать миксы в локальный кэш и запускать их в общей очереди плеера. После редактирования тега Bridge пока не запускает сканирование Navidrome — это отдельный следующий этап.



## Стабильность фоновых задач (Stage 1)

- Все соединения SQLite, созданные через `bridge.database.connect_sqlite`, автоматически закрываются при выходе из `with`, включая путь с исключением. Это помогает избежать `ResourceWarning` и удержания файлов базы.
- Обновление конкретного канала не запускается повторно, пока такой же канал уже обновляется. Обновление всех каналов не пересекается с ручным обновлением отдельного канала. Автоматический проход пропускает занятый Bridge и повторяет попытку через пять минут.
- Автоматическая проверка каналов настраивается в YouTube → Кэш: включение, интервал (1–168 часов) и задержка после старта (0–3600 секунд). По умолчанию — 30 секунд и 6 часов.
- Аудиокэш использует одну очередь и один worker загрузки. Задания `queued` и `downloading`, оставшиеся в SQLite после аварийного завершения, восстанавливаются при следующем запуске; временные фрагменты прерванной загрузки очищаются.
- `start.ps1` теперь запускает `python -m bridge.runner`. `stop.ps1` запрашивает штатное завершение через авторизованный локальный API, чтобы приложение успело остановить фоновые задачи и `yt-dlp`. Если штатная остановка недоступна или превышен лимит ожидания, скрипт использует принудительное завершение как запасной вариант. Старый процесс `uvicorn bridge.main:app` распознаётся при остановке после обновления.
- События запуска/остановки, обновления каналов и загрузки аудио пишутся в `data/logs/bridge.log`. Для управляемого запуска `stdout` и `stderr` остаются в `data/logs/console.out.log` и `data/logs/console.err.log`.

## API

| Метод | Endpoint | Назначение |
|---|---|---|
| `GET` | `/health` | Проверка процесса без авторизации |
| `POST` | `/api/v1/bridge/shutdown` | Штатное завершение управляемого Bridge (требуется `X-Bridge-Token`) |
| `GET` | `/api/v1/status` | Состояние модулей Bridge |
| `GET` | `/api/v1/library/roots` | Разрешённые корни музыкальной библиотеки |
| `GET` | `/api/v1/tags/fields` | Список поддерживаемых полей тегов |
| `POST` | `/api/v1/tags/read` | Прочитать теги файла |
| `POST` | `/api/v1/tags/write` | Записать теги файла |
| `GET` | `/api/v1/syncthing/status` | Состояние папок и подключённых устройств Syncthing |

Пример запроса из PowerShell после запуска Bridge:

```powershell
$token = (Get-Content .\tools\bridge\data\api-token.txt -Raw).Trim()
$headers = @{ 'X-Bridge-Token' = $token }
Invoke-RestMethod http://127.0.0.1:8765/api/v1/status -Headers $headers
```

## Безопасность и ограничения

- Bridge по умолчанию слушает только `127.0.0.1`. Не выставляй его в локальную сеть или интернет.
- Не встраивай API-токен в публичный код или логи.
- Абсолютные пути музыкальных корней и API-ключ Syncthing не возвращаются клиенту.
- Перед записью тегов создаётся резервная копия в `data/backups/` с сохранением относительной структуры.
- Обложки, массовое редактирование и восстановление резервных копий через API пока не реализованы.
- Фоновое логирование сервиса находится в `data/logs/bridge.log`; stdout/stderr скрытого процесса — в `data/logs/console.out.log` и `data/logs/console.err.log`.

## Тесты разработчика

```powershell
.\tools\bridge\.venv\Scripts\python.exe -m pytest .\tools\bridge\tests
```


### Редактирование тегов из Feishin

Табличный редактор Feishin отправляет только изменённые поля в `POST /public/tags/write-path`. Маршрут принимает абсолютный путь либо относительный путь: Bridge ищет такой файл во всех настроенных музыкальных корнях. Если путь найден сразу в нескольких корнях, требуется передать абсолютный путь. Абсолютные пути разрешаются только внутри `BRIDGE_MUSIC_ROOTS`. Для этого renderer-маршрута требуется заголовок `Origin`, совпадающий с одним из `BRIDGE_ALLOWED_ORIGINS`; сам API-токен не передаётся в браузер. Перед записью Bridge создаёт резервную копию файла в `data/backups`.

## YouTube integration and cache

The YouTube page is available from the Feishin sidebar. Channel/video metadata uses YouTube Data API v3; audio is still downloaded into the local cache with `yt-dlp`. Add `YOUTUBE_API_TOKEN` to `tools/bridge/.env`. Add a channel URL such as `https://www.youtube.com/@channel`, refresh it, then use playback or cache controls on a video.

Default cache directory: `tools/bridge/data/cache/youtube` (kept separate from the Navidrome library). Defaults: 7 days since last use, prefetch 3 upcoming YouTube queue entries, and a 10 GiB size limit. Expired and least-recently-used entries are removed automatically. Downloads preserve the selected source audio format and do not transcode by default.

The cached audio is exposed to the renderer through an origin-restricted local endpoint. Feishin uses its normal web audio player for cached YouTube entries, so queue controls, seeking and audio visualizers use the same playback pipeline as regular tracks. YouTube entries are excluded from Navidrome metadata refresh and server scrobbling.

Public renderer endpoints are limited to origins in `BRIDGE_ALLOWED_ORIGINS`. The audio endpoint also validates a supplied Origin, but allows requests without that header because some native browser media requests omit it:

- `GET/POST/DELETE /public/youtube/subscriptions`
- `POST /public/youtube/subscriptions/{id}/refresh`
- `POST /public/youtube/subscriptions/refresh-all` and `GET /public/youtube/subscriptions/refresh-all/progress`
- `GET /public/youtube/subscriptions/{id}/progress`
- `GET/POST/DELETE /public/youtube/categories`
- `PUT /public/youtube/subscriptions/{id}/category`
- `GET /public/youtube/videos`
- `GET/PUT /public/youtube/cache/settings`
- `GET/POST/DELETE /public/youtube/cache`
- `GET /public/youtube/cache/status/{video_id}`
- `POST /public/youtube/cache/cleanup`
- `GET /public/youtube/cache/{video_id}/audio`

Metadata discovery uses YouTube Data API v3. Audio extraction and the fallback reader for channels with an empty API uploads-playlist use `yt-dlp`, which may occasionally need an update when YouTube changes its delivery mechanisms. If a page requires sign-in cookies, export a Netscape-format `cookies.txt` and place it next to `.env` in `tools/bridge`. Bridge automatically passes it to `yt-dlp` when present. The file is ignored by Git; do not share it. Only cache content you are permitted to download and retain. The cache is not indexed by Navidrome.


## YouTube Data API v3

Добавь `YOUTUBE_API_TOKEN=...` в `tools/bridge/.env`. Ключ используется только локальным Bridge; не добавляй его во frontend-код или публичный репозиторий. Получение сведений о каналах и видео выполняется через YouTube Data API v3. `yt-dlp` остаётся только для получения/кэширования аудио. Ссылки `/c/...` не разрешаются автоматически через API; используй актуальный `/@handle` или `/channel/ID`.


### YouTube refresh modes, categories and import depth

New channel subscriptions perform a full metadata import of all public uploads. For an existing channel, a short click on **Обновить** refreshes channel information and the newest `N` uploads. The `Видео при мелком обновлении` setting in the YouTube **Кэш** panel controls `N` (default: 100; allowed range: 1–10,000). Hold the same button for one second to perform a full refresh of all uploads. The hold animation fills the button from its center using the current theme's primary/accent color. The two modes are also available for refreshing every channel from the sidebar and the channel list.

YouTube channel categories are stored in Bridge's SQLite database. Create and delete categories from the channel list or channel context menu, and assign a channel to a category from its context menu. Deleting a category only clears channel assignments; channels and their videos remain. Grouping by category can be toggled separately from the main channel list and the YouTube sidebar.

If YouTube Data API returns an empty uploads playlist for a channel that reports public videos, Bridge tries the channel's `/videos` tab through `yt-dlp` to recover video IDs. Metadata enrichment still uses YouTube Data API. This fallback may require `cookies.txt` for channels that prompt for sign-in. Full-channel refreshes consume more YouTube Data API quota than quick refreshes.
