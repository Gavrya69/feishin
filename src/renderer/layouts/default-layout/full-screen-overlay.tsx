import { useEffect } from 'react';
import { AnimatePresence } from 'motion/react';

import { FullScreenPlayer } from '/@/renderer/features/player/components/full-screen-player';
import { useFullScreenPlayerStore, useGeneralSettings } from '/@/renderer/store';
import { useSetFullScreenPlayerStore } from '/@/renderer/store/full-screen-player.store';

export const FullScreenOverlay = () => {
    const { expanded: isFullScreenPlayerExpanded, visualizerExpanded } = useFullScreenPlayerStore();
    const generalSettings = useGeneralSettings();
    const setStore = useSetFullScreenPlayerStore();

    // This overlay stays mounted while the player is closed, so Escape can both
    // open and close it. Listening only inside FullScreenPlayer misses the open case.
    useEffect(() => {
        if (!generalSettings.fullscreenEscapeCloses) return;
        const onKeyDown = (event: KeyboardEvent) => {
            if (event.key !== 'Escape' || event.defaultPrevented) return;
            if (event.target instanceof HTMLElement && (event.target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName))) return;
            event.preventDefault();
            event.stopPropagation();
            if (isFullScreenPlayerExpanded || visualizerExpanded) {
                setStore({ expanded: false, visualizerExpanded: false, visualizerReturnToPlayer: false });
            } else {
                setStore({ expanded: true, visualizerExpanded: false, visualizerReturnToPlayer: false });
            }
        };
        window.addEventListener('keydown', onKeyDown, true);
        return () => window.removeEventListener('keydown', onKeyDown, true);
    }, [generalSettings.fullscreenEscapeCloses, isFullScreenPlayerExpanded, visualizerExpanded, setStore]);

    return (
        <AnimatePresence initial={false}>
            {isFullScreenPlayerExpanded && <FullScreenPlayer />}
        </AnimatePresence>
    );
};
