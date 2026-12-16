import { useCallback, useEffect, useRef } from 'react';

import { usePlayerEvents } from '/@/renderer/features/player/audio-player/hooks/use-player-events';
import { usePlayerSong, usePlayerTimestamp, useSettingsStore } from '/@/renderer/store';
import type { QueueSong } from '/@/shared/types/domain-types';
import { youtubeRequest as request } from '/@/renderer/features/youtube/api/youtube-client';

const BRIDGE_SERVER_ID = 'youtube-bridge';
const STATE_WRITE_INTERVAL_MS = 5000;
const STATE_RETRY_INTERVAL_MS = 5000;

type YoutubeTrack = QueueSong & {
    youtubeData?: { id?: string; duration_seconds?: number | null };
};

type VideoStatePatch = Record<string, unknown>;

type ActiveYoutubeTrack = {
    id: string;
    key: string;
    duration: number;
    completed: boolean;
    writeInFlight: boolean;
    pendingPatch: VideoStatePatch | null;
    retryAfter: number;
    lastWrite: number;
    startedAt: number;
    lastTimestamp: number | null;
    listenedSeconds: number;
    scrobbled: boolean;
    title: string;
    artist: string;
    url: string;
};

async function updateVideoState(id: string, patch: VideoStatePatch) {
    const result = await request<Record<string, unknown>>(`/videos/${id}/state`, {
        method: 'PATCH',
        body: JSON.stringify(patch),
    });
    window.dispatchEvent(new CustomEvent('youtube:state-updated', { detail: result }));
    return result;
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

function queueVideoStatePatch(active: ActiveYoutubeTrack, patch: VideoStatePatch) {
    // Once a completion write is queued, do not overwrite resume_seconds=0 with a
    // later progress tick while the request is in flight or waiting for retry.
    if (active.pendingPatch?.watched === true && patch.watched !== true) {
        void flushVideoStatePatch(active);
        return;
    }
    active.pendingPatch = { ...active.pendingPatch, ...patch };
    void flushVideoStatePatch(active);
}

async function flushVideoStatePatch(active: ActiveYoutubeTrack) {
    if (active.writeInFlight || !active.pendingPatch || Date.now() < active.retryAfter) return;
    active.writeInFlight = true;
    try {
        while (active.pendingPatch) {
            const patch = active.pendingPatch;
            active.pendingPatch = null;
            try {
                await updateVideoState(active.id, patch);
                active.lastWrite = Date.now();
                active.retryAfter = 0;
                if (patch.watched === true) active.completed = true;
            } catch (error) {
                // Keep the write for retry on the next progress tick or player stop.
                active.pendingPatch = patch.watched === true
                    ? { ...active.pendingPatch, ...patch }
                    : { ...patch, ...active.pendingPatch };
                active.retryAfter = Date.now() + STATE_RETRY_INTERVAL_MS;
                console.error(`[YouTube] Не удалось сохранить состояние видео ${active.id}`, error);
                // A track may already have left the queue by the time the request
                // fails, so schedule a retry independent of future progress events.
                window.setTimeout(() => {
                    void flushVideoStatePatch(active);
                }, STATE_RETRY_INTERVAL_MS);
                break;
            }
        }
    } finally {
        active.writeInFlight = false;
    }
}

export const YouTubePlaybackTracker = () => {
    const currentSong = usePlayerSong();
    const timestamp = usePlayerTimestamp();
    const scrobbleSettings = useSettingsStore((state) => state.playback.scrobble);
    const activeRef = useRef<ActiveYoutubeTrack | null>(null);

    const markWatched = useCallback((active: ActiveYoutubeTrack | null) => {
        if (!active || active.completed) return;
        queueVideoStatePatch(active, { resume_seconds: 0, watched: true });
    }, []);

    const onCurrentSongChange = useCallback((song: QueueSong | undefined) => {
        const previous = activeRef.current;
        if (previous) {
            const durationSeconds = previous.duration > 0 ? previous.duration / 1000 : 0;
            const reachedEnd = durationSeconds > 0
                && previous.lastTimestamp !== null
                && previous.lastTimestamp >= Math.max(0, durationSeconds - 5);
            if (reachedEnd || (durationSeconds > 0 && previous.listenedSeconds >= durationSeconds * 0.9)) {
                markWatched(previous);
            } else if (previous.lastTimestamp !== null && previous.lastTimestamp > 0 && !previous.completed) {
                queueVideoStatePatch(previous, { resume_seconds: previous.lastTimestamp });
            }
        }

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
            duration: Number(youtubeSong.duration) || (Number(youtubeSong.youtubeData?.duration_seconds) || 0) * 1000,
            completed: false,
            writeInFlight: false,
            pendingPatch: null,
            retryAfter: 0,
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

        // Initialize state immediately; this also verifies that the tracker has
        // identified the same ID as the Bridge database before progress is saved.
        queueVideoStatePatch(active, {
            resume_seconds: 0,
            increment_play_count: true,
            last_played_at: new Date().toISOString(),
        });
    }, [markWatched]);

    const onPlayerProgress = useCallback((nextTimestamp: number) => {
        const active = activeRef.current;
        if (!active || !Number.isFinite(nextTimestamp) || nextTimestamp < 0) return;

        const now = Date.now();
        const durationSeconds = active.duration > 0 ? active.duration / 1000 : 0;
        const previousTimestamp = active.lastTimestamp;

        // The global timestamp store survives track changes. The first value for
        // each newly selected video is only a baseline, not listening progress.
        if (previousTimestamp === null) {
            active.lastTimestamp = nextTimestamp;
            return;
        }

        if (nextTimestamp !== previousTimestamp) {
            const delta = nextTimestamp - previousTimestamp;
            if (delta > 0 && delta <= 5) active.listenedSeconds += delta;
            active.lastTimestamp = nextTimestamp;
        }

        const listenedEnough = durationSeconds > 0 && active.listenedSeconds >= durationSeconds * 0.9;
        const reachedEnd = durationSeconds > 0 && nextTimestamp >= Math.max(0, durationSeconds - 5);
        if (listenedEnough || reachedEnd) {
            markWatched(active);
        } else if (nextTimestamp > 0 && now - active.lastWrite >= STATE_WRITE_INTERVAL_MS) {
            queueVideoStatePatch(active, { resume_seconds: nextTimestamp });
        } else if (active.pendingPatch) {
            void flushVideoStatePatch(active);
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
        }).catch((error: unknown) => {
            active.scrobbled = false;
            console.error('[YouTube] Не удалось отправить скроббл в ListenBrainz', error);
        });
    }, [scrobbleSettings, markWatched]);

    const onPlayerStop = useCallback(() => {
        const active = activeRef.current;
        if (!active || active.lastTimestamp === null) return;
        const durationSeconds = active.duration > 0 ? active.duration / 1000 : 0;
        if (durationSeconds > 0 && active.lastTimestamp >= Math.max(0, durationSeconds - 5)) {
            markWatched(active);
        } else if (!active.completed && active.lastTimestamp > 0) {
            queueVideoStatePatch(active, { resume_seconds: active.lastTimestamp });
        }
    }, [markWatched]);

    useEffect(() => {
        if (currentSong) onCurrentSongChange(currentSong);
        else activeRef.current = null;
    }, [currentSong, onCurrentSongChange]);

    useEffect(() => {
        onPlayerProgress(timestamp);
    }, [timestamp, onPlayerProgress]);

    usePlayerEvents({ onPlayerStop }, [onPlayerStop]);

    return null;
};
