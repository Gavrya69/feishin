import clsx from 'clsx';
import { AnimatePresence, motion, Variants } from 'motion/react';
import {
    CSSProperties,
    memo,
    ReactNode,
    useEffect,
    useLayoutEffect,
    useRef,
    useState,
} from 'react';
import { useLocation } from 'react-router';

import styles from './full-screen-player.module.css';

import { useItemImageUrl } from '/@/renderer/components/item-image/item-image';
import { FullScreenPlayerImage } from '/@/renderer/features/player/components/full-screen-player-image';
import {
    FullScreenPlayerControls,
    FullScreenPlayerQueue,
} from '/@/renderer/features/player/components/full-screen-player-queue';
import { SharedFullscreenPlayerSettings } from '/@/renderer/features/player/components/shared-full-screen-player-settings';
import {
    useIsRadioActive,
    useRadioPlayer,
} from '/@/renderer/features/radio/hooks/use-radio-player';
import { useFastAverageColor } from '/@/renderer/hooks';
import {
    useFullScreenPlayerStore,
    useFullScreenPlayerStoreActions,
    useGeneralSettings,
    usePlayerData,
    usePlayerSong,
} from '/@/renderer/store';
import { Group } from '/@/shared/components/group/group';
import { LibraryItem } from '/@/shared/types/domain-types';

const mainBackground = 'var(--theme-colors-background)';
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

const getCssEasing = (easing: FullscreenEasing) => {
    switch (easing) {
        case 'linear': return 'linear';
        case 'easeInQuad': return 'cubic-bezier(0.11, 0, 0.5, 0)';
        case 'easeOutQuad': return 'cubic-bezier(0.5, 1, 0.89, 1)';
        case 'easeInCubic': return 'cubic-bezier(0.32, 0, 0.67, 0)';
        default: return 'cubic-bezier(0.33, 1, 0.68, 1)';
    }
};

const backgroundImageVariants: Variants = {
    closed: (custom) => ({
        opacity: 0,
        transition: {
            duration: custom.duration,
            ease: getMotionEasing(custom.ease),
        },
    }),
    initial: {
        opacity: 0,
    },
    open: (custom) => {
        const { duration, isOpen, ease } = custom;
        return {
            opacity: isOpen ? 1 : 0,
            transition: {
                duration,
                ease: getMotionEasing(ease),
            },
        };
    },
};

interface BackgroundImageProps {
    dynamicBackground: boolean | undefined;
    dynamicIsImage: boolean | undefined;
    transitionDuration: number;
    transitionEasing: FullscreenEasing;
}

const BackgroundImage = memo(
    ({ dynamicBackground, dynamicIsImage, transitionDuration, transitionEasing }: BackgroundImageProps) => {
        const currentSong = usePlayerSong();
        const { nextSong } = usePlayerData();

        const currentImageUrl = useItemImageUrl({
            id: currentSong?.imageId || undefined,
            itemType: LibraryItem.SONG,
            type: 'itemCard',
        });

        const nextImageUrl = useItemImageUrl({
            id: nextSong?.imageId || undefined,
            itemType: LibraryItem.SONG,
            type: 'itemCard',
        });

        const [imageState, setImageState] = useState({
            bottomImage: nextImageUrl,
            current: 0,
            topImage: currentImageUrl,
        });

        const previousSongRef = useRef<string | undefined>(currentSong?._uniqueId);
        const imageStateRef = useRef(imageState);

        // Keep ref in sync
        useEffect(() => {
            imageStateRef.current = imageState;
        }, [imageState]);

        // Update images when song changes
        useEffect(() => {
            if (currentSong?._uniqueId === previousSongRef.current) {
                return;
            }

            const isTop = imageStateRef.current.current === 0;

            setImageState({
                bottomImage: isTop ? currentImageUrl : nextImageUrl,
                current: isTop ? 1 : 0,
                topImage: isTop ? nextImageUrl : currentImageUrl,
            });

            previousSongRef.current = currentSong?._uniqueId;
        }, [currentSong?._uniqueId, currentImageUrl, nextSong?._uniqueId, nextImageUrl]);

        if (!dynamicBackground || !dynamicIsImage) {
            return null;
        }

        const getBackgroundImageUrl = (
            imageUrl: string | undefined,
            songId: string | undefined,
            albumId: string | undefined,
        ) => {
            if (!imageUrl || !songId || !albumId) {
                return imageUrl;
            }
            return imageUrl.replace(songId, albumId);
        };

        // Determine which song IDs to use for keys and image URLs
        const topSongId = imageState.current === 0 ? currentSong?._uniqueId : nextSong?._uniqueId;
        const bottomSongId = imageState.current === 0 ? nextSong?._uniqueId : currentSong?._uniqueId;
        const topSong = imageState.current === 0 ? currentSong : nextSong;
        const bottomSong = imageState.current === 0 ? nextSong : currentSong;

        return (
            <AnimatePresence initial={false} mode="sync">
                {imageState.current === 0 && imageState.topImage && (
                    <motion.div
                        animate="open"
                        className={styles.backgroundImage}
                        custom={{ duration: transitionDuration, isOpen: imageState.current === 0, ease: transitionEasing }}
                        exit="closed"
                        initial="closed"
                        key={`top-${topSongId || 'none'}`}
                        style={
                            {
                                backgroundImage: imageState.topImage
                                    ? `url("${getBackgroundImageUrl(
                                          imageState.topImage,
                                          topSong?.id,
                                          topSong?.albumId,
                                      )}"), url("${imageState.topImage}")`
                                    : undefined,
                            } as CSSProperties
                        }
                        variants={backgroundImageVariants}
                    />
                )}

                {imageState.current === 1 && imageState.bottomImage && (
                    <motion.div
                        animate="open"
                        className={styles.backgroundImage}
                        custom={{ duration: transitionDuration, isOpen: imageState.current === 1, ease: transitionEasing }}
                        exit="closed"
                        initial="closed"
                        key={`bottom-${bottomSongId || 'none'}`}
                        style={
                            {
                                backgroundImage: imageState.bottomImage
                                    ? `url("${getBackgroundImageUrl(
                                          imageState.bottomImage,
                                          bottomSong?.id,
                                          bottomSong?.albumId,
                                      )}"), url("${imageState.bottomImage}")`
                                    : undefined,
                            } as CSSProperties
                        }
                        variants={backgroundImageVariants}
                    />
                )}
            </AnimatePresence>
        );
    },
);

BackgroundImage.displayName = 'BackgroundImage';

interface BackgroundImageOverlayProps {
    dynamicBackground: boolean | undefined;
    dynamicImageBlur: number | undefined;
}

const BackgroundImageOverlay = memo(
    ({ dynamicBackground, dynamicImageBlur }: BackgroundImageOverlayProps) => {
        if (!dynamicBackground) {
            return null;
        }

        return (
            <div
                className={styles.backgroundImageOverlay}
                style={
                    {
                        '--image-blur': `${dynamicImageBlur ?? 0}rem`,
                    } as CSSProperties
                }
            />
        );
    },
);

BackgroundImageOverlay.displayName = 'BackgroundImageOverlay';

interface BackgroundOverlayProps {
    dynamicBackground: boolean | undefined;
    opacity: number;
}

const BackgroundOverlay = memo(({ dynamicBackground, opacity }: BackgroundOverlayProps) => {
    if (!dynamicBackground) {
        return null;
    }

    // Opacity is divided by 120 instead of 100, to prevent a complete black background at maximum opacity
    const alpha = Math.min(1, Math.max(0, opacity / 120));

    return (
        <div
            className={styles.backgroundOverlay}
            style={{ backgroundColor: `rgba(0, 0, 0, ${alpha})` }}
        />
    );
});

BackgroundOverlay.displayName = 'BackgroundOverlay';

const containerVariants: Variants = {
    closed: (custom) => ({
        transition: { duration: custom.duration, ease: custom.ease },
        y: '100%',
    }),
    open: (custom) => {
        const { background, dynamicBackground, duration, ease } = custom;
        return {
            backgroundColor: dynamicBackground ? background : mainBackground,
            transition: { duration, ease },
            y: 0,
        };
    },
};

interface PlayerContainerProps {
    children: ReactNode;
    dynamicBackground: boolean | undefined;
    dynamicIsImage: boolean | undefined;
    opacity: number;
}

const PlayerContainer = memo(
    ({ children, dynamicBackground, dynamicIsImage, opacity }: PlayerContainerProps) => {
        const { fullscreenTransitionDuration, fullscreenTransitionEasing } = useGeneralSettings();
        const duration = Math.max(0, Math.min(1000, fullscreenTransitionDuration));
        const ease = getMotionEasing(fullscreenTransitionEasing);
        const currentSong = usePlayerSong();
        const isRadioActive = useIsRadioActive();
        const { currentStationArt: currentRadioStationArt } = useRadioPlayer();

        const imageId = isRadioActive ? currentRadioStationArt?.imageId : currentSong?.imageId;
        const currentImageUrl = isRadioActive
            ? currentRadioStationArt?.imageUrl
            : currentSong?.imageUrl;

        const imageUrl = useItemImageUrl({
            id: imageId || undefined,
            imageUrl: currentImageUrl,
            itemType: LibraryItem.SONG,
            type: 'itemCard',
        });
        const { background } = useFastAverageColor({
            algorithm: 'dominant',
            src: imageUrl,
            srcLoaded: true,
        });

        return (
            <motion.div
                animate="open"
                className={styles.container}
                custom={{ background, dynamicBackground, duration: duration / 1000, ease }}
                exit="closed"
                initial="closed"
                style={{
                    '--fullscreen-transition-duration': `${duration}ms`,
                    '--fullscreen-transition-easing': getCssEasing(fullscreenTransitionEasing),
                    '--fullscreen-cover-dominant-color': background || '#66ccff',
                } as CSSProperties}
                variants={containerVariants}
            >
                <BackgroundImage
                    dynamicBackground={dynamicBackground}
                    dynamicIsImage={dynamicIsImage}
                    transitionDuration={duration / 1000}
                    transitionEasing={fullscreenTransitionEasing}
                />
                <BackgroundOverlay dynamicBackground={dynamicBackground} opacity={opacity} />
                <div className={styles.fullscreenVisualizerEffectsRoot} id="fullscreen-visualizer-effects-root" />
                {children}
            </motion.div>
        );
    },
);

PlayerContainer.displayName = 'PlayerContainer';

export const FullScreenPlayer = () => {
    const { activeTab, dynamicBackground, dynamicImageBlur, dynamicIsImage, opacity, expanded, visualizerExpanded } =
        useFullScreenPlayerStore();
    const generalSettings = useGeneralSettings();
    const { setStore } = useFullScreenPlayerStoreActions();
    const hasActiveModule =
        activeTab === 'queue' ||
        activeTab === 'lyrics' ||
        activeTab === 'visualizer';

    const isRadioActive = useIsRadioActive();
    const { isPlaying: isRadioPlaying } = useRadioPlayer();

    const isPlayingRadio = isRadioActive && isRadioPlaying;
    const effectiveDynamicBackground = dynamicBackground && !isPlayingRadio;

    const location = useLocation();
    const isOpenedRef = useRef<boolean | null>(null);

    useEffect(() => {
        if (!generalSettings.fullscreenEscapeCloses) return;
        const onKeyDown = (event: KeyboardEvent) => {
            if (event.key !== 'Escape' || event.defaultPrevented) return;
            if (event.target instanceof HTMLElement && (event.target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName))) return;
            event.preventDefault();
            event.stopPropagation();
            if (expanded || visualizerExpanded) {
                setStore({ expanded: false, visualizerExpanded: false, visualizerReturnToPlayer: false });
            } else {
                setStore({ expanded: true, visualizerExpanded: false, visualizerReturnToPlayer: false });
            }
        };
        window.addEventListener('keydown', onKeyDown, true);
        return () => window.removeEventListener('keydown', onKeyDown, true);
    }, [generalSettings.fullscreenEscapeCloses, expanded, visualizerExpanded, setStore]);

    useLayoutEffect(() => {
        if (isOpenedRef.current !== null) {
            setStore({ expanded: false });
        }

        isOpenedRef.current = true;
    }, [location, setStore]);

    return (
        <PlayerContainer
            dynamicBackground={effectiveDynamicBackground}
            dynamicIsImage={dynamicIsImage}
            opacity={opacity}
        >
            <Group
                className="full-screen-player-controls-container"
                gap="sm"
                p="0.5rem"
                pos="absolute"
                style={{
                    background: `rgb(var(--theme-colors-background-transparent))`,
                    left: 0,
                    top: 0,
                }}
            >
                <SharedFullscreenPlayerSettings />
            </Group>
            <BackgroundImageOverlay
                dynamicBackground={effectiveDynamicBackground}
                dynamicImageBlur={dynamicImageBlur}
            />
            <div className={styles.responsiveContainer}>
                <div
                    className={clsx(styles.imageColumn, {
                        [styles.imageColumnFull]: !hasActiveModule,
                    })}
                >
                    <FullScreenPlayerImage />
                </div>
                <FullScreenPlayerQueue />
            </div>
            <FullScreenPlayerControls />
        </PlayerContainer>
    );
};
