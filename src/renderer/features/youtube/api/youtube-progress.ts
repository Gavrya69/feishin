const API = 'http://127.0.0.1:8765/public/youtube';

type RefreshResult = {
    added: number;
    updated?: number;
    shorts_skipped?: number;
};

type RefreshProgress = {
    status: 'idle' | 'running' | 'completed' | 'error';
    running: boolean;
    stage: string;
    processed: number;
    total: number | null;
    added?: number;
    updated?: number;
    shorts_skipped?: number;
    message?: string;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(`${API}${path}`, {
        ...init,
        headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Bridge вернул HTTP ${response.status}`);
    return body as T;
}

const delay = (milliseconds: number) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

export async function refreshYoutubeSubscriptionWithProgress(
    subscriptionId: number,
    reportProgress?: (message: string) => void,
): Promise<RefreshResult> {
    let result: RefreshResult | undefined;
    let failure: unknown;
    let settled = false;

    const refresh = request<RefreshResult>(`/subscriptions/${subscriptionId}/refresh`, { method: 'POST' })
        .then((value) => { result = value; })
        .catch((error: unknown) => { failure = error; })
        .finally(() => { settled = true; });

    while (!settled) {
        const progress = await request<RefreshProgress>(`/subscriptions/${subscriptionId}/progress`).catch(() => null);
        if (progress) {
            const count = progress.total == null
                ? String(progress.processed)
                : `${Math.min(progress.processed, progress.total)} / ${progress.total}`;
            const summary = [
                `Видео: ${count}`,
                `новых: ${progress.added ?? 0}`,
                `обновлено: ${progress.updated ?? 0}`,
                `Shorts: ${progress.shorts_skipped ?? 0}`,
            ].join(' · ');
            reportProgress?.(`${progress.stage}\n${summary}`);
            if (progress.status === 'error') {
                failure = new Error(progress.message || 'Не удалось обновить канал');
                break;
            }
        } else {
            reportProgress?.('Обновляю канал и собираю метаданные публикаций…');
        }
        await delay(650);
    }

    await refresh;
    if (failure) throw failure;
    if (!result) throw new Error('YouTube Bridge не вернул результат обновления канала');

    reportProgress?.(`Готово. Новых видео: ${result.added}; обновлено: ${result.updated ?? 0}; Shorts пропущено: ${result.shorts_skipped ?? 0}.`);
    return result;
}
