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

`start.ps1` запускает Bridge в отдельном скрытом процессе, записывает PID и ждёт ответа `/health`. Повторный запуск не создаёт второй экземпляр. `stop.ps1` останавливает только процесс, который совпадает с PID-файлом, Python из `.venv` этой папки и командой запуска Bridge. Неизвестные процессы на том же порту скрипт автоматически не завершает.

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

## Автозапуск при входе в Windows

После настройки `.env` выполни:

```powershell
.\tools\bridge\scripts\install-autostart.ps1
```

Для удаления автозапуска выполни:

```powershell
.\tools\bridge\scripts\remove-autostart.ps1
```

Это автозапуск текущего пользователя, а не системная Windows-служба. Запуск использует `start.ps1`, поэтому сервис управляется тем же PID-файлом.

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

YouTube, сервисы потоковой музыки и интеграция в интерфейс Feishin пока не реализованы. После редактирования тега Bridge пока не запускает сканирование Navidrome — это отдельный следующий этап.

## API

| Метод | Endpoint | Назначение |
|---|---|---|
| `GET` | `/health` | Проверка процесса без авторизации |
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

## YouTube cache foundation (v0.2 development)

The first implementation stage adds cache settings and management endpoints. It does not yet add YouTube channel discovery or automatic queue prefetch from Feishin; those require the next integration stage.

Default cache directory (relative to the project root): `tools/bridge/data/cache/youtube`.

Defaults:
- Retention: 7 days since last use (or download if never played).
- Queue prefetch target: 3 items (setting is persisted; Feishin queue integration is not wired yet).
- Maximum cache size: 10 GiB; least-recently-used files are removed when the limit is exceeded.
- Audio is downloaded with yt-dlp using the best available audio-only format; no transcoding is performed.

Authenticated API endpoints:
- `GET /api/v1/youtube/cache/settings`
- `PUT /api/v1/youtube/cache/settings`
- `GET /api/v1/youtube/cache`
- `POST /api/v1/youtube/cache` with `{"video":"https://www.youtube.com/watch?v=VIDEO_ID"}`
- `DELETE /api/v1/youtube/cache/{video_id}`
- `POST /api/v1/youtube/cache/cleanup`

Feishin-origin audio endpoint:
- `GET /public/tags/youtube/cache/{video_id}/audio`

`yt-dlp` is installed as a Python dependency in the Bridge virtual environment. Downloads run in background threads. This is the cache/API foundation only: YouTube channel subscriptions, actual Feishin queue prefetch, UI controls and end-to-end playback are not yet implemented.
