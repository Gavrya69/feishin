Feishin YouTube/Bridge v57 — playback, availability, and filters

Changes
- Added a general setting to start playback immediately when tracks are added using Play Next or Add Last. The setting is off by default.
- Applied the configured default play-button behavior to YouTube video and channel row actions when the caller does not specify an explicit action.
- Added Russian translations for the Up next queue setting and its description.
- Persistently classifies yt-dlp errors that indicate a removed, private, or unavailable video as status `unavailable`, rather than a generic cache error.
- Marks unavailable videos with a red error icon in the table and exposes availability as a filter.
- Filters known-unavailable videos out when queuing a whole YouTube channel.
- If a YouTube audio stream fails during playback after retries, the player advances to the next item rather than pausing the whole queue.
- Added YouTube video filters for channel, duration range, publication date range, availability, listened state, favorite state, and minimum rating.
- Added a Bridge regression test for unavailable-video classification.

Validation
- Bridge tests: 84 passed using `PYTHONPATH=tools/bridge python -m pytest tools/bridge/tests -q`.
- Python source compilation and English/Russian locale JSON parsing passed.
- A frontend production build was not run in this environment because the archive does not include node_modules and pnpm is unavailable. Build and runtime verification must be completed on the Windows project machine.
