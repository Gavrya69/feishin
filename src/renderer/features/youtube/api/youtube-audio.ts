import { toast } from '/@/shared/components/toast/toast';
import { YOUTUBE_API_BASE, youtubeRequest as request, youtubeRequestRaw } from '/@/renderer/features/youtube/api/youtube-client';

type CacheStatus = {
    video_id?: string;
    status: 'missing' | 'queued' | 'downloading' | 'ready' | 'error' | 'unavailable';
    cached?: boolean;
    title?: string;
    file_size?: number;
    error?: string | null;
};
type CacheSettings = { show_cache_notifications?: boolean };
type CacheStatusMap = { items: Record<string, CacheStatus> };
type CacheWatch = {
    promise: Promise<CacheStatus>;
    resolve: (status: CacheStatus) => void;
    reject: (error: Error) => void;
    title?: string;
    toastId: string | null;
    showNotifications: boolean;
    lastPublishedState: string;
    startedAt: number;
    startedDownload: boolean;
};

const activeCacheWatchers = new Map<string, CacheWatch>();
let pollerPromise: Promise<void> | null = null;
let cacheNotificationsEnabled = false;
let lastSettingsCheck = 0;
const wait = (milliseconds: number) => new Promise<void>((resolve) => window.setTimeout(resolve, milliseconds));

function publishStatus(videoId: string, status: CacheStatus) {
    window.dispatchEvent(new CustomEvent('youtube:cache-status-updated', {
        detail: {
            video_id: videoId,
            status: status.status,
            cached: status.cached ?? status.status === 'ready',
            file_size: status.file_size,
            error: status.error ?? null,
        },
    }));
}

function settleWatcher(videoId: string, entry: CacheWatch, status?: CacheStatus, error?: Error) {
    if (activeCacheWatchers.get(videoId) !== entry) return;
    activeCacheWatchers.delete(videoId);
    if (entry.toastId) toast.hide(entry.toastId);
    entry.toastId = null;
    if (error) {
        if (entry.showNotifications) toast.error({ message: error.message });
        entry.reject(error);
    } else if (status) {
        if (entry.showNotifications && entry.startedDownload) toast.success({ message: `Аудио закэшировано: ${entry.title || status.title || videoId}` });
        entry.resolve(status);
    }
}

async function refreshCacheNotificationPreference(force = false) {
    if (!force && Date.now() - lastSettingsCheck < 30_000) return;
    lastSettingsCheck = Date.now();
    const settings = await request<CacheSettings>('/cache/settings').catch(() => null);
    if (settings) cacheNotificationsEnabled = !!settings.show_cache_notifications;
    for (const entry of activeCacheWatchers.values()) entry.showNotifications = cacheNotificationsEnabled;
}

async function runCacheStatusPoller() {
    await refreshCacheNotificationPreference(true);

    while (activeCacheWatchers.size > 0) {
        await refreshCacheNotificationPreference();
        // Scan every active watcher in bounded batches. Taking only the first
        // 200 on every pass would starve later entries if a large batch were queued.
        const ids = [...activeCacheWatchers.keys()];
        for (let start = 0; start < ids.length; start += 200) {
            const batchIds = ids.slice(start, start + 200);
            try {
                const params = new URLSearchParams({ video_ids: batchIds.join(',') });
                const result = await request<CacheStatusMap>(`/cache/statuses?${params.toString()}`);
                for (const id of batchIds) {
                    const entry = activeCacheWatchers.get(id);
                    if (!entry) continue;
                    const status = result.items?.[id] ?? { video_id: id, status: 'missing' as const, cached: false };
                    const signature = `${status.status}:${status.cached === true}:${status.file_size ?? 0}:${status.error ?? ''}`;
                    if (signature !== entry.lastPublishedState) {
                        entry.lastPublishedState = signature;
                        publishStatus(id, status);
                    }
                    if (status.status === 'queued' || status.status === 'downloading') {
                        entry.startedDownload = true;
                        if (entry.showNotifications && !entry.toastId) {
                            entry.toastId = toast.info({ autoClose: false, message: `Кэширование аудио: ${entry.title || status.title || id}` });
                        }
                    }
                    if (status.status === 'ready' && status.cached) {
                        settleWatcher(id, entry, status);
                    } else if (status.status === 'error' || status.status === 'unavailable' || status.status === 'missing') {
                        settleWatcher(id, entry, undefined, new Error(status.error || (status.status === 'missing'
                            ? `Загрузка не была запущена для ${entry.title || id}`
                            : status.status === 'unavailable'
                                ? `Видео недоступно на YouTube: ${entry.title || id}`
                                : `Не удалось загрузить ${entry.title || id}`)));
                    } else if (Date.now() - entry.startedAt > 2 * 60 * 60 * 1000) {
                        settleWatcher(id, entry, undefined, new Error(`Истекло время ожидания кэша: ${entry.title || id}`));
                    }
                }
            } catch {
                // Bridge may restart. Keep watchers alive and retry without flooding the log/UI.
            }
        }
        if (activeCacheWatchers.size > 0) await wait(2000);
    }
}

function ensurePoller() {
    if (pollerPromise) return;
    pollerPromise = runCacheStatusPoller()
        .catch(() => undefined)
        .finally(() => {
            pollerPromise = null;
            if (activeCacheWatchers.size > 0) ensurePoller();
        });
}

function getOrStartCacheWatcher(videoId: string, title?: string): Promise<CacheStatus> {
    const existing = activeCacheWatchers.get(videoId);
    if (existing) return existing.promise;

    let resolve!: (status: CacheStatus) => void;
    let reject!: (error: Error) => void;
    const promise = new Promise<CacheStatus>((resolvePromise, rejectPromise) => {
        resolve = resolvePromise;
        reject = rejectPromise;
    });
    activeCacheWatchers.set(videoId, {
        promise, resolve, reject, title, toastId: null, showNotifications: cacheNotificationsEnabled,
        lastPublishedState: '', startedAt: Date.now(), startedDownload: false,
    });
    ensurePoller();
    return promise;
}

/** Monitors cache state using one shared batch poller for all pending video IDs. */
export async function watchYouTubeCache(videoId: string, title?: string): Promise<void> {
    const id = videoId.replace(/^youtube-/, '');
    try {
        await getOrStartCacheWatcher(id, title);
    } catch {
        // Non-blocking watcher: the cache state event and optional toast carry the error.
    }
}

export async function ensureYouTubeAudio(videoId: string, title?: string): Promise<string> {
    const id = videoId.replace(/^youtube-/, '');
    await enqueueYouTubeCache(id);
    const status = await getOrStartCacheWatcher(id, title);
    if (status.status !== 'ready' || !status.cached) throw new Error(status.error || `Не удалось закэшировать ${title || id}`);
    return `${YOUTUBE_API_BASE}/cache/${id}/audio`;
}

export async function enqueueYouTubeCache(videoId: string, priority = false): Promise<void> {
    const id = videoId.replace(/^youtube-/, '');
    const result = await request<CacheStatus>('/cache', { method: 'POST', body: JSON.stringify({ video_id: id, priority }) });
    publishStatus(id, { ...result, video_id: id, status: result.status || 'queued' });
}


type YouTubeAutoTagResult = {
    status: 'matched' | 'partial' | 'not_found' | 'error';
    message: string;
    confidence: number;
    recording_id?: string | null;
    tags: Record<string, string>;
    matched_recording?: { title: string; artist: string; id: string | null };
};

export async function downloadYouTubeAudioMp3(videoId: string, title?: string): Promise<void> {
    const id = videoId.replace(/^youtube-/, '');
    const displayName = title?.trim() || id;
    const notificationId = toast.info({ autoClose: false, message: `Ищу музыкальные теги в MusicBrainz: ${displayName}` });
    try {
        // Поиск вынесен в отдельный запрос, чтобы пользователь видел реальный статус,
        // а скачивание не зависело от доступности MusicBrainz.
        let tagging: YouTubeAutoTagResult;
        try {
            tagging = await request<YouTubeAutoTagResult>(`/cache/${encodeURIComponent(id)}/autotag`, { method: 'POST' });
        } catch (error) {
            tagging = {
                status: 'error',
                message: error instanceof Error ? error.message : 'Не удалось найти теги',
                confidence: 0,
                tags: {},
            };
        }

        const nextMessage = tagging.status === 'matched' && tagging.matched_recording
            ? `Найдены теги «${tagging.matched_recording.title} — ${tagging.matched_recording.artist}». Записываю теги и готовлю MP3…`
            : tagging.status === 'error'
                ? 'MusicBrainz недоступен. Сохраняю базовые теги и готовлю MP3…'
                : 'Точного совпадения не найдено. Сохраняю базовые теги и готовлю MP3…';
        toast.update({ id: notificationId, message: nextMessage, autoClose: false });

        // Даже если поиск закончился ошибкой, экспорт продолжается с базовыми тегами.
        const response = await youtubeRequestRaw(`/cache/${encodeURIComponent(id)}/download`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                tags: tagging.tags ?? {},
                tagging_status: tagging.status,
                recording_id: tagging.recording_id ?? null,
                confidence: tagging.confidence ?? 0,
            }),
        });
        const blob = await response.blob();
        if (!blob.size) throw new Error('Bridge вернул пустой MP3-файл.');
        const safeName = displayName.replace(/[\x00-\x1f<>:"/\\|?*]/g, '_').trim().replace(/[ .]+$/g, '').slice(0, 160) || id;
        const objectUrl = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = objectUrl;
        anchor.download = `${safeName}.mp3`;
        anchor.style.display = 'none';
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(objectUrl), 30_000);
        toast.hide(notificationId);

        const tagsWritten = response.headers.get('X-Feishin-Autotag-Written') !== 'false';
        if (!tagsWritten) {
            toast.warn({ message: `MP3 скачан, но записать ID3-теги не удалось: ${safeName}.mp3` });
        } else if (tagging.status === 'matched') {
            toast.success({ message: `MP3 скачан с музыкальными тегами: ${tagging.tags.title || safeName} — ${tagging.tags.artist || 'исполнитель не указан'}` });
        } else if (tagging.status === 'error') {
            toast.warn({ message: `MP3 скачан с базовыми тегами. Поиск MusicBrainz не удался: ${safeName}.mp3` });
        } else {
            toast.success({ message: `MP3 скачан с базовыми тегами: ${safeName}.mp3` });
        }
    } catch (error) {
        toast.hide(notificationId);
        toast.error({ message: error instanceof Error ? error.message : `Не удалось скачать «${displayName}»` });
    }
}
