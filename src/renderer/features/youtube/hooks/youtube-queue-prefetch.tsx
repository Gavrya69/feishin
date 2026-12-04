import { useCallback, useEffect, useRef } from 'react';

import { usePlayerEvents } from '/@/renderer/features/player/audio-player/hooks/use-player-events';
import { enqueueYouTubeCache } from '/@/renderer/features/youtube/api/youtube-audio';
import { usePlayerStore } from '/@/renderer/store/player.store';

const API = 'http://127.0.0.1:8765/public/youtube';

export const YouTubeQueuePrefetch = () => {
    const prefetchCount = useRef(3);
    const inFlight = useRef(new Set<string>());

    useEffect(() => {
        let cancelled = false;
        const loadSettings = async () => {
            try {
                const response = await fetch(`${API}/cache/settings`, { cache: 'no-store' });
                if (!response.ok) return;
                const settings = await response.json();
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
