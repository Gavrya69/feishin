import { useEffect } from 'react';

import { youtubeRequest as request } from '/@/renderer/features/youtube/api/youtube-client';
import { toast } from '/@/shared/components/toast/toast';

type YtDlpUpdateStatus = {
    status: 'checking' | 'current' | 'update_available' | 'error' | 'unavailable';
    installed_version?: string | null;
    latest_version?: string | null;
    update_available?: boolean | null;
    checked_at?: string | null;
};

const NOTIFICATION_KEY = 'feishin-ytdlp-update-notification';
const ONE_DAY_MS = 24 * 60 * 60 * 1000;
const CHECKING_RETRY_MS = 5_000;
const ERROR_RETRY_MS = 15 * 60 * 1000;
const IDLE_POLL_MS = 6 * 60 * 60 * 1000;

function shouldNotify(version: string): boolean {
    try {
        const previous = JSON.parse(window.localStorage.getItem(NOTIFICATION_KEY) || 'null') as {
            version?: string;
            notifiedAt?: number;
        } | null;
        if (previous?.version === version && Number.isFinite(previous.notifiedAt)
            && Date.now() - Number(previous.notifiedAt) < ONE_DAY_MS) {
            return false;
        }
        window.localStorage.setItem(NOTIFICATION_KEY, JSON.stringify({ version, notifiedAt: Date.now() }));
        return true;
    } catch {
        // If storage is unavailable, the mounted hook still polls infrequently; don't block the notification.
        return true;
    }
}

/** Checks the Bridge's cached PyPI status and warns without installing anything automatically. */
export function useYtDlpUpdateCheck(): void {
    useEffect(() => {
        let cancelled = false;
        let timer: number | undefined;

        const schedule = (delay: number) => {
            if (!cancelled) timer = window.setTimeout(check, delay);
        };

        const check = async () => {
            try {
                const result = await request<YtDlpUpdateStatus>('/system/updates');
                if (cancelled) return;

                if (result.status === 'update_available' && result.latest_version && result.installed_version) {
                    if (shouldNotify(result.latest_version)) {
                        toast.warn({
                            id: `yt-dlp-update-${result.latest_version}`,
                            autoClose: false,
                            message: `Доступно обновление yt-dlp: ${result.installed_version} → ${result.latest_version}. Чтобы обновить: останови Bridge и выполни .\\tools\\bridge\\scripts\\update-yt-dlp.ps1, затем запусти Bridge снова. Автоматическая установка не выполняется.`,
                        });
                    }
                    schedule(IDLE_POLL_MS);
                    return;
                }
                if (result.status === 'checking' || result.status === 'unavailable') {
                    schedule(CHECKING_RETRY_MS);
                } else if (result.status === 'error') {
                    schedule(ERROR_RETRY_MS);
                } else {
                    schedule(IDLE_POLL_MS);
                }
            } catch {
                // Bridge may still be starting or temporarily offline; retry silently.
                schedule(ERROR_RETRY_MS);
            }
        };

        schedule(CHECKING_RETRY_MS);
        return () => {
            cancelled = true;
            if (timer !== undefined) window.clearTimeout(timer);
        };
    }, []);
}
