import { useCallback, useEffect, useRef } from 'react';

import { usePlayerEvents } from '/@/renderer/features/player/audio-player/hooks/use-player-events';
import { usePlayerSong, useSettingsStore } from '/@/renderer/store';
import type { QueueSong } from '/@/shared/types/domain-types';
import { youtubeRequest as request } from '/@/renderer/features/youtube/api/youtube-client';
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
    startedAt: number;
    lastTimestamp: number | null;
    listenedSeconds: number;
    scrobbled: boolean;
    title: string;
    artist: string;
    url: string;
};

async function updateVideoState(id: string, patch: Record<string, unknown>) {
    const result = await request<Record<string, unknown>>(`/videos/${id}/state`, {
        method: 'PATCH',
        body: JSON.stringify(patch),
    });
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
    const scrobbleSettings = useSettingsStore((state) => state.playback.scrobble);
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
            startedAt: Math.floor(Date.now() / 1000),
            lastTimestamp: null,
            listenedSeconds: 0,
            scrobbled: false,
            title: String(youtubeSong.name || 'YouTube video'),
            artist: String(youtubeSong.albumArtistName || youtubeSong.artistName || 'YouTube'),
            url: `https://www.youtube.com/watch?v=${id}`,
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
        const complete = durationSeconds > 0 && timestamp >= Math.max(0, durationSeconds - 5);

        // Progress callbacks are in seconds. Ignore seeks and large discontinuities
        // so jumping through a video does not count as listening time.
        if (active.lastTimestamp !== null) {
            const delta = timestamp - active.lastTimestamp;
            if (delta > 0 && delta <= 5) active.listenedSeconds += delta;
        }
        active.lastTimestamp = timestamp;

        if (complete && !active.completed) {
            active.completed = true;
            void updateVideoState(active.id, { resume_seconds: 0, watched: true }).catch(() => undefined);
        } else if (!complete && now - active.lastWrite >= 10000) {
            active.lastWrite = now;
            void updateVideoState(active.id, { resume_seconds: timestamp }).catch(() => undefined);
        }

        const token = scrobbleSettings.listenBrainzToken.trim();
        if (!scrobbleSettings.enabled || !scrobbleSettings.youtubeEnabled || !token || active.scrobbled) return;
        const percentage = durationSeconds > 0 ? (active.listenedSeconds / durationSeconds) * 100 : 0;
        const reachedBySeconds = active.listenedSeconds >= scrobbleSettings.scrobbleAtDuration;
        const reachedByPercentage = percentage >= scrobbleSettings.scrobbleAtPercentage;
        const shouldSubmit = scrobbleSettings.minimumMode === 'seconds'
            ? reachedBySeconds
            : scrobbleSettings.minimumMode === 'percentage'
                ? reachedByPercentage
                : reachedBySeconds || reachedByPercentage;
        if (!shouldSubmit) return;
        active.scrobbled = true;
        void fetch('https://api.listenbrainz.org/1/submit-listens', {
            method: 'POST',
            headers: { Authorization: `Token ${token}`, 'Content-Type': 'application/json' },
            body: JSON.stringify({
                listen_type: 'single',
                payload: [{
                    listened_at: active.startedAt,
                    track_metadata: {
                        artist_name: active.artist,
                        track_name: active.title,
                        additional_info: {
                            duration_ms: active.duration || undefined,
                            media_player: 'Feishin',
                            music_service: 'youtube.com',
                            origin_url: active.url,
                            submission_client: 'Feishin YouTube scrobbler',
                        },
                    },
                }],
            }),
        }).then((response) => {
            if (!response.ok) throw new Error(`ListenBrainz HTTP ${response.status}`);
        }).catch(() => undefined);
    }, [scrobbleSettings]);

    usePlayerEvents({ onCurrentSongChange, onPlayerProgress }, [onCurrentSongChange, onPlayerProgress]);

    useEffect(() => {
        if (currentSong) onCurrentSongChange({ index: 0, song: currentSong });
        else activeRef.current = null;
    }, [currentSong, onCurrentSongChange]);

    return null;
};
