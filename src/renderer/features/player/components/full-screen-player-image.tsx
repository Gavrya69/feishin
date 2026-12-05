import clsx from 'clsx';
import { AnimatePresence, HTMLMotionProps, motion, Variants } from 'motion/react';
import { CSSProperties, MouseEvent, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import styles from './full-screen-player-image.module.css';

import { useItemImageUrl } from '/@/renderer/components/item-image/item-image';
import { useFullScreenCoverReactivity } from '/@/renderer/features/player/hooks/use-fullscreen-cover-reactivity';
import { SharedFullscreenPlayerMetadata } from '/@/renderer/features/player/components/shared-full-screen-player-metadata';
import {
    useIsRadioActive,
    useRadioPlayer,
} from '/@/renderer/features/radio/hooks/use-radio-player';
import {
    PlayerItem,
    useFullScreenPlayerStore,
    useGeneralSettings,
    useSetFullScreenPlayerStore,
    useNativeAspectRatio,
    usePlayerData,
    usePlayerSong,
} from '/@/renderer/store';
import { formatPartialIsoDateUTC } from '/@/renderer/utils';
import { Badge } from '/@/shared/components/badge/badge';
import { Center } from '/@/shared/components/center/center';
import { Flex } from '/@/shared/components/flex/flex';
import { Icon } from '/@/shared/components/icon/icon';
import { useSetState } from '/@/shared/hooks/use-set-state';
import { ExplicitStatus, LibraryItem } from '/@/shared/types/domain-types';

const imageVariants: Variants = {
    closed: {
        opacity: 0,
        transition: {
            duration: 0.8,
            ease: 'linear',
        },
    },
    initial: {
        opacity: 0,
    },
    open: (custom) => {
        const { isOpen } = custom;
        return {
            opacity: isOpen ? 1 : 0,
            transition: {
                duration: 0.4,
                ease: 'linear',
            },
        };
    },
};

const MotionImage = motion.img;

const ImageWithPlaceholder = ({
    className,
    explicit,
    placeholderIcon = 'itemAlbum',
    ...props
}: HTMLMotionProps<'img'> & {
    explicit?: boolean;
    placeholder?: string;
    placeholderIcon?: 'itemAlbum' | 'radio';
}) => {
    const nativeAspectRatio = useNativeAspectRatio();
    const useImageAspectRatio = useFullScreenPlayerStore((state) => state.useImageAspectRatio);

    if (!props.src) {
        return (
            <Center
                onClick={(event) => props.onClick?.(event as unknown as MouseEvent<HTMLImageElement>)}
                style={{
                    background: 'var(--theme-colors-surface)', 
                    borderRadius: 'var(--theme-card-default-radius)',
                    height: '100%',
                    width: '100%',
                }}
            >
                <Icon color="muted" icon={placeholderIcon} size="25%" />
            </Center>
        );
    }

    return (
        <MotionImage
            className={clsx(styles.image, className, {
                [styles.censored]: explicit,
            })}
            style={{
                objectFit: nativeAspectRatio || useImageAspectRatio ? 'contain' : 'cover',
                width: nativeAspectRatio || useImageAspectRatio ? 'auto' : '100%',
            }}
            {...props}
        />
    );
};

export const FullScreenPlayerImage = () => {
    const { t } = useTranslation();
    const mainImageRef = useRef<HTMLDivElement | null>(null);
    const [imageContainerWidth, setImageContainerWidth] = useState<null | number>(null);

    const isRadioActive = useIsRadioActive();
    const { currentStationArt: currentRadioStationArt } = useRadioPlayer();

    const currentSong = usePlayerSong();
    const { nextSong } = usePlayerData();
    const { blurExplicitImages, playerItems, fullscreenCoverClickToggle } = useGeneralSettings();
    const setFullScreenPlayerStore = useSetFullScreenPlayerStore();
    const {
        coverArtSize, titleDisplayType, titleLineCount, coverGlowColor, coverGlowRadius,
        coverGlowIntensity, coverScaleMultiplier,
    } = useFullScreenPlayerStore();
    const coverReaction = useFullScreenCoverReactivity();
    const normalizedGlowColor = /^#[0-9a-f]{6}$/i.test(coverGlowColor) ? coverGlowColor : '#66ccff';
    const coverGlowAlpha = Math.min(1, Math.max(0, coverReaction.glow * coverGlowIntensity));
    const coverGlowRgba = `${normalizedGlowColor}${Math.round(coverGlowAlpha * 255).toString(16).padStart(2, '0')}`;
    const safeCoverScaleMultiplier = Math.min(1.20, Math.max(1, coverScaleMultiplier));
    const coverScale = 1 + (safeCoverScaleMultiplier - 1) * coverReaction.scale;

    const currentImageUrl = useItemImageUrl({
        id: currentSong?.imageId || undefined,
        imageUrl: currentSong?.imageUrl,
        itemType: LibraryItem.SONG,
        serverId: currentSong?._serverId,
        type: 'fullScreenPlayer',
    });

    const nextImageUrl = useItemImageUrl({
        id: nextSong?.imageId || undefined,
        imageUrl: nextSong?.imageUrl,
        itemType: LibraryItem.SONG,
        serverId: nextSong?._serverId,
        type: 'fullScreenPlayer',
    });

    const radioImage = useItemImageUrl({
        id: currentRadioStationArt?.imageId || undefined,
        itemType: LibraryItem.RADIO_STATION,
        serverId: currentRadioStationArt?.serverId,
        type: 'fullScreenPlayer',
    });

    const [imageState, setImageState] = useSetState({
        bottomExplicit: nextSong?.explicitStatus === ExplicitStatus.EXPLICIT,
        bottomImage: nextImageUrl,
        current: 0,
        topExplicit: currentSong?.explicitStatus === ExplicitStatus.EXPLICIT,
        topImage: currentImageUrl,
    });

    const isItemEnabled = (item: PlayerItem) =>
        !playerItems.find((entry) => entry.id === item)?.disabled;
    const showTitle = isItemEnabled(PlayerItem.TITLE);
    const showArtist = isItemEnabled(PlayerItem.ARTIST);
    const showAlbum = isItemEnabled(PlayerItem.ALBUM);

    // Track previous song to detect changes
    const previousSongRef = useRef<string | undefined>(currentSong?._uniqueId);
    const imageStateRef = useRef(imageState);

    // Image URLs may resolve after the song metadata. Keep both transition layers
    // synchronized with the latest URL instead of leaving the placeholder cached.
    useEffect(() => {
        setImageState((previous) => ({
            ...previous,
            ...(previous.current === 0
                ? { topImage: currentImageUrl || '', bottomImage: nextImageUrl || '' }
                : { bottomImage: currentImageUrl || '', topImage: nextImageUrl || '' }),
        }));
    }, [currentImageUrl, nextImageUrl, setImageState]);

    const builtDataItems = {
        bit_depth: currentSong?.bitDepth && <Badge>{currentSong?.bitDepth} bit</Badge>,
        bit_rate: currentSong?.bitRate && <Badge>{currentSong?.bitRate} kbps</Badge>,
        bpm: currentSong?.bpm && (
            <Badge>
                {currentSong?.bpm} {t('common.bpm')}
            </Badge>
        ),
        codec: currentSong?.container && <Badge>{currentSong?.container}</Badge>,
        date: currentSong?.date && <Badge>{formatPartialIsoDateUTC(currentSong?.date)}</Badge>,
        disc_number: currentSong?.discNumber && (
            <Badge>
                {t('common.disc')} {currentSong?.discNumber}
            </Badge>
        ),
        genres:
            currentSong?.genres &&
            currentSong?.genres
                .slice(0, 2)
                .map((genre) => <Badge key={genre.id}>{genre.name}</Badge>),
        release_date: currentSong?.releaseDate && (
            <Badge>{formatPartialIsoDateUTC(currentSong?.releaseDate)}</Badge>
        ),
        release_type: currentSong?.tags?.releasetype && (
            <Badge>{currentSong?.tags?.releasetype[0]}</Badge>
        ),
        release_year: currentSong?.releaseYear && <Badge>{currentSong?.releaseYear}</Badge>,
        sample_rate: currentSong?.sampleRate && <Badge>{currentSong?.sampleRate / 1000} kHz</Badge>,
        track_number: currentSong?.trackNumber && (
            <Badge>
                {t('common.trackNumber')} {currentSong?.trackNumber}
            </Badge>
        ),
        year: currentSong?.year && <Badge>{currentSong?.year}</Badge>,
    };

    const showMetadata =
        playerItems.some((i) => !i.disabled && builtDataItems[i.id]) ||
        showTitle ||
        showArtist ||
        showAlbum;
    // Reserve room below the centered cover when track information is visible.
    const effectiveCoverArtSize = showMetadata ? Math.min(coverArtSize, 80) : coverArtSize;

    useLayoutEffect(() => {
        const updateImageContainerWidth = () => {
            if (mainImageRef.current) {
                const width = mainImageRef.current.getBoundingClientRect().width;
                setImageContainerWidth(width);
            }
        };

        updateImageContainerWidth();
        window.addEventListener('resize', updateImageContainerWidth);

        return () => window.removeEventListener('resize', updateImageContainerWidth);
    }, []);

    useLayoutEffect(() => {
        const updateImageContainerWidth = () => {
            if (mainImageRef.current) {
                const width = mainImageRef.current.getBoundingClientRect().width;
                setImageContainerWidth(width);
            }
        };

        updateImageContainerWidth();
    }, [titleDisplayType, titleLineCount, effectiveCoverArtSize]);

    // Keep ref in sync
    useEffect(() => {
        imageStateRef.current = imageState;
    }, [imageState]);

    // Keep the active image URL synchronized when the image resolver finishes after the track changed.
    useEffect(() => {
        if (isRadioActive) return;
        if (imageState.current === 0) {
            setImageState({ topImage: currentImageUrl, topExplicit: currentSong?.explicitStatus === ExplicitStatus.EXPLICIT });
        } else {
            setImageState({ bottomImage: currentImageUrl, bottomExplicit: currentSong?.explicitStatus === ExplicitStatus.EXPLICIT });
        }
    }, [currentImageUrl, currentSong?._uniqueId, currentSong?.explicitStatus, imageState.current, isRadioActive, setImageState]);

    // Update images when song or size changes (skip when playing radio - no album art)
    useEffect(() => {
        if (isRadioActive) {
            return;
        }
        if (currentSong?._uniqueId === previousSongRef.current) {
            return;
        }

        const isTop = imageStateRef.current.current === 0;

        setImageState({
            bottomExplicit:
                (isTop ? currentSong?.explicitStatus : nextSong?.explicitStatus) ===
                ExplicitStatus.EXPLICIT,
            bottomImage: isTop ? currentImageUrl : nextImageUrl,
            current: isTop ? 1 : 0,
            topExplicit:
                (isTop ? nextSong?.explicitStatus : currentSong?.explicitStatus) ===
                ExplicitStatus.EXPLICIT,
            topImage: isTop ? nextImageUrl : currentImageUrl,
        });

        previousSongRef.current = currentSong?._uniqueId;
    }, [
        isRadioActive,
        currentSong?._uniqueId,
        currentImageUrl,
        nextSong?._uniqueId,
        nextImageUrl,
        setImageState,
        currentSong?.explicitStatus,
        nextSong?.explicitStatus,
    ]);

    const handleFullscreenCoverClick = (event: MouseEvent) => {
        if (!fullscreenCoverClickToggle) return;
        event.stopPropagation();
        setFullScreenPlayerStore({ expanded: false, visualizerExpanded: false, visualizerReturnToPlayer: false });
    };

    return (
        <Flex
            align="center"
            className={clsx(styles.playerContainer, 'full-screen-player-image-container')}
            direction="column"
            h="100%"
            justify="center"
            p="1rem"
            style={{ '--cover-art-size-half': `${effectiveCoverArtSize / 2}%` } as CSSProperties}
            w="100%"
        >
            <div
                className={styles.imageContainer}
                ref={mainImageRef}
                style={{
                    maxHeight: `${effectiveCoverArtSize}%`,
                    '--cover-glow-radius': `${coverGlowRadius}px`,
                    '--cover-glow-color': coverGlowRgba,
                    '--cover-reactive-scale': coverScale,
                } as CSSProperties}
            >
                <AnimatePresence initial={false} mode="sync">
                    {!isRadioActive && imageState.current === 0 && (
                        <ImageWithPlaceholder
                            animate="open"
                            className={clsx("full-screen-player-image", { [styles.clickableCover]: fullscreenCoverClickToggle })}
                            onClick={handleFullscreenCoverClick}
                            custom={{ isOpen: imageState.current === 0 }}
                            draggable={false}
                            exit="closed"
                            explicit={blurExplicitImages && imageState.topExplicit}
                            initial="closed"
                            key={`top-${currentSong?._uniqueId || 'none'}`}
                            placeholder="var(--theme-colors-foreground-muted)"
                            src={imageState.topImage || ''}
                            variants={imageVariants}
                        />
                    )}

                    {!isRadioActive && imageState.current === 1 && (
                        <ImageWithPlaceholder
                            animate="open"
                            className={clsx("full-screen-player-image", { [styles.clickableCover]: fullscreenCoverClickToggle })}
                            onClick={handleFullscreenCoverClick}
                            custom={{ isOpen: imageState.current === 1 }}
                            draggable={false}
                            exit="closed"
                            explicit={blurExplicitImages && imageState.bottomExplicit}
                            initial="closed"
                            key={`bottom-${currentSong?._uniqueId || 'none'}`}
                            placeholder="var(--theme-colors-foreground-muted)"
                            src={imageState.bottomImage || ''}
                            variants={imageVariants}
                        />
                    )}

                    {isRadioActive && (
                        <ImageWithPlaceholder
                            animate="open"
                            className={clsx("full-screen-player-image", { [styles.clickableCover]: fullscreenCoverClickToggle })}
                            onClick={handleFullscreenCoverClick}
                            custom={{ isOpen: true }}
                            draggable={false}
                            exit="closed"
                            initial="closed"
                            key="radio"
                            placeholder="var(--theme-colors-foreground-muted)"
                            placeholderIcon="radio"
                            src={radioImage || ''}
                            variants={imageVariants}
                        />
                    )}
                </AnimatePresence>
            </div>
            <SharedFullscreenPlayerMetadata imageContainerWidth={imageContainerWidth} topOffset={2.5} />
        </Flex>
    );
};
