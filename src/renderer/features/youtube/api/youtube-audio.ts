import { openModal } from '@mantine/modals';
import { createElement } from 'react';

import { YoutubeInfoModal } from '/@/renderer/features/youtube/youtube-info-modal';
import { toast } from '/@/shared/components/toast/toast';

const API = 'http://127.0.0.1:8765/public/youtube';
const activeCacheWatchers = new Set<string>();

type CacheStatus = {
    status: 'missing' | 'queued' | 'downloading' | 'ready' | 'error';
    cached?: boolean;
    title?: string;
    error?: string | null;
};
type CacheSettings = { show_cache_notifications?: boolean };

async function request<T extends object = CacheStatus>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(`${API}${path}`, {
        ...init,
        headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Feishin Bridge вернул HTTP ${response.status}`);
    return body as T;
}

export async function watchYouTubeCache(videoId: string, title?: string): Promise<void> {
    const id = videoId.replace(/^youtube-/, '');
    if (activeCacheWatchers.has(id)) return;
    activeCacheWatchers.add(id);

    let toastId: string | null = null;
    let showNotifications = true;
    try {
        const settings = await request<CacheSettings>('/cache/settings').catch(() => null);
        showNotifications = Boolean(settings?.show_cache_notifications);

        let status = await request<CacheStatus>(`/cache/status/${encodeURIComponent(id)}`);
        if (status.status === 'ready' && status.cached) return;

        if (showNotifications) toastId = toast.info({ autoClose: false, message: `Кэширование аудио: ${title || status.title || id}` });
        for (let attempt = 0; attempt < 3600; attempt += 1) {
            await new Promise((resolve) => window.setTimeout(resolve, 1000));
            status = await request<CacheStatus>(`/cache/status/${encodeURIComponent(id)}`);
            if (status.status === 'ready' && status.cached) {
                if (toastId) toast.hide(toastId);
                toastId = null;
                if (showNotifications) toast.success({ message: `Аудио закэшировано: ${title || status.title || id}` });
                return;
            }
            if (status.status === 'error') {
                throw new Error(status.error || `Не удалось загрузить ${title || id}`);
            }
            if (status.status === 'missing') {
                throw new Error(`Загрузка не была запущена для ${title || id}`);
            }
        }
        if (toastId) toast.hide(toastId);
        toastId = null;
        if (showNotifications) toast.info({ message: `Загрузка аудио всё ещё выполняется: ${title || id}` });
    } catch (error) {
        if (toastId) toast.hide(toastId);
        const message = error instanceof Error ? error.message : `Не удалось закэшировать ${title || id}`;
        if (message.includes('YOUTUBE_COOKIES_REQUIRED')) {
            openModal({
                children: createElement(YoutubeInfoModal, { rows: [
                    { label: 'Причина', value: 'YouTube не разрешает загрузить это видео без авторизации.' },
                    { label: 'Что сделать', value: 'Экспортируйте cookies в формате Netscape в файл tools/bridge/cookies.txt. Он должен лежать рядом с .env. Затем повторите загрузку.' },
                ] }),
                size: 'md',
                title: 'Вам нужны cookies YouTube',
            });
        } else if (showNotifications) toast.error({ message });
    } finally {
        activeCacheWatchers.delete(id);
    }
}

export async function ensureYouTubeAudio(videoId: string, title?: string): Promise<string> {
    const id = videoId.replace(/^youtube-/, '');
    await request('/cache', { method: 'POST', body: JSON.stringify({ video_id: id }) });
    void watchYouTubeCache(id, title);

    for (let attempt = 0; attempt < 3600; attempt += 1) {
        const status = await request<CacheStatus>(`/cache/status/${encodeURIComponent(id)}`);
        if (status.status === 'ready' && status.cached) return `${API}/cache/${id}/audio`;
        if (status.status === 'error') throw new Error(status.error || `Не удалось загрузить YouTube-видео ${id}`);
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
    }

    throw new Error(`Истекло время ожидания кэша YouTube-видео ${id}`);
}

export async function enqueueYouTubeCache(videoId: string): Promise<void> {
    const id = videoId.replace(/^youtube-/, '');
    await request('/cache', { method: 'POST', body: JSON.stringify({ video_id: id }) });
}
