import { useCallback, useEffect, useRef } from 'react';

import { usePlayerEvents } from '/@/renderer/features/player/audio-player/hooks/use-player-events';
import { usePlayerSong } from '/@/renderer/store';
import type { QueueSong } from '/@/shared/types/domain-types';

const API = 'http://127.0.0.1:8765/public/youtube';
const BRIDGE_SERVER_ID = 'youtube-bridge';

type YoutubeTrack = QueueSong & {
    youtubeData?: { id?: string };
};

type ActiveYoutubeTrack = {
    id: string;
    key: string;
    duration: number;
    completed: boolean;
    lastWrite: number;
};

async function updateVideoState(id: string, patch: Record<string, unknown>) {
    const response = await fetch(`${API}/videos/${id}/state`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
    });
    if (!response.ok) throw new Error(`YouTube Bridge HTTP ${response.status}`);
    const result = await response.json();
    window.dispatchEvent(new CustomEvent('youtube:state-updated', { detail: result }));
}

function getYoutubeVideoId(song: YoutubeTrack | undefined): string | null {
    if (!song) return null;
    const candidate = song.youtubeData?.id || String(song.id || '').replace(/^youtube[-:]/, '');
    const hasYoutubeMarker = song._serverId === BRIDGE_SERVER_ID
        || !!song.youtubeData?.id
        || String(song.albumId || '').startsWith('youtube:')
        || song.tags?.source?.some((source) => /youtube/i.test(source));
    return hasYoutubeMarker && /^[A-Za-z0-9_-]{11}$/.test(candidate) ? candidate : null;
}

export const YouTubePlaybackTracker = () => {
    const currentSong = usePlayerSong();
    const activeRef = useRef<ActiveYoutubeTrack | null>(null);

    const onCurrentSongChange = useCallback(({ song }: { index: number; song: QueueSong | undefined }) => {
        const youtubeSong = song as YoutubeTrack | undefined;
        const id = getYoutubeVideoId(youtubeSong);
        if (!id || !youtubeSong) {
            activeRef.current = null;
            return;
        }

        const key = String(youtubeSong._uniqueId || `${youtubeSong._serverId}:${id}`);
        if (activeRef.current?.key === key) return;

        const active: ActiveYoutubeTrack = {
            id,
            key,
            duration: Number(youtubeSong.duration) || 0,
            completed: false,
            lastWrite: 0,
        };
        activeRef.current = active;
        void updateVideoState(id, {
            increment_play_count: true,
            last_played_at: new Date().toISOString(),
        }).catch(() => undefined);
    }, []);

    const onPlayerProgress = useCallback(({ timestamp }: { timestamp: number }) => {
        const active = activeRef.current;
        if (!active || !Number.isFinite(timestamp) || timestamp < 0) return;
        const now = Date.now();
        const durationSeconds = active.duration > 0 ? active.duration / 1000 : 0;
        const complete = durationSeconds > 0 && timestamp >= durationSeconds * 0.99;
        if (complete && active.completed) return;
        if (!complete && now - active.lastWrite < 10000) return;

        active.lastWrite = now;
        if (complete) active.completed = true;
        void updateVideoState(active.id, {
            resume_seconds: complete ? 0 : timestamp,
            ...(complete ? { watched: true } : {}),
        }).catch(() => undefined);
    }, []);

    usePlayerEvents({ onCurrentSongChange, onPlayerProgress }, [onCurrentSongChange, onPlayerProgress]);

    useEffect(() => {
        if (currentSong) onCurrentSongChange({ index: 0, song: currentSong });
        else activeRef.current = null;
    }, [currentSong, onCurrentSongChange]);

    return null;
};
