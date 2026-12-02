import formatDuration from 'format-duration';
import { useEffect, useRef, useState } from 'react';

import { CustomPlayerbarSlider } from './playerbar-slider';

import { usePlayer } from '/@/renderer/features/player/context/player-context';
import { usePlayerSong, usePlayerTimestamp } from '/@/renderer/store';

interface PlayerbarSeekSliderProps {
    max: number;
    min: number;
}

const SEEK_RESOLVE_MS = 1000;

export const PlayerbarSeekSlider = ({ max, min }: PlayerbarSeekSliderProps) => {
    const [isSeeking, setIsSeeking] = useState(false);
    const [seekValue, setSeekValue] = useState(0);
    const currentTime = usePlayerTimestamp();
    const currentSong = usePlayerSong();
    const { mediaSeekToTimestamp } = usePlayer();
    const releasedAtRef = useRef<null | number>(null);
    const pointerDownRef = useRef(false);
    const suppressClickRef = useRef(false);
    const suppressClickTimerRef = useRef<number | undefined>(undefined);

    // A previous track may have left the seek target at its end position.
    // Track identity, not elapsed time, determines when that temporary state ends.
    useEffect(() => {
        setIsSeeking(false);
        setSeekValue(currentTime);
        releasedAtRef.current = null;
    }, [currentSong?.id]);

    useEffect(() => {
        const handlePointerUp = () => {
            if (!pointerDownRef.current) return;
            pointerDownRef.current = false;
            suppressClickRef.current = true;
            if (suppressClickTimerRef.current !== undefined) {
                window.clearTimeout(suppressClickTimerRef.current);
            }
            suppressClickTimerRef.current = window.setTimeout(() => {
                suppressClickRef.current = false;
                suppressClickTimerRef.current = undefined;
            }, 250);
        };
        const handleClickCapture = (event: MouseEvent) => {
            if (!suppressClickRef.current) return;
            suppressClickRef.current = false;
            if (suppressClickTimerRef.current !== undefined) {
                window.clearTimeout(suppressClickTimerRef.current);
                suppressClickTimerRef.current = undefined;
            }
            event.preventDefault();
            event.stopPropagation();
            event.stopImmediatePropagation();
        };
        document.addEventListener('pointerup', handlePointerUp, true);
        document.addEventListener('click', handleClickCapture, true);
        return () => {
            document.removeEventListener('pointerup', handlePointerUp, true);
            document.removeEventListener('click', handleClickCapture, true);
            if (suppressClickTimerRef.current !== undefined) {
                window.clearTimeout(suppressClickTimerRef.current);
            }
        };
    }, []);

    // Resolve isSeeking once currentTime catches up to the seek target, or after
    // a timeout - but only once the slider has actually been released
    // (onChangeEnd), so holding it still mid-drag (without releasing) never gets
    // interrupted/snapped back to the live position. Both checks ride on the
    // currentTime poll itself (which fires every ~500ms) rather than a
    // separately armed setTimeout, so the resolve can't be silently cancelled
    // and left stuck once it is eligible to run.
    useEffect(() => {
        if (!isSeeking || releasedAtRef.current === null) {
            return;
        }

        const closeEnough = Math.abs(currentTime - seekValue) < 0.5;
        const timedOut = Date.now() - releasedAtRef.current > SEEK_RESOLVE_MS;

        if (closeEnough || timedOut) {
            setIsSeeking(false);
            releasedAtRef.current = null;
        }
    }, [currentTime, isSeeking, seekValue]);

    return (
        <div
            onPointerDownCapture={() => {
                pointerDownRef.current = true;
            }}
            onPointerDown={(event) => event.stopPropagation()}
            onPointerUp={(event) => event.stopPropagation()}
            onClick={(event) => event.stopPropagation()}
        >
            <CustomPlayerbarSlider
                label={(value) => formatDuration(value * 1000)}
                max={max}
                min={min}
                onChange={(e) => {
                    releasedAtRef.current = null;
                    setIsSeeking(true);
                    setSeekValue(e);
                }}
                onChangeEnd={(e) => {
                    setSeekValue(e);
                    mediaSeekToTimestamp(e);

                    if (Math.abs(currentTime - e) < 0.5) {
                        setIsSeeking(false);
                        releasedAtRef.current = null;
                    } else {
                        releasedAtRef.current = Date.now();
                    }
                }}
                onClick={(e) => {
                    e?.stopPropagation();
                }}
                size={6}
                value={isSeeking ? seekValue : currentTime}
                w="100%"
            />
        </div>
    );
};
