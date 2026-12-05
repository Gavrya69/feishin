import { toast } from '/@/shared/components/toast/toast';

const API = 'http://127.0.0.1:8765/public/youtube';

type ProgressPayload = {
    stage?: string;
    message?: string;
    processed?: number;
    total?: number;
    done?: boolean;
    active?: boolean;
    current_index?: number;
    total_channels?: number;
    channels_done?: number;
    current_title?: string | null;
    current_message?: string | null;
    current_processed?: number;
    current_total?: number;
    videos_added?: number;
    videos_updated?: number;
    current_added?: number;
    current_updated?: number;
    current_shorts_skipped?: number;
    added?: number;
    updated?: number;
    shorts_skipped?: number;
    errors?: number;
};

export type YoutubeRefreshToast = {
    finish: (message: string) => void;
    fail: (message: string) => void;
};

const progressMessage = (data: ProgressPayload, isAll: boolean) => {
    if (isAll) {
        const total = data.total_channels ?? 0;
        const done = data.channels_done ?? 0;
        const remaining = Math.max(0, total - done);
        const currentIsActive = (data.current_index ?? 0) > done;
        const addedTotal = (data.videos_added ?? 0) + (currentIsActive ? data.current_added ?? 0 : 0);
        const updatedTotal = (data.videos_updated ?? 0) + (currentIsActive ? data.current_updated ?? 0 : 0);
        const current = data.current_title ? `Сейчас: ${data.current_title}` : (data.message || 'Подготовка');
        const stage = data.current_message || '';
        const stageHasProgress = /\d+\s+из\s+\d+/.test(stage);
        const subProgress = data.current_total && !stageHasProgress
            ? ` (${data.current_processed ?? 0}/${data.current_total})`
            : '';
        const shortsCount = currentIsActive ? ` · Shorts текущего канала: ${data.current_shorts_skipped ?? 0}` : '';
        return `Каналы: ${done}/${total} · осталось: ${remaining} · новых видео: ${addedTotal} · обновлено: ${updatedTotal} · ошибок: ${data.errors ?? 0}${shortsCount}. ${current}${stage ? ` — ${stage}${subProgress}` : ''}`;
    }

    const message = data.message || 'Выполняется обновление';
    const messageHasProgress = /\d+\s+из\s+\d+/.test(message);
    const count = data.total && !messageHasProgress ? ` (${data.processed ?? 0}/${data.total})` : '';
    const changes = ` · новых: ${data.added ?? 0} · обновлено: ${data.updated ?? 0} · Shorts: ${data.shorts_skipped ?? 0}`;
    return `${message}${count}${changes}`;
};

export const startYoutubeRefreshToast = (
    progressPath: string,
    title: string,
    isAll = false,
): YoutubeRefreshToast => {
    const id = toast.info({
        autoClose: false,
        loading: true,
        message: 'Подключаюсь к YouTube Bridge…',
        title,
    });
    toast.update({
        id,
        title,
        message: 'Подключаюсь к YouTube Bridge…',
        loading: true,
        autoClose: false,
    });
    let active = true;
    let fetching = false;

    const updateProgress = async () => {
        if (!active || fetching) return;
        fetching = true;
        try {
            const response = await fetch(`${API}${progressPath}`);
            if (!response.ok) return;
            const data = await response.json() as ProgressPayload;
            if (!active) return;
            toast.update({
                id,
                title,
                message: progressMessage(data, isAll),
                loading: true,
                autoClose: false,
            });
        } catch {
            // Сбой одного опроса не должен прерывать сам процесс обновления.
        } finally {
            fetching = false;
        }
    };

    const timer = window.setInterval(() => { void updateProgress(); }, 900);
    void updateProgress();

    const stop = () => {
        if (!active) return false;
        active = false;
        window.clearInterval(timer);
        return true;
    };

    return {
        finish: (message) => {
            if (!stop()) return;
            toast.update({
                id,
                title: 'Обновление YouTube завершено',
                message,
                loading: false,
                autoClose: 7000,
            });
        },
        fail: (message) => {
            if (!stop()) return;
            toast.update({
                id,
                title: 'Ошибка обновления YouTube',
                message,
                loading: false,
                autoClose: 10000,
                color: 'red',
            });
        },
    };
};
