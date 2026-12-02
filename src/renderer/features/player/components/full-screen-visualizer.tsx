import clsx from 'clsx';
import { motion, Variants } from 'motion/react';
import { lazy, memo, ReactNode, Suspense, useEffect, useLayoutEffect, useRef } from 'react';
import { useLocation } from 'react-router';

import styles from './full-screen-visualizer.module.css';

import { FullScreenVisualizerSongInfo } from '/@/renderer/features/player/components/full-screen-visualizer-song-info';
import { VISUALIZER_FULLSCREEN_TARGET_ID } from '/@/renderer/hooks/use-fullscreen-toggle';
import { useHotkeys } from '/@/renderer/hooks/use-hotkeys';
import { useIsMobile } from '/@/renderer/hooks/use-is-mobile';
import {
    useFullScreenPlayerStore,
    useFullScreenPlayerStoreActions,
} from '/@/renderer/store/full-screen-player.store';
import {
    useGeneralSettings,
    usePlaybackSettings,
    useSettingsStore,
    useWindowSettings,
} from '/@/renderer/store/settings.store';
import { Platform } from '/@/shared/types/types';

const AudioMotionAnalyzerVisualizer = lazy(() =>
    import('../../visualizer/components/audiomotionanalyzer/visualizer').then((module) => ({
        default: module.Visualizer,
    })),
);

const ButterchurnVisualizer = lazy(() =>
    import('../../visualizer/components/butternchurn/visualizer').then((module) => ({
        default: module.Visualizer,
    })),
);

type FullscreenEasing = 'linear' | 'easeInQuad' | 'easeOutQuad' | 'easeInCubic' | 'easeOutCubic';
type MotionEasing = 'linear' | [number, number, number, number];

const getMotionEasing = (easing: FullscreenEasing): MotionEasing => {
    switch (easing) {
        case 'linear': return 'linear';
        case 'easeInQuad': return [0.11, 0, 0.5, 0];
        case 'easeOutQuad': return [0.5, 1, 0.89, 1];
        case 'easeInCubic': return [0.32, 0, 0.67, 0];
        default: return [0.33, 1, 0.68, 1];
    }
};

const containerVariants: Variants = {
    closed: (custom) => ({
        transition: {
            duration: custom.duration,
            ease: custom.ease,
            zIndex: { duration: 0 },
        },
        // Плеер под визуализатором должен становиться доступен сразу при закрытии.
        zIndex: 199,
        y: '100%',
    }),
    open: (custom) => ({
        transition: {
            duration: custom.duration,
            ease: custom.ease,
            zIndex: { duration: 0 },
        },
        zIndex: 200,
        y: 0,
    }),
};

interface VisualizerContainerProps {
    children: ReactNode;
    isExpanded: boolean;
    isMobile?: boolean;
    windowBarStyle: Platform;
}

const VisualizerContainer = memo(
    ({ children, isExpanded, isMobile, windowBarStyle }: VisualizerContainerProps) => {
        const hasWindowBar =
            windowBarStyle === Platform.WINDOWS || windowBarStyle === Platform.MACOS;
        const { fullscreenTransitionDuration, fullscreenTransitionEasing } = useGeneralSettings();
        const duration = Math.max(0, Math.min(1000, fullscreenTransitionDuration)) / 1000;
        const ease = getMotionEasing(fullscreenTransitionEasing as FullscreenEasing);
        return (
            <motion.div
                animate={isExpanded ? 'open' : 'closed'}
                className={clsx(styles.container, {
                    [styles.mobileContainer]: isMobile,
                    [styles.mobileContainerWithWindowBar]: isMobile && hasWindowBar,
                })}
                custom={{ duration, ease }}
                exit="closed"
                initial="closed"
                style={{ pointerEvents: isExpanded ? 'auto' : 'none' }}
                variants={containerVariants}
            >
                {children}
            </motion.div>
        );
    },
);

VisualizerContainer.displayName = 'VisualizerContainer';

export const FullScreenVisualizer = ({ isExpanded = true }: { isExpanded?: boolean }) => {
    const { setStore } = useFullScreenPlayerStoreActions();
    const { visualizerReturnToPlayer } = useFullScreenPlayerStore();
    const { windowBarStyle } = useWindowSettings();
    const { webAudio } = usePlaybackSettings();
    const visualizerType = useSettingsStore((store) => store.visualizer.type);
    const isMobile = useIsMobile();
    const { fullscreenPlayerEscapeToggle } = useGeneralSettings();

    const location = useLocation();
    const isOpenedRef = useRef<boolean | null>(null);

    const handleCloseVisualizer = () => {
        // While fullscreen, Escape is the browser's own "leave fullscreen" gesture.
        // Let it drop back to the expanded-but-windowed visualizer instead of closing.
        if (document.fullscreenElement) return;

        setStore({
            expanded: visualizerReturnToPlayer,
            visualizerExpanded: false,
            visualizerReturnToPlayer: false,
        });
    };

    useHotkeys([[fullscreenPlayerEscapeToggle && isExpanded ? 'Escape' : '', handleCloseVisualizer]]);

    // Never leave the window stuck in fullscreen if the visualizer goes away while
    // fullscreened (route change, close button, etc.).
    useEffect(() => {
        return () => {
            if (document.fullscreenElement) {
                document.exitFullscreen().catch(() => {});
            }
        };
    }, []);

    useLayoutEffect(() => {
        if (isOpenedRef.current !== null) {
            setStore({ visualizerExpanded: false, visualizerReturnToPlayer: false });
        }

        isOpenedRef.current = true;
    }, [location, setStore]);

    return (
        <VisualizerContainer isExpanded={isExpanded} isMobile={isMobile} windowBarStyle={windowBarStyle}>
            <div className={styles.visualizerContainer} id={VISUALIZER_FULLSCREEN_TARGET_ID}>
                {webAudio ? (
                    <Suspense fallback={<></>}>
                        {visualizerType === 'butterchurn' ? (
                            <ButterchurnVisualizer />
                        ) : (
                            <AudioMotionAnalyzerVisualizer />
                        )}
                    </Suspense>
                ) : null}
                <FullScreenVisualizerSongInfo />
            </div>
        </VisualizerContainer>
    );
};
