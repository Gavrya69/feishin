const API = 'http://127.0.0.1:8765/public/youtube';

type CacheStatus = {
    status: 'missing' | 'queued' | 'downloading' | 'ready' | 'error';
    cached?: boolean;
    error?: string | null;
};

async function request(path: string, init?: RequestInit): Promise<CacheStatus> {
    const response = await fetch(`${API}${path}`, {
        ...init,
        headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Feishin Bridge вернул HTTP ${response.status}`);
    return body as CacheStatus;
}

export async function ensureYouTubeAudio(videoId: string): Promise<string> {
    const id = videoId.replace(/^youtube-/, '');
    await request('/cache', { method: 'POST', body: JSON.stringify({ video_id: id }) });

    for (let attempt = 0; attempt < 3600; attempt += 1) {
        const status = await request(`/cache/status/${encodeURIComponent(id)}`);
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
