import { useCallback, useEffect, useRef } from 'react';

import { usePlayerEvents } from '/@/renderer/features/player/audio-player/hooks/use-player-events';
import { enqueueYouTubeCache, watchYouTubeCache } from '/@/renderer/features/youtube/api/youtube-audio';
import { youtubeRequest as request } from '/@/renderer/features/youtube/api/youtube-client';
import { usePlayerStore } from '/@/renderer/store/player.store';
import { PlayerRepeat, PlayerShuffle } from '/@/shared/types/types';


export const YouTubeQueuePrefetch = () => {
    const prefetchCount = useRef(3);
    const inFlight = useRef(new Set<string>());

    useEffect(() => {
        let cancelled = false;
        const loadSettings = async () => {
            try {
                const settings = await request<{ prefetch_count?: number }>('/cache/settings', { cache: 'no-store' });
                if (!cancelled && Number.isInteger(settings.prefetch_count)) {
                    prefetchCount.current = Math.max(0, Math.min(10, settings.prefetch_count));
                }
            } catch {
                // Bridge может быть остановлен; при следующем событии очереди попробуем снова.
            }
        };
        void loadSettings();
        const timer = window.setInterval(loadSettings, 30000);
        return () => {
            cancelled = true;
            window.clearInterval(timer);
        };
    }, []);

    const prefetchUpcoming = useCallback(() => {
        const state = usePlayerStore.getState();
        const queue = state.getQueueOrder().items;
        const currentSong = state.getCurrentSong();
        const orderedIndexes = state.player.shuffle === PlayerShuffle.TRACK && state.queue.shuffled.length > 0
            ? state.queue.shuffled
            : queue.map((_, index) => index);
        const currentQueueIndex = currentSong ? queue.findIndex((song) => song._uniqueId === currentSong._uniqueId) : -1;
        const playbackIndex = orderedIndexes.indexOf(currentQueueIndex);
        const upcoming = playbackIndex >= 0
            ? orderedIndexes.slice(playbackIndex + 1, playbackIndex + 1 + prefetchCount.current).map((index) => queue[index]).filter((song): song is (typeof queue)[number] => Boolean(song))
            : [];

        const schedule = async (song: (typeof queue)[number], priority = false, waitUntilReady = false) => {
            if (song._serverId !== 'youtube-bridge') return;

            if (inFlight.current.has(song.id)) {
                if (priority) await enqueueYouTubeCache(song.id, true).catch(() => undefined);
                if (waitUntilReady) await watchYouTubeCache(song.id, song.name);
                return;
            }

            inFlight.current.add(song.id);
            let watcher: Promise<void> | undefined;
            try {
                await enqueueYouTubeCache(song.id, priority);
                watcher = watchYouTubeCache(song.id, song.name);
                // Do not schedule later videos until the current one is ready or
                // has reached a terminal error state. This preserves first-play priority.
                if (waitUntilReady) await watcher;
            } catch {
                // Cache status events handle removal and user-facing notifications.
            } finally {
                if (waitUntilReady || !watcher) inFlight.current.delete(song.id);
                else void watcher.finally(() => inFlight.current.delete(song.id));
            }
        };

        // Queue the current video first and wait for its terminal cache state.
        // Upcoming videos are enqueued afterwards in playback order.
        void (async () => {
            if (currentSong?._serverId === 'youtube-bridge') {
                await schedule(currentSong, true, true);
            }
            for (const song of upcoming) {
                await schedule(song, false, false);
            }
        })();
    }, []);

    usePlayerEvents(
        {
            onCurrentSongChange: prefetchUpcoming,
            onNextSongInsertion: prefetchUpcoming,
            onPlayerQueueChange: prefetchUpcoming,
        },
        [prefetchUpcoming],
    );

    useEffect(() => {
        prefetchUpcoming();
    }, [prefetchUpcoming]);

    useEffect(() => {
        const onCacheStatus = (event: Event) => {
            const detail = (event as CustomEvent<{ video_id?: string; status?: string }>).detail;
            if (!detail?.video_id || !['error', 'unavailable', 'missing'].includes(detail.status || '')) return;
            const state = usePlayerStore.getState();
            const queue = state.getQueueOrder().items;
            const current = state.getCurrentSong();
            const failedQueuedSongs = queue.filter(
                (song) => song._serverId === 'youtube-bridge' && song.id === detail.video_id,
            );
            if (failedQueuedSongs.length === 0) return;

            if (current?._serverId === 'youtube-bridge' && current.id === detail.video_id) {
                const currentQueueIndex = queue.findIndex((song) => song._uniqueId === current._uniqueId);
                const playbackOrder = state.player.shuffle === PlayerShuffle.TRACK && state.queue.shuffled.length > 0
                    ? state.queue.shuffled
                    : queue.map((_, index) => index);
                const playbackIndex = playbackOrder.indexOf(currentQueueIndex);
                let nextQueueIndex = playbackIndex >= 0 ? playbackOrder[playbackIndex + 1] : undefined;
                if (nextQueueIndex === undefined && state.player.repeat === PlayerRepeat.ALL) {
                    nextQueueIndex = playbackOrder.find((index) => index !== currentQueueIndex);
                }
                const nextSong = nextQueueIndex === undefined ? undefined : queue[nextQueueIndex];
                state.clearSelected([current]);
                const nextIndex = nextSong
                    ? state.getQueueOrder().items.findIndex((song) => song._uniqueId === nextSong._uniqueId)
                    : -1;
                if (nextIndex >= 0) state.mediaPlayByIndex(nextIndex);
                else state.mediaStop();
                return;
            }

            state.clearSelected(failedQueuedSongs);
        };
        window.addEventListener('youtube:cache-status-updated', onCacheStatus);
        return () => window.removeEventListener('youtube:cache-status-updated', onCacheStatus);
    }, []);

    return null;
};
