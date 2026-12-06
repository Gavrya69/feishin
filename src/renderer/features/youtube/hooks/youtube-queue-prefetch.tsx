import { useCallback, useEffect, useRef } from 'react';

import { usePlayerEvents } from '/@/renderer/features/player/audio-player/hooks/use-player-events';
import { enqueueYouTubeCache, watchYouTubeCache } from '/@/renderer/features/youtube/api/youtube-audio';
import { youtubeRequest as request } from '/@/renderer/features/youtube/api/youtube-client';
import { usePlayerStore } from '/@/renderer/store/player.store';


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
        const count = prefetchCount.current;
        if (!count) return;
        const state = usePlayerStore.getState();
        const queue = state.getQueue().items;
        const upcoming = queue.slice(state.player.index + 1, state.player.index + 1 + count);
        upcoming.forEach((song) => {
            if (song._serverId !== 'youtube-bridge' || inFlight.current.has(song.id)) return;
            inFlight.current.add(song.id);
            void enqueueYouTubeCache(song.id)
                .then(() => watchYouTubeCache(song.id, song.title))
                .catch(() => undefined)
                .finally(() => inFlight.current.delete(song.id));
        });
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

    return null;
};
