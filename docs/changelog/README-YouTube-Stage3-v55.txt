FEISHIN YOUTUBE BRIDGE — STAGE 3 / WINDOWS SERVICE + AUTO REFRESH
Версия: v55
Основа: Feishin-YouTube-Stage2-v54-src.zip

ВАЖНО О ПЛАНЕ
-------------
Этап 2 (единая логика UI/API, пагинация и клиент YouTube API) уже был реализован
в v54. Этот выпуск выполняет следующий незавершённый этап плана — перевод Bridge
на Windows Service — и добавляет запрошенные настройки автоматической проверки
каналов в окно YouTube → Кэш.

ЧТО ИЗМЕНЕНО
------------

1. Windows Service через WinSW 2.x

Добавлены:
- tools/bridge/FeishinBridge.xml
- tools/bridge/scripts/service-common.ps1
- tools/bridge/scripts/install-service.ps1
- tools/bridge/scripts/remove-service.ps1
- tools/bridge/bridge/service_stop.py

Модель соответствует той, которая описана для FeishinWeb/Caddy в имеющемся
README_RU.txt: WinSW 2.x переименован под имя службы, XML лежит рядом с EXE.
Примечание к первоначальной версии v55: она пыталась получить WinSW из PathName службы FeishinWeb. После уточнения реальной установки Caddy этот вариант заменён: актуальный install-service.ps1 проверяет существующий wrapper, а если его нет (или FeishinWeb запускает напрямую caddy.exe), скачивает официальный WinSW v2.14.2 x64 и проверяет SHA-256.

В самом Feishin-src-Visualizer-Effects-v22.zip не оказалось PS1/BAT/CMD/XML/VBS
скриптов установки служб. В нём только файлы исходного проекта. В отдельном
README_RU.txt описана схема FeishinWeb через WinSW/Caddy и Navidrome через
службу MSI + задачи Планировщика Watchdog. Поэтому для Bridge использована
подтверждённая WinSW-модель FeishinWeb, а не неподтверждённая копия отсутствующих
скриптов Navidrome.

Установка (PowerShell от имени администратора, из корня проекта Feishin):

  .\tools\bridge\scripts\install-service.ps1

В актуальном install-service.ps1 ручной путь к CaddyService.exe не нужен: WinSW загружается автоматически. Для ручного/офлайн сценария передаётся путь к настоящему WinSW.exe, не к caddy.exe.

Установщик:
- проверяет права администратора и XML-конфигурацию;
- заранее проверяет/подготавливает .venv и зависимости, чтобы SCM не занимался pip;
- проверяет, что указанный wrapper похож на WinSW 2.x;
- проверяет принадлежность уже существующей службы FeishinBridge этой папке;
- останавливает прежний управляемый экземпляр перед миграцией;
- проверяет порт 8765, включая случай ручного запуска через run.ps1 без PID-файла;
- копирует WinSW рядом с FeishinBridge.xml как FeishinBridge.exe;
- регистрирует службу FeishinBridge с Automatic и политикой перезапуска при сбое;
- запускает Bridge и проверяет /health;
- удаляет старый Startup VBS только после успешной установки и health-check;
- при ошибке старается вернуть прежнюю службу или старый user-mode запуск.

После установки существующие команды управления сохраняются:

  .\tools\bridge\start.ps1
  .\tools\bridge\stop.ps1
  .\tools\bridge\status.ps1

Теперь они определяют, зарегистрирована ли служба FeishinBridge, и управляют
WinSW вместо запуска второго процесса. Для отладки foreground-запуск через
run.ps1 не должен использоваться одновременно с установленной службой.

Удаление службы без удаления базы/.env/кэша/логов:

  .\tools\bridge\scripts\remove-service.ps1

Удаление службы с восстановлением старого Startup VBS:

  .\tools\bridge\scripts\remove-service.ps1 -RestoreUserAutostart

Необязательное удаление FeishinBridge.exe и XML после удаления службы:

  .\tools\bridge\scripts\remove-service.ps1 -RemoveWrapperFiles

WinSW по умолчанию запускает службу от LocalSystem. Если BRIDGE_MUSIC_ROOTS
указывает на пользовательские папки или сетевые диски, проверь доступ службы.
При необходимости открой services.msc → FeishinBridge → Свойства → Вход в систему
и укажи Windows-учётную запись, имеющую доступ к музыкальным папкам и data.
Пользовательские буквы сетевых дисков обычно не видны службе; для сетевых
ресурсов используй UNC-путь и соответствующую учётную запись.

WinSW XML использует отдельный stop-helper, который отправляет аутентифицированный
запрос на локальный shutdown endpoint. Wrapper ждёт завершения приложения и
фоновых задач до 70 секунд. Логи wrapper: tools/bridge/data/logs/service;
основной лог Bridge: tools/bridge/data/logs/bridge.log.

2. Автоматическая проверка YouTube-каналов

В YouTube → Кэш добавлены/активированы следующие настройки:
- Включить или отключить автоматическую проверку (по умолчанию включена).
- Интервал: 1–168 часов, по умолчанию 6 часов.
- Задержка после запуска Bridge: 0–3600 секунд, по умолчанию 30 секунд.

Автопроверка использует короткий режим обновления последних N видео из настройки
«Видео при мелком обновлении» (quick_refresh_limit). Она обновляет метаданные,
не загружает аудио и не запускает полный обход архива канала.

Первый проход выполняется после задержки с момента запуска Bridge. Следующие
проходы планируются через установленный интервал после завершения предыдущего.
Если в это время уже идёт ручное или полное обновление, планировщик не прерывает
его, а повторяет попытку через пять минут. Изменения настроек применяются без
перезапуска Bridge. Изменение только параметров расписания не запускает очистку
аудиокэша.

ЧТО ПРОВЕРЕНО
-------------
- PYTHONWARNINGS=error::ResourceWarning python -m pytest -q: 77 passed.
- python -m compileall -q bridge tests: успешно.
- Синтаксическая проверка 1 014 TS/TSX-файлов: 0 ошибок.
- XML FeishinBridge.xml разобран стандартным XML-парсером.
- Все PS1-файлы содержат ровно один UTF-8 BOM.
- Добавлены тесты для WinSW-конфигурации, stop-helper, настройки планировщика,
  live wakeup и проверки занятости порта в установщике.

ОГРАНИЧЕНИЯ ПРОВЕРКИ
--------------------
В текущем окружении нет PowerShell/Windows Service Control Manager и нет
WinSW-загрузчика. Поэтому фактическая установка WinSW-службы,
автозапуск после перезагрузки Windows, изменение service account и выполнение
PS1 в Windows здесь не проверялись. Первый запуск install-service.ps1 следует
сделать в elevated PowerShell. Если он завершится ошибкой, сохрани полный вывод
команды и логи tools/bridge/data/logs/service.

УСТАНОВКА OVERLAY
-----------------
1. Распакуй overlay в корень Feishin с сохранением путей и заменой файлов.
2. Из обычного PowerShell в корне проекта останови старый Bridge и пересобери Web:

  .\tools\bridge\stop.ps1
  .\scripts\local-web\Build-Web.ps1

3. Открой PowerShell от имени администратора в корне проекта и выполни:

  .\tools\bridge\scripts\install-service.ps1

Если автоматическая загрузка недоступна, скачай WinSW-x64.exe из официального релиза и передай его путь через -WinSWPath. После успешной установки проверь:

  .\tools\bridge\status.ps1
  Get-Service FeishinBridge

В дальнейшем для обслуживания используй start.ps1/stop.ps1/status.ps1.
