import type { YoutubeSubscription, YoutubeVideoData } from '/@/renderer/features/youtube/youtube-types';

export const YOUTUBE_API_BASE = 'http://127.0.0.1:8765/public/youtube';
export const YOUTUBE_VIDEO_PAGE_SIZE = 200;
const MAX_YOUTUBE_VIDEO_OFFSET = 1_000_000;

export async function youtubeRequestRaw(path: string, init?: RequestInit): Promise<Response> {
    const response = await fetch(`${YOUTUBE_API_BASE}${path}`, init);
    if (!response.ok) {
        const body = await response.clone().json().catch(() => ({}));
        const detail = body && typeof body === 'object' && 'detail' in body ? String(body.detail) : '';
        throw new Error(detail || `YouTube Bridge вернул HTTP ${response.status}`);
    }
    return response;
}

export async function youtubeRequest<T>(path: string, init?: RequestInit): Promise<T> {
    const headers = new Headers(init?.headers);
    if (init?.body != null && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    const response = await youtubeRequestRaw(path, { ...init, headers });
    return await response.json() as T;
}

export async function fetchYoutubeVideoPage(
    subscriptionId: number | null,
    limit = YOUTUBE_VIDEO_PAGE_SIZE,
    offset = 0,
): Promise<YoutubeVideoData[]> {
    const requestedLimit = Number.isFinite(limit) ? Math.trunc(limit) : YOUTUBE_VIDEO_PAGE_SIZE;
    const requestedOffset = Number.isFinite(offset) ? Math.trunc(offset) : 0;
    const safeLimit = Math.max(1, Math.min(2000, requestedLimit));
    const safeOffset = Math.max(0, Math.min(MAX_YOUTUBE_VIDEO_OFFSET, requestedOffset));
    const params = new URLSearchParams({ limit: String(safeLimit), offset: String(safeOffset) });
    if (subscriptionId !== null) params.set('subscription_id', String(subscriptionId));
    const response = await youtubeRequest<{ items: YoutubeVideoData[] }>(`/videos?${params.toString()}`);
    return response.items;
}

/** Loads all pages, rather than silently truncating playback at the first page. */
export async function fetchAllYoutubeVideos(
    subscriptionId: number | null,
    options: { pageSize?: number; signal?: AbortSignal; onPage?: (loaded: number) => void } = {},
): Promise<YoutubeVideoData[]> {
    const requestedPageSize = options.pageSize ?? 500;
    const pageSize = Math.max(1, Math.min(500, Number.isFinite(requestedPageSize) ? Math.trunc(requestedPageSize) : 500));
    const items: YoutubeVideoData[] = [];
    for (let offset = 0; ; offset += pageSize) {
        if (options.signal?.aborted) throw new DOMException('Операция отменена', 'AbortError');
        if (offset >= MAX_YOUTUBE_VIDEO_OFFSET) {
            throw new Error('Список YouTube превышает поддерживаемый предел пагинации Bridge.');
        }
        const page = await fetchYoutubeVideoPage(subscriptionId, pageSize, offset);
        items.push(...page);
        options.onPage?.(items.length);
        if (page.length < pageSize) return items;
    }
}

export type YoutubeRefreshResult = {
    added: number;
    updated?: number;
    shorts_skipped?: number;
    cancelled?: boolean;
};

export type YoutubeRefreshAllResult = {
    checked: number;
    cancelled?: boolean;
    results: Array<{ subscription_id?: number; added?: number; updated?: number; error?: string; cancelled?: boolean }>;
};

export const refreshYoutubeChannel = (subscriptionId: number, full = false) =>
    youtubeRequest<YoutubeRefreshResult>(`/subscriptions/${subscriptionId}/refresh${full ? '?all_videos=true' : ''}`, { method: 'POST' });

export const refreshAllYoutubeChannels = (full = false) =>
    youtubeRequest<YoutubeRefreshAllResult>(`/subscriptions/refresh-all${full ? '?all_videos=true' : ''}`, { method: 'POST' });

export type YoutubeChannelImportResult = {
    subscription: YoutubeSubscription;
    alreadyExists: boolean;
    refresh?: { added: number; updated?: number; shorts_skipped?: number; cancelled?: boolean };
};

export class YoutubeConnectCancelledError extends Error {
    constructor() {
        super('Подключение канала отменено.');
        this.name = 'YoutubeConnectCancelledError';
    }
}

export const isYoutubeConnectCancelled = (error: unknown): boolean =>
    error instanceof YoutubeConnectCancelledError
    || (error instanceof DOMException && error.name === 'AbortError');

const delay = (milliseconds: number) => new Promise<void>((resolve) => window.setTimeout(resolve, milliseconds));

/** One shared connect/import workflow for the main YouTube page and sidebar. */
export async function connectYoutubeChannel(
    url: string,
    options: { signal?: AbortSignal; onProgress?: (message: string) => void } = {},
): Promise<YoutubeChannelImportResult> {
    const { signal, onProgress } = options;
    const report = (message: string) => onProgress?.(message);
    report('Ищу канал и подключаюсь к YouTube Data API…');

    const cacheSettings = await youtubeRequest<{ import_video_limit?: number }>('/cache/settings');
    if (signal?.aborted) throw new YoutubeConnectCancelledError();

    const added = await youtubeRequest<{ subscription: YoutubeSubscription; already_exists?: boolean }>('/subscriptions', {
        method: 'POST',
        body: JSON.stringify({ url }),
    });
    if (added.already_exists) {
        return { subscription: added.subscription, alreadyExists: true };
    }

    const subscriptionId = added.subscription.id;
    let subscriptionCreated = true;
    const cleanupSubscription = async () => {
        if (!subscriptionCreated) return;
        await youtubeRequest(`/subscriptions/${subscriptionId}`, { method: 'DELETE' }).catch(() => undefined);
        subscriptionCreated = false;
    };

    if (signal?.aborted) {
        await cleanupSubscription();
        throw new YoutubeConnectCancelledError();
    }

    const rawImportLimit = Number(cacheSettings.import_video_limit ?? 0);
    const importLimit = Number.isFinite(rawImportLimit) ? Math.max(0, Math.min(10000, Math.trunc(rawImportLimit))) : 0;
    const refreshPath = importLimit === 0
        ? `/subscriptions/${subscriptionId}/refresh?all_videos=true`
        : `/subscriptions/${subscriptionId}/refresh?max_items=${importLimit}`;
    report(importLimit === 0
        ? 'Канал подключён. Начинаю импорт всех публикаций…'
        : `Канал подключён. Импортирую первые ${importLimit} публикаций…`);

    let refreshSettled = false;
    let cancellationTask: Promise<void> | null = null;
    const requestCancellation = () => {
        if (cancellationTask) return cancellationTask;
        cancellationTask = (async () => {
            while (!refreshSettled) {
                try {
                    const result = await youtubeRequest<{ requested?: boolean }>(`/subscriptions/${subscriptionId}/cancel`, { method: 'POST' });
                    if (result.requested) return;
                } catch {
                    // Retry while the refresh request is entering the Bridge handler.
                }
                if (!refreshSettled) await delay(150);
            }
        })();
        return cancellationTask;
    };
    const onAbort = () => { void requestCancellation(); };
    signal?.addEventListener('abort', onAbort);
    let refreshResult: YoutubeChannelImportResult['refresh'];
    let refreshError: unknown;
    const refreshPromise = youtubeRequest<NonNullable<YoutubeChannelImportResult['refresh']>>(refreshPath, { method: 'POST' })
        .then((result) => { refreshResult = result; })
        .catch((error: unknown) => { refreshError = error; })
        .finally(() => { refreshSettled = true; });

    try {
        if (signal?.aborted) void requestCancellation();
        while (!refreshSettled) {
            await delay(500);
            if (refreshSettled) break;
            try {
                const progress = await youtubeRequest<{ message?: string; processed?: number; total?: number }>(`/subscriptions/${subscriptionId}/progress`);
                if (progress.message) {
                    const alreadyHasCount = /\d+\s*(?:из|\/)\s*\d+/i.test(progress.message);
                    const count = progress.total && !alreadyHasCount ? ` (${progress.processed ?? 0}/${progress.total})` : '';
                    report(`${progress.message}${count}`);
                }
            } catch {
                // Progress polling is observational and must not interrupt the import.
            }
            if (signal?.aborted) void requestCancellation();
        }
        await refreshPromise;
        if (refreshError) throw refreshError;
        if (signal?.aborted || refreshResult?.cancelled) {
            await cleanupSubscription();
            throw new YoutubeConnectCancelledError();
        }
        subscriptionCreated = false;
        report(`Готово. Новых видео: ${refreshResult?.added ?? 0}; обновлено: ${refreshResult?.updated ?? 0}; Shorts пропущено: ${refreshResult?.shorts_skipped ?? 0}.`);
        return { subscription: added.subscription, alreadyExists: false, refresh: refreshResult };
    } catch (error) {
        if (signal?.aborted || isYoutubeConnectCancelled(error)) {
            await cleanupSubscription();
            throw new YoutubeConnectCancelledError();
        }
        throw error;
    } finally {
        signal?.removeEventListener('abort', onAbort);
    }
}
