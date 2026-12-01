import clsx from 'clsx';
import { lazy, MouseEvent, Suspense, useEffect, useRef, useState } from 'react';

import styles from './playerbar.module.css';

import { CenterControls } from '/@/renderer/features/player/components/center-controls';
import { LeftControls } from '/@/renderer/features/player/components/left-controls';
import { RightControls } from '/@/renderer/features/player/components/right-controls';
import { useIsMobile } from '/@/renderer/hooks/use-is-mobile';
import {
    useFullScreenPlayerStore,
    usePlayerbarOpenDrawer,
    useSetFullScreenPlayerStore,
} from '/@/renderer/store';
import { PlaybackSelectors } from '/@/shared/constants/playback-selectors';
import { Spinner } from '/@/shared/components/spinner/spinner';

const MobilePlayerbar = lazy(() =>
    import('./mobile-playerbar').then((module) => ({
        default: module.MobilePlayerbar,
    })),
);

export const Playerbar = () => {
    const playerbarOpenDrawer = usePlayerbarOpenDrawer();
    const { expanded: isFullScreenPlayerExpanded } = useFullScreenPlayerStore();
    const setFullScreenPlayerStore = useSetFullScreenPlayerStore();
    const isMobile = useIsMobile();

    const [isTransitioning, setIsTransitioning] = useState(false);
    const openingAnimationTimeout = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
    const seekPointerStart = useRef<{ x: number; y: number } | null>(null);
    const suppressNextClick = useRef(false);

    useEffect(
        () => () => {
            if (openingAnimationTimeout.current) {
                clearTimeout(openingAnimationTimeout.current);
            }
        },
        [],
    );

    const handleToggleFullScreenPlayer = (e: MouseEvent<HTMLDivElement>) => {
        if (suppressNextClick.current) {
            suppressNextClick.current = false;
            return;
        }

        const target = e.target;
        if (
            target instanceof Element &&
            target.closest(
                'button, a, input, select, textarea, [role="button"], [role="slider"], [contenteditable="true"]',
            )
        ) {
            return;
        }

        const shouldExpand = !isFullScreenPlayerExpanded;
        setFullScreenPlayerStore({ expanded: shouldExpand });

        setIsTransitioning(true);
        if (openingAnimationTimeout.current) {
            clearTimeout(openingAnimationTimeout.current);
        }
        openingAnimationTimeout.current = setTimeout(() => {
            setIsTransitioning(false);
            openingAnimationTimeout.current = undefined;
        }, 220);
    };

    if (isMobile) {
        return (
            <Suspense fallback={<Spinner />}>
                <MobilePlayerbar />
            </Suspense>
        );
    }

    return (
        <div
            className={clsx(styles.container, PlaybackSelectors.mediaPlayer, {
                [styles.clickable]: playerbarOpenDrawer,
                [styles.opening]: isTransitioning,
            })}
            onPointerDownCapture={(event) => {
                const target = event.target;
                if (target instanceof Element && target.closest('[class*="sliderWrapper"], [class*="slider-wrapper"], [class*="sliderRoot"], [class*="slider-root"], [role="slider"], input[type="range"]')) {
                    seekPointerStart.current = { x: event.clientX, y: event.clientY };
                } else {
                    seekPointerStart.current = null;
                }
            }}
            onPointerMoveCapture={(event) => {
                const start = seekPointerStart.current;
                if (start && (Math.abs(event.clientX - start.x) > 4 || Math.abs(event.clientY - start.y) > 4)) {
                    suppressNextClick.current = true;
                }
            }}
            onPointerUpCapture={() => {
                // Отпускание кнопки после перетаскивания seek-слайдера не должно
                // интерпретироваться как клик по панели и переключать её состояние.
                if (seekPointerStart.current) suppressNextClick.current = true;
                seekPointerStart.current = null;
            }}
            onPointerCancelCapture={() => {
                seekPointerStart.current = null;
                suppressNextClick.current = false;
            }}
            onClick={playerbarOpenDrawer ? handleToggleFullScreenPlayer : undefined}
        >
            <div className={styles.controlsGrid}>
                <div className={styles.leftGridItem}>
                    <LeftControls />
                </div>
                <div className={styles.centerGridItem}>
                    <CenterControls />
                </div>
                <div className={styles.rightGridItem}>
                    <RightControls />
                </div>
            </div>
        </div>
    );
};
