import { useEffect, useRef, useState } from 'react';

import { createVisualizerAudioPipeline } from '/@/renderer/features/visualizer/utils/audio-pipeline';
import { useWebAudio } from '/@/renderer/features/player/hooks/use-webaudio';
import { getVisualizerAudioNodes } from '/@/renderer/features/player/utils/get-visualizer-audio-nodes';
import {
    useFullScreenPlayerStore,
    usePlaybackType,
    useSettingsStore,
} from '/@/renderer/store';
import { usePlayerStatus } from '/@/renderer/store/player.store';
import { PlayerStatus } from '/@/shared/types/types';

type CoverEffectLevels = { glow: number; scale: number };
type EffectPrefix = 'coverGlow' | 'coverScale';

const FREQUENCY_RANGES: Record<string, [number, number]> = {
    bass: [20, 250],
    'lower-mid': [250, 500],
    mid: [500, 2000],
    'upper-mid': [2000, 6000],
    treble: [6000, 20000],
};

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

/** Audio-reactive levels for the full-screen album artwork. */
export const useFullScreenCoverReactivity = (): CoverEffectLevels => {
    const settings = useFullScreenPlayerStore();
    const { webAudio } = useWebAudio();
    const playbackType = usePlaybackType();
    const playerStatus = usePlayerStatus();
    const normalizationEnabled = useSettingsStore((state) => state.visualizer.normalizationEnabled);
    const normalizationSensitivity = useSettingsStore((state) => state.visualizer.normalizationSensitivity);
    const settingsRef = useRef(settings);
    settingsRef.current = settings;
    const [levels, setLevels] = useState<CoverEffectLevels>({ glow: 0, scale: 0 });
    const [breathingScale, setBreathingScale] = useState(0.5);

    useEffect(() => {
        if (!settings.coverScaleEnabled || settings.coverScaleReact) return;
        let frame = 0;
        const animate = (timestamp: number) => {
            setBreathingScale(0.5 + 0.5 * Math.sin(timestamp / 1700));
            frame = requestAnimationFrame(animate);
        };
        frame = requestAnimationFrame(animate);
        return () => cancelAnimationFrame(frame);
    }, [settings.coverScaleEnabled, settings.coverScaleReact]);

    useEffect(() => {
        const initial = settingsRef.current;
        const wantsGlow = initial.coverGlowEnabled;
        const wantsScale = initial.coverScaleEnabled;
        const isPlaying = playerStatus === PlayerStatus.PLAYING;
        const context = webAudio?.context;
        const inputNodes = getVisualizerAudioNodes(webAudio, playbackType);

        if ((!wantsGlow && !wantsScale) || !isPlaying || !context || inputNodes.length === 0) {
            setLevels({ glow: wantsGlow && !initial.coverGlowReact ? 1 : 0, scale: 0 });
            return;
        }

        const pipeline = createVisualizerAudioPipeline(context, inputNodes, {
            normalizationEnabled,
            sensitivity: normalizationSensitivity,
        });
        const analyzer = pipeline.analyzer;
        const data = new Uint8Array(analyzer.frequencyBinCount);
        const smoothed: Record<EffectPrefix, number> = { coverGlow: 0, coverScale: 0 };
        let frame = 0;
        let lastTimestamp = 0;
        let lastUiUpdate = 0;
        let destroyed = false;

        const getBandLevel = (prefix: EffectPrefix) => {
            const current = settingsRef.current;
            const mode = current[`${prefix}Frequency`];
            const [minHz, maxHz] = mode === 'custom'
                ? [current[`${prefix}MinFreq`], current[`${prefix}MaxFreq`]]
                : FREQUENCY_RANGES[mode] || FREQUENCY_RANGES.bass;
            const minBin = Math.max(0, Math.floor(minHz * analyzer.fftSize / analyzer.context.sampleRate));
            const maxBin = Math.min(data.length - 1, Math.ceil(maxHz * analyzer.fftSize / analyzer.context.sampleRate));
            let sum = 0;
            let count = 0;
            for (let i = minBin; i <= maxBin; i++) {
                const value = data[i] / 255;
                sum += value * value;
                count++;
            }
            return count ? Math.sqrt(sum / count) : 0;
        };

        const getReactiveLevel = (prefix: EffectPrefix, target: number, delta: number) => {
            const current = settingsRef.current;
            const react = current[`${prefix}React`];
            if (!react) return 1;
            const speed = current[`${prefix}Speed`];
            const smoothing = speed <= 0 ? 1 : Math.min(1, delta / speed);
            smoothed[prefix] += (target - smoothed[prefix]) * smoothing;
            const threshold = clamp(current[`${prefix}Threshold`] / 100, 0, 1);
            const aboveThreshold = smoothed[prefix] <= threshold
                ? 0
                : (smoothed[prefix] - threshold) / Math.max(0.001, 1 - threshold);
            const sensitivity = clamp(current[`${prefix}Sensitivity`] / 100, 0, 5);
            return clamp(aboveThreshold * sensitivity, 0, 1);
        };

        const draw = (timestamp: number) => {
            if (destroyed) return;
            analyzer.getByteFrequencyData(data);
            const delta = lastTimestamp ? Math.min(timestamp - lastTimestamp, 100) : 16.67;
            lastTimestamp = timestamp;
            const glowTarget = wantsGlow ? getBandLevel('coverGlow') : 0;
            const scaleTarget = wantsScale ? getBandLevel('coverScale') : 0;
            const glow = wantsGlow ? getReactiveLevel('coverGlow', glowTarget, delta) : 0;
            const scale = wantsScale ? getReactiveLevel('coverScale', scaleTarget, delta) : 0;

            if (timestamp - lastUiUpdate >= 33) {
                lastUiUpdate = timestamp;
                setLevels({ glow, scale });
            }
            frame = requestAnimationFrame(draw);
        };

        frame = requestAnimationFrame(draw);

        return () => {
            destroyed = true;
            cancelAnimationFrame(frame);
            pipeline.destroy();
        };
    }, [
        playerStatus,
        webAudio,
        playbackType,
        normalizationEnabled,
        normalizationSensitivity,
        settings.coverGlowEnabled,
        settings.coverGlowReact,
        settings.coverScaleEnabled,
        settings.coverScaleReact,
    ]);

    // When the scale reaction is disabled, keep a subtle breathing animation rather than
    // leaving an enabled scale effect visually inactive.
    const scale = settings.coverScaleEnabled && !settings.coverScaleReact
        ? breathingScale
        : levels.scale;

    return {
        glow: settings.coverGlowEnabled ? (settings.coverGlowReact ? levels.glow : 1) : 0,
        scale: settings.coverScaleEnabled ? scale : 0,
    };
};
