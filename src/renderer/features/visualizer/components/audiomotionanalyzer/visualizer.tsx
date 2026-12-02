import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import styles from './visualizer.module.css';

import {
    createVisualizerAudioPipeline,
    type VisualizerAudioPipeline,
} from '/@/renderer/features/visualizer/utils/audio-pipeline';
import {
    createAdaptiveReactionState,
    getFrequencyBandRms,
    updateAudioReaction,
    type AdaptiveReactionState,
    type AudioReactionMode,
} from '/@/renderer/features/visualizer/utils/adaptive-audio-reaction';

import { useWebAudio } from '/@/renderer/features/player/hooks/use-webaudio';
import { useItemImageUrl } from '/@/renderer/components/item-image/item-image';
import { useFastAverageColor } from '/@/renderer/hooks/use-fast-average-color';
import { getVisualizerAudioNodes } from '/@/renderer/features/player/utils/get-visualizer-audio-nodes';
import { openVisualizerSettingsModal } from '/@/renderer/features/player/utils/open-visualizer-settings-modal';
import { ComponentErrorBoundary } from '/@/renderer/features/shared/components/component-error-boundary';
import { usePlaybackType, usePlayerSong, useSettingsStore } from '/@/renderer/store';
import {
    useFullScreenPlayerStore,
    useFullScreenPlayerStoreActions,
} from '/@/renderer/store/full-screen-player.store';
import { usePlayerStatus } from '/@/renderer/store/player.store';
import { ActionIcon } from '/@/shared/components/action-icon/action-icon';
import { Group } from '/@/shared/components/group/group';
import { PlayerStatus, PlayerType } from '/@/shared/types/types';
import { LibraryItem } from '/@/shared/types/domain-types';

interface VisualizerProps {
    isPersistentMergedLayer?: boolean;
    mergeFullscreen?: boolean;
    spectrumRadial?: boolean;
    spectrumCoverColor?: boolean;
}

const VisualizerInner = ({
    isPersistentMergedLayer = false,
    mergeFullscreen = false,
    spectrumRadial,
    spectrumCoverColor = false,
}: VisualizerProps) => {
    const { webAudio } = useWebAudio();
    const canvasRef = useRef<HTMLDivElement>(null);
    const visualizerRootRef = useRef<HTMLDivElement>(null);
    const effectsCanvasRef = useRef<HTMLCanvasElement>(null);
    const spectrumGlowCanvasRef = useRef<HTMLCanvasElement>(null);
    const particlesCanvasRef = useRef<HTMLCanvasElement>(null);
    const reactionStatesRef = useRef<Record<string, AdaptiveReactionState>>({});
    const audioPipelineRef = useRef<VisualizerAudioPipeline | undefined>(undefined);
    const visualizer = useSettingsStore((store) => store.visualizer);
    const reactionModeRef = useRef<AudioReactionMode>(visualizer.reactionMode ?? 'adaptive');
    reactionModeRef.current = visualizer.reactionMode ?? 'adaptive';
    const playbackType = usePlaybackType();
    const opacity = useSettingsStore((store) => store.visualizer.audiomotionanalyzer.opacity);
    const normalizationEnabled = useSettingsStore((store) => store.visualizer.normalizationEnabled);
    const normalizationSensitivity = useSettingsStore((store) => store.visualizer.normalizationSensitivity);
    const [motion, setMotion] = useState<any>();
    const [libraryLoaded, setLibraryLoaded] = useState(false);
    const [displayFps, setDisplayFps] = useState(0);
    const [mergedEffectsRoot, setMergedEffectsRoot] = useState<HTMLElement | null>(null);
    const AudioMotionAnalyzerRef = useRef<any>(null);
    const pauseTimerRef = useRef<NodeJS.Timeout | undefined>(undefined);
    const playerStatus = usePlayerStatus();
    const { expanded, visualizerExpanded } = useFullScreenPlayerStore();
    const isPlaying = playerStatus === PlayerStatus.PLAYING;
    const amaSettings =
        visualizer.type === 'audiomotionanalyzer' ? visualizer.audiomotionanalyzer : undefined;
    const amaSettingsRef = useRef(amaSettings);
    amaSettingsRef.current = amaSettings;

    useEffect(() => {
        if (!mergeFullscreen) {
            setMergedEffectsRoot(null);
            return;
        }

        setMergedEffectsRoot(document.getElementById('fullscreen-visualizer-effects-root'));
    }, [mergeFullscreen]);

    useEffect(() => {
        let isMounted = true;

        const loadLibrary = async () => {
            try {
                const module = await import('audiomotion-analyzer');
                if (isMounted) {
                    AudioMotionAnalyzerRef.current = module.default;
                    setLibraryLoaded(true);
                }
            } catch (error) {
                console.error('Failed to load AudioMotionAnalyzer library:', error);
            }
        };

        loadLibrary();

        return () => {
            isMounted = false;
        };
    }, []);

    // Check if a gradient name is a custom gradient
    const isCustomGradient = useCallback(
        (gradientName: string | undefined): boolean => {
            if (!gradientName || visualizer.type !== 'audiomotionanalyzer') {
                return false;
            }

            const customGradients = visualizer.audiomotionanalyzer.customGradients || [];
            return customGradients.some((gradient) => gradient.name === gradientName);
        },
        [visualizer],
    );

    const [gradientsRegistered, setGradientsRegistered] = useState(false);
    const currentSong = usePlayerSong();
    const coverImagePrimaryUrl = useItemImageUrl({
        id: currentSong?.imageId || undefined,
        imageUrl: currentSong?.imageId ? undefined : currentSong?.imageUrl || undefined,
        itemType: LibraryItem.SONG,
        serverId: currentSong?._serverId,
        type: 'fullScreenPlayer',
    });
    const coverImageFallbackUrl = useItemImageUrl({
        id: currentSong?.imageId || undefined,
        itemType: LibraryItem.SONG,
        serverId: currentSong?._serverId,
        type: 'table',
    });
    const coverImageUrl = coverImagePrimaryUrl || coverImageFallbackUrl;
    const { background: coverAverageColor } = useFastAverageColor({
        algorithm: 'dominant',
        src: spectrumCoverColor ? coverImageUrl : undefined,
        srcLoaded: spectrumCoverColor && Boolean(coverImageUrl),
    });
    const coverSpectrumGradient = useMemo(() => {
        const channels = coverAverageColor?.match(/[0-9]+(?:\.[0-9]+)?/g)?.slice(0, 3).map(Number);
        if (!channels || channels.length !== 3 || channels.some((channel) => !Number.isFinite(channel))) {
            return undefined;
        }
        const toRgb = (mixWithWhite: number, darken: number) => {
            const color = channels.map((channel) => {
                const base = channel * darken;
                return Math.round(base + (255 - base) * mixWithWhite);
            });
            return `rgb(${color[0]}, ${color[1]}, ${color[2]})`;
        };
        const dark = `rgb(${channels.map((channel) => Math.round(channel * 0.22)).join(', ')})`;
        return {
            colorStops: [
                { color: dark, level: 0.28 },
                { color: toRgb(0.18, 0.72), level: 0.46 },
                { color: toRgb(0.38, 0.88), level: 0.64 },
                { color: toRgb(0.62, 1), level: 0.82 },
                { color: toRgb(0.82, 1), level: 1 },
            ],
        };
    }, [coverAverageColor]);

    const options = useMemo(() => {
        if (visualizer.type !== 'audiomotionanalyzer') {
            return {};
        }

        const ama = visualizer.audiomotionanalyzer;

        const defaults = {
            bgAlpha: 0,
            showBgColor: false,
        };

        const gradients: { gradient?: string; gradientLeft?: string; gradientRight?: string } = {};

        // Use default gradient if custom gradient is selected but not yet registered
        const getSafeGradient = (gradientName: string | undefined): string => {
            if (!gradientName) return 'classic';
            if (isCustomGradient(gradientName)) {
                // Use default until custom gradients are registered
                return gradientsRegistered ? gradientName : 'classic';
            }
            return gradientName;
        };

        if (ama.channelLayout === 'single') {
            gradients.gradient = getSafeGradient(ama.gradient);
        } else {
            gradients.gradientLeft = getSafeGradient(ama.gradientLeft);
            gradients.gradientRight = getSafeGradient(ama.gradientRight);
        }

        const useCoverGradient = spectrumCoverColor && Boolean(coverSpectrumGradient);
        if (useCoverGradient) {
            if (ama.channelLayout === 'single') {
                gradients.gradient = 'feishin-cover-derived-spectrum';
            } else {
                gradients.gradientLeft = 'feishin-cover-derived-spectrum';
                gradients.gradientRight = 'feishin-cover-derived-spectrum';
            }
        }

        return {
            ...defaults,
            ...gradients,
            alphaBars: ama.alphaBars,
            ansiBands: ama.ansiBands,
            barSpace: ama.barSpace,
            channelLayout: ama.channelLayout,
            colorMode: useCoverGradient ? 'bar-level' : ama.colorMode,
            connectSpeakers: false,
            fadePeaks: ama.showPeaks ? true : ama.fadePeaks,
            fftSize: ama.fftSize,
            fillAlpha: ama.fillAlpha,
            frequencyScale: ama.frequencyScale,
            gravity: ama.gravity,
            ledBars: ama.ledBars,
            linearAmplitude: ama.linearAmplitude,
            linearBoost: ama.linearBoost,
            lineWidth: ama.lineWidth,
            loRes: ama.loRes,
            lumiBars: ama.lumiBars,
            maxDecibels: ama.maxDecibels,
            maxFPS: ama.maxFPS,
            maxFreq: ama.maxFreq,
            minDecibels: ama.minDecibels,
            minFreq: ama.minFreq,
            mirror: ama.mirror,
            mode: ama.mode,
            noteLabels: ama.noteLabels,
            outlineBars: ama.outlineBars,
            overlay: true,
            peakFadeTime: ama.showPeaks ? Math.min(ama.peakFadeTime ?? 120, 120) : ama.peakFadeTime,
            peakHoldTime: ama.showPeaks ? Math.min(ama.peakHoldTime ?? 60, 60) : ama.peakHoldTime,
            // Peak-line mode bypasses fadePeaks in AudioMotion; use fading peak markers instead.
            peakLine: ama.showPeaks ? false : ama.peakLine,
            radial: spectrumRadial !== undefined ? spectrumRadial : ama.radial,
            radialInvert: ama.radialInvert,
            radius: ama.radius,
            reflexAlpha: ama.reflexAlpha,
            reflexBright: ama.reflexBright,
            reflexFit: ama.reflexFit,
            reflexRatio: ama.reflexRatio,
            roundBars: ama.roundBars,
            // FPS отображается отдельным DOM-элементом и не попадает в маску свечения.
            showFPS: false,
            showPeaks: ama.showPeaks,
            showScaleX: ama.showScaleX,
            showScaleY: ama.showScaleY,
            smoothing: ama.smoothing,
            spinSpeed: ama.spinSpeed,
            splitGradient: ama.splitGradient,
            trueLeds: ama.trueLeds,
            volume: ama.volume,
            weightingFilter: (ama.weightingFilter || '') as any,
        };
    }, [visualizer, gradientsRegistered, isCustomGradient, spectrumRadial, spectrumCoverColor, coverSpectrumGradient]);

    const transformGradientForVisualizer = useCallback(
        (gradient: {
            colorStops: Array<{
                color: string;
                level?: number;
                levelEnabled?: boolean;
                pos?: number;
                positionEnabled?: boolean;
            }>;
            dir?: string;
        }): {
            colorStops: (string | { color: string; level?: number; pos?: number })[];
            dir?: string;
        } => {
            const transformedColorStops = gradient.colorStops.map((stop) => {
                // If neither position nor level is enabled, return just the color string
                if (!stop.positionEnabled && !stop.levelEnabled) {
                    return stop.color;
                }

                // Otherwise, return an object with only enabled properties
                const transformedStop: { color: string; level?: number; pos?: number } = {
                    color: stop.color,
                };

                if (stop.positionEnabled && stop.pos !== undefined) {
                    transformedStop.pos = stop.pos;
                }

                if (stop.levelEnabled && stop.level !== undefined) {
                    transformedStop.level = stop.level;
                }

                return transformedStop;
            });

            return {
                colorStops: transformedColorStops,
                ...(gradient.dir ? { dir: gradient.dir } : {}),
            };
        },
        [],
    );

    const registerCustomGradients = useCallback(
        (audioMotionInstance: any) => {
            if (visualizer.type !== 'audiomotionanalyzer') {
                return;
            }

            const customGradients = visualizer.audiomotionanalyzer.customGradients || [];

            customGradients.forEach((gradient) => {
                try {
                    const gradientConfig = transformGradientForVisualizer(gradient);

                    audioMotionInstance.registerGradient(gradient.name, gradientConfig as any);
                } catch (error) {
                    console.error(`Failed to register gradient "${gradient.name}":`, error);
                }
            });

            // Mark gradients as registered
            setGradientsRegistered(true);
        },
        [visualizer, transformGradientForVisualizer],
    );

    useEffect(() => {
        const { context } = webAudio || {};
        const inputNodes = getVisualizerAudioNodes(webAudio, playbackType);
        const shouldRunForWebPlayback = playbackType === PlayerType.WEB && isPlaying;
        const shouldRunForMpvLoopback =
            playbackType === PlayerType.LOCAL && isPlaying && inputNodes.length > 0;

        let audioMotion: any | undefined;
        if (
            inputNodes.length > 0 &&
            context &&
            canvasRef.current &&
            !motion &&
            libraryLoaded &&
            (shouldRunForWebPlayback || shouldRunForMpvLoopback)
        ) {
            const AudioMotionAnalyzer = AudioMotionAnalyzerRef.current;
            if (!AudioMotionAnalyzer) return;

            const audioPipeline = createVisualizerAudioPipeline(context, inputNodes, {
                normalizationEnabled,
                sensitivity: normalizationSensitivity,
            });
            audioPipelineRef.current?.destroy();
            audioPipelineRef.current = audioPipeline;

            // Reset gradients registered flag on new instance
            setGradientsRegistered(false);

            // Create options without custom gradients on first init
            const initOptions: any = { ...options };

            // Replace custom gradients with default 'classic' for initial setup
            if (visualizer.type === 'audiomotionanalyzer') {
                const ama = visualizer.audiomotionanalyzer;
                if (isCustomGradient(ama.gradient)) {
                    initOptions.gradient = 'classic';
                }
                if (isCustomGradient(ama.gradientLeft)) {
                    initOptions.gradientLeft = 'classic';
                }
                if (isCustomGradient(ama.gradientRight)) {
                    initOptions.gradientRight = 'classic';
                }
            }

            try {
                audioMotion = new AudioMotionAnalyzer(canvasRef.current, {
                    ...initOptions,
                    audioCtx: context,
                });

                // Register custom gradients (this will set gradientsRegistered to true).
                registerCustomGradients(audioMotion);

                for (const node of audioPipeline.inputs) audioMotion.connectInput(node);
                setMotion(audioMotion);
            } catch (error) {
                console.error('Failed to create AudioMotion Analyzer visualizer:', error);
                try {
                    audioMotion?.destroy();
                } catch {
                    // Ignore partially initialized instances.
                }
                audioPipeline.destroy();
                if (audioPipelineRef.current === audioPipeline) {
                    audioPipelineRef.current = undefined;
                }
            }
        }

        return () => {
            if (motion) {
                try {
                    motion.destroy();
                } catch {
                    // ignore (e.g. already destroyed by idle timer)
                }
                if (audioPipelineRef.current) {
                    audioPipelineRef.current.destroy();
                    audioPipelineRef.current = undefined;
                }
                setMotion(undefined);
            }
        };
        // Setting changes are applied by motion.setOptions() below; they should not
        // destroy and recreate the analyzer or its audio pipeline.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [playbackType, webAudio, motion, libraryLoaded, isPlaying]);

    // Kill visualizer after 5 seconds of pause
    useEffect(() => {
        if (isPlaying) {
            if (pauseTimerRef.current) {
                clearTimeout(pauseTimerRef.current);
                pauseTimerRef.current = undefined;
            }
            return;
        }

        if (!motion) return;

        pauseTimerRef.current = setTimeout(() => {
            setMotion((current) => {
                if (current) {
                    try {
                        current.destroy();
                    } catch {
                        // ignore
                    }
                }
                return undefined;
            });
            pauseTimerRef.current = undefined;
        }, 5000);

        return () => {
            if (pauseTimerRef.current) {
                clearTimeout(pauseTimerRef.current);
                pauseTimerRef.current = undefined;
            }
        };
    }, [isPlaying, motion]);

    // Re-register custom gradients when they change
    useEffect(() => {
        if (motion && visualizer.type === 'audiomotionanalyzer') {
            setGradientsRegistered(false);
            registerCustomGradients(motion);
        }
    }, [
        motion,
        registerCustomGradients,
        visualizer.audiomotionanalyzer.customGradients,
        visualizer.type,
    ]);

    // Register the cover-derived gradient before selecting it in AudioMotion.
    useEffect(() => {
        if (!motion) return;

        if (spectrumCoverColor && coverSpectrumGradient) {
            try {
                motion.registerGradient('feishin-cover-derived-spectrum', coverSpectrumGradient);
            } catch (error) {
                console.error('Failed to register cover-derived spectrum gradient:', error);
            }
        }

        motion.setOptions(options);
    }, [motion, options, spectrumCoverColor, coverSpectrumGradient]);

    // Keep normalization and sensitivity live without changing the source playback graph.
    useEffect(() => {
        audioPipelineRef.current?.setOptions({
            normalizationEnabled,
            sensitivity: normalizationSensitivity,
        });
    }, [normalizationEnabled, normalizationSensitivity]);

    // FPS вынесен из canvas AudioMotion: иначе его текст также размывается эффектом свечения.
    useEffect(() => {
        if (!motion || !amaSettings?.showFPS) {
            setDisplayFps(0);
            return;
        }

        const updateFps = () => setDisplayFps(Math.round(Number(motion.fps) || 0));
        updateFps();
        const timer = window.setInterval(updateFps, 500);
        return () => window.clearInterval(timer);
    }, [motion, amaSettings?.showFPS]);

    // Draw the waveform and particles on separate canvases so particles can sit
    // either behind or in front of the AudioMotion spectrum independently.
    useEffect(() => {
        const effectsCanvas = effectsCanvasRef.current;
        const spectrumGlowCanvas = spectrumGlowCanvasRef.current;
        const particlesCanvas = particlesCanvasRef.current;
        const spectrumRoot = visualizerRootRef.current;
        const shouldRenderMergedEffects = mergeFullscreen && isPersistentMergedLayer;
        const effectsRoot = shouldRenderMergedEffects && mergedEffectsRoot ? mergedEffectsRoot : spectrumRoot;
        const analyzer = audioPipelineRef.current?.analyzer;
        if (!effectsCanvas || !spectrumGlowCanvas || !particlesCanvas || !effectsRoot || !spectrumRoot || !analyzer) return;

        const effectsContext = effectsCanvas.getContext('2d');
        const spectrumGlowContext = spectrumGlowCanvas.getContext('2d');
        const particlesContext = particlesCanvas.getContext('2d');
        const spectrumMaskCanvas = document.createElement('canvas');
        const spectrumMaskContext = spectrumMaskCanvas.getContext('2d', { willReadFrequently: true });
        if (!effectsContext || !spectrumGlowContext || !particlesContext) return;

        const initialSettings = amaSettingsRef.current;
        if (!initialSettings) return;

        type Particle = {
            x: number;
            y: number;
            vx: number;
            vy: number;
            size: number;
            alpha: number;
            pulsePhase: number;
            fadePhase: number;
            pulseRate: number;
            fadeRate: number;
        };
        const particles: Particle[] = [];
        const particleGlowSprite = document.createElement('canvas');
        particleGlowSprite.width = 128;
        particleGlowSprite.height = 128;
        const particleGlowSpriteContext = particleGlowSprite.getContext('2d');
        let particleGlowSpriteKey = '';

        const updateParticleGlowSprite = (color: string) => {
            const key = color;
            if (!particleGlowSpriteContext || particleGlowSpriteKey === key) return;
            particleGlowSpriteKey = key;
            particleGlowSpriteContext.clearRect(0, 0, 128, 128);
            const normalized = color.startsWith('#') ? color.slice(1) : color;
            const hex = normalized.length === 3 ? normalized.split('').map((part) => part + part).join('') : normalized;
            const match = /^[0-9a-f]{6}$/i.test(hex) ? hex : 'ffffff';
            const red = Number.parseInt(match.slice(0, 2), 16);
            const green = Number.parseInt(match.slice(2, 4), 16);
            const blue = Number.parseInt(match.slice(4, 6), 16);
            const rgba = (alpha: number) => `rgba(${red}, ${green}, ${blue}, ${alpha})`;
            const gradient = particleGlowSpriteContext.createRadialGradient(64, 64, 2, 64, 64, 64);
            gradient.addColorStop(0, rgba(0.75));
            gradient.addColorStop(0.18, rgba(0.55));
            gradient.addColorStop(0.42, rgba(0.25));
            gradient.addColorStop(0.7, rgba(0.07));
            gradient.addColorStop(1, 'transparent');
            particleGlowSpriteContext.fillStyle = gradient;
            particleGlowSpriteContext.fillRect(0, 0, 128, 128);
        };
        const ensureParticleCount = (count: number) => {
            while (particles.length < count) {
                const angle = Math.random() * Math.PI * 2;
                particles.push({
                    x: Math.random(),
                    y: Math.random(),
                    vx: Math.cos(angle),
                    vy: Math.sin(angle),
                    size: 0.8 + Math.random() * 1.4,
                    alpha: 1,
                    pulsePhase: Math.random() * Math.PI * 2,
                    fadePhase: Math.random() * Math.PI * 2,
                    pulseRate: 0.0007 + Math.random() * 0.0012,
                    fadeRate: 0.0005 + Math.random() * 0.001,
                });
            }
            if (particles.length > count) particles.length = count;
        };
        ensureParticleCount(initialSettings.particlesEnabled ? Math.round(initialSettings.particleCount) : 0);

        const frequencyData = new Float32Array(analyzer.frequencyBinCount);
        const frequencyByteData = new Uint8Array(analyzer.frequencyBinCount);
        const waveformData = new Uint8Array(analyzer.fftSize);
        let frame = 0;
        let lastTimestamp = 0;
        let lastRenderedTimestamp = 0;
        let width = 0;
        let height = 0;
        let spectrumWidth = 0;
        let spectrumHeight = 0;
        let lastGlowMaskTimestamp = 0;

        const resize = () => {
            const effectsBounds = effectsRoot.getBoundingClientRect();
            const spectrumBounds = spectrumRoot.getBoundingClientRect();
            const dpr = Math.max(1, window.devicePixelRatio || 1);
            width = effectsBounds.width;
            height = effectsBounds.height;
            spectrumWidth = spectrumBounds.width;
            spectrumHeight = spectrumBounds.height;

            for (const canvas of [effectsCanvas, particlesCanvas]) {
                canvas.width = Math.max(1, Math.round(width * dpr));
                canvas.height = Math.max(1, Math.round(height * dpr));
                canvas.style.width = '100%';
                canvas.style.height = '100%';
            }
            spectrumGlowCanvas.width = Math.max(1, Math.round(spectrumWidth * dpr));
            spectrumGlowCanvas.height = Math.max(1, Math.round(spectrumHeight * dpr));
            spectrumMaskCanvas.width = spectrumGlowCanvas.width;
            spectrumMaskCanvas.height = spectrumGlowCanvas.height;
            lastGlowMaskTimestamp = 0;
            spectrumGlowCanvas.style.width = '100%';
            spectrumGlowCanvas.style.height = '100%';

            effectsContext.setTransform(dpr, 0, 0, dpr, 0, 0);
            spectrumGlowContext.setTransform(dpr, 0, 0, dpr, 0, 0);
            particlesContext.setTransform(dpr, 0, 0, dpr, 0, 0);
        };
        resize();
        const observer = new ResizeObserver(resize);
        observer.observe(effectsRoot);
        if (spectrumRoot !== effectsRoot) observer.observe(spectrumRoot);

        // Берём только canvas AudioMotion из его контейнера, не перебирая наши слои.
        const mainCanvas = () => canvasRef.current?.querySelector('canvas') ?? undefined;

        // Фильтруем Y-шкалу до размытия: горизонтальные штрихи сетки слишком короткие
        // по вертикали и удаляются, а непрерывные вертикальные участки столбцов сохраняются.
        // В радиальном режиме оставляем исходный canvas без фильтрации.
        const getSpectrumGlowSource = (
            targetCanvas: HTMLCanvasElement,
            settings: NonNullable<typeof amaSettingsRef.current>,
            timestamp: number,
        ): HTMLCanvasElement => {
            if (!spectrumMaskContext || (spectrumRadial ?? settings.radial)) return targetCanvas;

            const sourceWidth = targetCanvas.width;
            const sourceHeight = targetCanvas.height;
            if (spectrumMaskCanvas.width !== sourceWidth || spectrumMaskCanvas.height !== sourceHeight) {
                spectrumMaskCanvas.width = sourceWidth;
                spectrumMaskCanvas.height = sourceHeight;
                lastGlowMaskTimestamp = 0;
            }

            // Ограничиваем обработку маски примерно 20 раз в секунду.
            if (lastGlowMaskTimestamp > 0 && timestamp - lastGlowMaskTimestamp < 50) {
                return spectrumMaskCanvas;
            }

            try {
                spectrumMaskContext.clearRect(0, 0, sourceWidth, sourceHeight);
                spectrumMaskContext.drawImage(targetCanvas, 0, 0);
                const image = spectrumMaskContext.getImageData(0, 0, sourceWidth, sourceHeight);
                const pixels = image.data;
                const pixelRatio = sourceWidth / Math.max(1, spectrumWidth);
                const yScaleMargin = settings.showScaleY
                    ? Math.min(Math.round(54 * pixelRatio), Math.floor(sourceWidth * 0.16))
                    : 0;
                const xScaleMargin = settings.showScaleX
                    ? Math.min(Math.round(22 * pixelRatio), Math.floor(sourceHeight * 0.08))
                    : 0;
                const startX = yScaleMargin;
                const endX = sourceWidth;
                const endY = Math.max(0, sourceHeight - xScaleMargin);
                const minVerticalRun = Math.max(4, Math.round(3 * pixelRatio));
                const alphaThreshold = 10;

                for (let x = 0; x < sourceWidth; x++) {
                    if (x < startX || x >= endX) {
                        for (let y = 0; y < sourceHeight; y++) {
                            pixels[(y * sourceWidth + x) * 4 + 3] = 0;
                        }
                        continue;
                    }

                    let runStart = -1;
                    for (let y = 0; y <= endY; y++) {
                        const alpha = y < endY ? pixels[(y * sourceWidth + x) * 4 + 3] : 0;
                        if (alpha > alphaThreshold) {
                            if (runStart < 0) runStart = y;
                        } else if (runStart >= 0) {
                            if (y - runStart < minVerticalRun) {
                                for (let clearY = runStart; clearY < y; clearY++) {
                                    pixels[(clearY * sourceWidth + x) * 4 + 3] = 0;
                                }
                            }
                            runStart = -1;
                        }
                    }
                    for (let y = endY; y < sourceHeight; y++) {
                        pixels[(y * sourceWidth + x) * 4 + 3] = 0;
                    }
                }

                spectrumMaskContext.putImageData(image, 0, 0);
                lastGlowMaskTimestamp = timestamp;
            } catch (error) {
                // Если canvas недоступен для чтения, не отключаем свечение полностью.
                console.warn('Could not build spectrum glow mask; using original AudioMotion canvas.', error);
                return targetCanvas;
            }

            return spectrumMaskCanvas;
        };

        const draw = (timestamp: number) => {
            const settings = amaSettingsRef.current;
            if (!settings) return;

            // Use the same FPS cap as AudioMotion for every custom Canvas effect.
            const frameInterval = settings.maxFPS > 0 ? 1000 / settings.maxFPS : 0;
            if (frameInterval > 0 && lastRenderedTimestamp > 0 && timestamp - lastRenderedTimestamp < frameInterval) {
                frame = requestAnimationFrame(draw);
                return;
            }

            if (width <= 0 || height <= 0 || spectrumWidth <= 0 || spectrumHeight <= 0) {
                frame = requestAnimationFrame(draw);
                return;
            }

            const deltaMs = Math.max(0, Math.min(lastTimestamp ? timestamp - lastTimestamp : 16.67, 100));
            const delta = deltaMs / 16.67;
            lastTimestamp = timestamp;
            lastRenderedTimestamp = timestamp;
            analyzer.getFloatFrequencyData(frequencyData);
            analyzer.getByteFrequencyData(frequencyByteData);
            analyzer.getByteTimeDomainData(waveformData);

            let total = 0;
            for (let i = 0; i < frequencyByteData.length; i++) total += frequencyByteData[i];
            const overall = frequencyByteData.length ? total / frequencyByteData.length / 255 : 0;
            const getFrequencyEnergy = (prefix: 'spectrumGlow' | 'waveGlow' | 'particleGlow') => {
                const mode = (settings as any)[`${prefix}Frequency`] as string;
                const ranges: Record<string, [number, number]> = {
                    bass: [20, 250], 'lower-mid': [250, 500], mid: [500, 2000],
                    'upper-mid': [2000, 6000], treble: [6000, 20000],
                };
                const [minHz, maxHz] = mode === 'custom'
                    ? [(settings as any)[`${prefix}MinFreq`], (settings as any)[`${prefix}MaxFreq`]]
                    : ranges[mode] || ranges.bass;
                const rawLevel = getFrequencyBandRms(frequencyData, analyzer, minHz, maxHz);
                const state = reactionStatesRef.current[prefix] ??= createAdaptiveReactionState();
                const react = Boolean((settings as any)[`${prefix}React`]);
                const level = updateAudioReaction(
                    state,
                    rawLevel,
                    deltaMs,
                    (settings as any)[`${prefix}Threshold`],
                    (settings as any)[`${prefix}Sensitivity`],
                    (settings as any)[`${prefix}Speed`],
                    reactionModeRef.current,
                );
                return react ? level : 1;
            };
            const energy = overall;
            const waveGlowEnergy = getFrequencyEnergy('waveGlow');
            const particleGlowEnergy = getFrequencyEnergy('particleGlow');
            const spectrumGlowEnergy = getFrequencyEnergy('spectrumGlow');
            let particleMotionEnergy = 1;
            if (settings.particleMotionReact) {
                const mode = settings.particleMotionFrequency;
                const ranges: Record<string, [number, number]> = { bass: [20, 250], 'lower-mid': [250, 500], mid: [500, 2000], 'upper-mid': [2000, 6000], treble: [6000, 20000] };
                const [minHz, maxHz] = mode === 'custom'
                    ? [settings.particleMotionMinFreq, settings.particleMotionMaxFreq]
                    : (ranges[mode] || ranges.bass);
                const rawLevel = getFrequencyBandRms(frequencyData, analyzer, minHz, maxHz);
                const state = reactionStatesRef.current.particleMotion ??= createAdaptiveReactionState();
                particleMotionEnergy = updateAudioReaction(
                    state,
                    rawLevel,
                    deltaMs,
                    settings.particleMotionThreshold,
                    settings.particleMotionSensitivity,
                    settings.particleMotionSpeed,
                    reactionModeRef.current,
                );
            }

            effectsContext.clearRect(0, 0, width, height);
            particlesContext.clearRect(0, 0, width, height);
            particlesCanvas.style.zIndex = settings.particleLayer === 'behind' ? '0' : '2';

            if (settings.particlesEnabled) {
                ensureParticleCount(Math.round(settings.particleCount));
                particlesContext.fillStyle = settings.particleColor;
                particlesContext.shadowColor = 'transparent';
                particlesContext.shadowBlur = 0;
                particlesContext.globalAlpha = 1;
                const speed = 0.0015 * (settings.particleSpeed / 100);

                for (const particle of particles) {
                    const mode = settings.particleMovement;
                    if (speed > 0) {
                        if (mode === 'rise' || mode === 'fall') {
                            particle.x += particle.vx * speed * delta * 0.45;
                            particle.y += (mode === 'rise' ? -1 : 1) * (0.65 + Math.abs(particle.vy) * 0.35) * speed * delta;
                            if (particle.y < 0) { particle.y = 1; particle.x = Math.random(); }
                            if (particle.y > 1) { particle.y = 0; particle.x = Math.random(); }
                            if (particle.x < 0) particle.x = 1;
                            if (particle.x > 1) particle.x = 0;
                        } else if (mode === 'center-out') {
                            const dx = particle.x - 0.5;
                            const dy = particle.y - 0.5;
                            const distance = Math.hypot(dx, dy);
                            particle.x += (distance < 0.01 ? particle.vx : dx / distance) * speed * delta;
                            particle.y += (distance < 0.01 ? particle.vy : dy / distance) * speed * delta;
                            const edgeDistance = Math.min(particle.x, particle.y, 1 - particle.x, 1 - particle.y);
                            particle.alpha = Math.max(0, Math.min(1, edgeDistance * 8));
                            if (particle.x < 0 || particle.x > 1 || particle.y < 0 || particle.y > 1) {
                                particle.x = 0.5;
                                particle.y = 0.5;
                                particle.alpha = 0;
                                const angle = Math.random() * Math.PI * 2;
                                particle.vx = Math.cos(angle);
                                particle.vy = Math.sin(angle);
                            }
                        } else if (mode === 'center-in') {
                            const dx = 0.5 - particle.x;
                            const dy = 0.5 - particle.y;
                            const distance = Math.hypot(dx, dy);
                            particle.alpha = Math.max(0, Math.min(1, distance * 10));
                            if (distance < 0.025) {
                                const edge = Math.floor(Math.random() * 4);
                                particle.alpha = 0;
                                if (edge === 0) { particle.x = Math.random(); particle.y = 0; }
                                else if (edge === 1) { particle.x = 1; particle.y = Math.random(); }
                                else if (edge === 2) { particle.x = Math.random(); particle.y = 1; }
                                else { particle.x = 0; particle.y = Math.random(); }
                            } else {
                                particle.x += (dx / distance) * speed * delta;
                                particle.y += (dy / distance) * speed * delta;
                            }
                        } else {
                            particle.x += particle.vx * speed * delta;
                            particle.y += particle.vy * speed * delta;
                            if (mode === 'bounce') {
                                if (particle.x < 0 || particle.x > 1) particle.vx *= -1;
                                if (particle.y < 0 || particle.y > 1) particle.vy *= -1;
                                particle.x = Math.max(0, Math.min(1, particle.x));
                                particle.y = Math.max(0, Math.min(1, particle.y));
                            } else {
                                if (particle.x < 0) particle.x = 1;
                                if (particle.x > 1) particle.x = 0;
                                if (particle.y < 0) particle.y = 1;
                                if (particle.y > 1) particle.y = 0;
                            }
                        }
                    }

                    if (mode === 'center-out' || mode === 'center-in') {
                        particle.alpha = Math.min(1, particle.alpha + delta * 0.035);
                    } else {
                        particle.alpha = 1;
                    }
                    const px = particle.x * width;
                    const py = particle.y * height;
                    // Без звуковой реакции каждая частица использует собственные фазу и период.
                    const pulseWave = 0.5 + 0.5 * Math.sin(timestamp * particle.pulseRate + particle.pulsePhase);
                    const fadeWave = 0.5 + 0.5 * Math.sin(timestamp * particle.fadeRate + particle.fadePhase);
                    // Энергия реакции уже масштабирована чувствительностью: 100% — полный диапазон,
                    // значения выше 100% быстрее усиливают реакцию, но не выходят за пределы.
                    const reactionAmount = Math.min(1, Math.max(0, particleMotionEnergy));
                    const pulse = settings.particlePulseEnabled
                        ? settings.particleMotionReact
                            ? 1 + reactionAmount * (settings.particlePulseMultiplier - 1)
                            : 1 + pulseWave * (settings.particlePulseMultiplier - 1)
                        : 1;
                    const primaryOpacity = Math.min(1, Math.max(0, settings.particleOpacity / 100));
                    const secondaryOpacity = Math.min(1, Math.max(0, settings.particleFadeStrength / 100));
                    const particleOpacity = settings.particleFadeEnabled
                        ? settings.particleMotionReact
                            ? secondaryOpacity + (primaryOpacity - secondaryOpacity) * reactionAmount
                            : secondaryOpacity + (primaryOpacity - secondaryOpacity) * fadeWave
                        : primaryOpacity;
                    const particleRadius = particle.size * settings.particleSize * pulse;
                    if (settings.particleGlowEnabled && settings.particleGlowRadius > 0 && particleGlowSpriteContext) {
                        // Glow остаётся отдельным нижним слоем и масштабируется вместе с частицей.
                        updateParticleGlowSprite(settings.particleGlowColor);
                        particlesContext.globalAlpha = particle.alpha * particleOpacity * Math.min(1, settings.particleGlowIntensity * particleGlowEnergy);
                        const glowSize = Math.max(8, settings.particleGlowRadius * 5 + particleRadius * 3);
                        particlesContext.drawImage(particleGlowSprite, px - glowSize / 2, py - glowSize / 2, glowSize, glowSize);
                    }
                    particlesContext.globalAlpha = particle.alpha * particleOpacity;
                    particlesContext.fillStyle = settings.particleColor;
                    particlesContext.beginPath();
                    particlesContext.arc(px, py, particleRadius, 0, Math.PI * 2);
                    particlesContext.fill();
                }
                particlesContext.globalAlpha = 1;
                particlesContext.shadowBlur = 0;
                particlesContext.shadowColor = 'transparent';
            }

            if (settings.wavesEnabled) {
                const centerY = height * 0.5;
                const sensitivity = settings.waveSensitivity / 100;
                const amplitude = height * 0.12 * settings.waveIntensity * sensitivity * (0.25 + energy * 1.75);
                effectsContext.strokeStyle = settings.waveColor;
                effectsContext.lineWidth = 1.5;
                effectsContext.shadowColor = settings.waveGlowEnabled ? settings.waveGlowColor : 'transparent';
                effectsContext.shadowBlur = settings.waveGlowEnabled ? settings.waveGlowRadius * settings.waveGlowIntensity * waveGlowEnergy : 0;
                effectsContext.globalAlpha = 0.8;
                effectsContext.beginPath();
                for (let i = 0; i < waveformData.length; i++) {
                    const x = (i / (waveformData.length - 1)) * width;
                    const y = centerY + ((waveformData[i] - 128) / 128) * amplitude;
                    if (i === 0) effectsContext.moveTo(x, y);
                    else effectsContext.lineTo(x, y);
                }
                effectsContext.stroke();
                effectsContext.globalAlpha = 1;
                effectsContext.shadowBlur = 0;
                effectsContext.shadowColor = 'transparent';
            }

            // Свечение использует альфа-маску всего canvas спектра. Не обрезаем
            // фиксированными отступами: у разных режимов и размеров спектр занимает разные области.
            // Основной canvas находится выше этого слоя, поэтому исходный объект не перекрашивается.
            spectrumGlowContext.clearRect(0, 0, spectrumWidth, spectrumHeight);
            const targetCanvas = mainCanvas();
            const glow = settings.spectrumGlowEnabled ? settings.spectrumGlowIntensity * spectrumGlowEnergy : 0;
            if (targetCanvas && glow > 0 && settings.spectrumGlowRadius > 0) {
                spectrumGlowContext.save();
                spectrumGlowContext.globalAlpha = Math.min(1, glow * 0.55);
                spectrumGlowContext.filter = `blur(${Math.max(1, settings.spectrumGlowRadius)}px)`;
                const glowSource = getSpectrumGlowSource(targetCanvas, settings, timestamp);
                spectrumGlowContext.drawImage(glowSource, 0, 0, spectrumWidth, spectrumHeight);
                spectrumGlowContext.filter = 'none';
                spectrumGlowContext.globalAlpha = 1;
                // source-atop окрашивает только непрозрачную размытую область.
                spectrumGlowContext.globalCompositeOperation = 'source-atop';
                spectrumGlowContext.fillStyle = settings.spectrumGlowColor;
                spectrumGlowContext.fillRect(0, 0, spectrumWidth, spectrumHeight);
                spectrumGlowContext.globalCompositeOperation = 'source-over';
                spectrumGlowContext.restore();
            }

            if (settings.particlesEnabled || settings.wavesEnabled || settings.spectrumGlowEnabled || settings.waveGlowEnabled || settings.particleGlowEnabled) {
                frame = requestAnimationFrame(draw);
            }
        };

        particlesCanvas.style.zIndex = initialSettings.particleLayer === 'behind' ? '0' : '2';
        if (initialSettings.particlesEnabled || initialSettings.wavesEnabled || initialSettings.spectrumGlowEnabled || initialSettings.waveGlowEnabled || initialSettings.particleGlowEnabled) {
            frame = requestAnimationFrame(draw);
        }

        return () => {
            cancelAnimationFrame(frame);
            observer.disconnect();
            spectrumGlowContext.clearRect(0, 0, spectrumWidth, spectrumHeight);
            effectsContext.clearRect(0, 0, width, height);
            particlesContext.clearRect(0, 0, width, height);
        };
    }, [motion, mergeFullscreen, isPersistentMergedLayer, mergedEffectsRoot, amaSettings?.particlesEnabled, amaSettings?.wavesEnabled, amaSettings?.spectrumGlowEnabled, amaSettings?.waveGlowEnabled, amaSettings?.particleGlowEnabled]);

    const shouldRenderMergedEffects = mergeFullscreen && isPersistentMergedLayer;
    const backgroundGradient = amaSettings?.customGradients?.find((gradient) => gradient.name === amaSettings.backgroundGradient);
    const builtinGradients: Record<string, string> = {
        classic: 'linear-gradient(180deg, #00ffff, #0000ff, #ff00ff, #ff0000, #ffff00)',
        prism: 'linear-gradient(180deg, #ff0000, #ff8800, #ffff00, #00ff00, #00ffff, #0000ff, #ff00ff)',
        rainbow: 'linear-gradient(180deg, #ff0000, #ff9900, #ffff00, #00cc00, #0099ff, #6600cc)',
        steelblue: 'linear-gradient(180deg, #4682b4, #1d3448, #080b12)',
    };
    const customGradientCss = backgroundGradient
        ? `linear-gradient(180deg, ${backgroundGradient.colorStops.map((stop) => stop.color).join(', ')})`
        : undefined;
    const useTransparentBackground = expanded && !visualizerExpanded;
    const background = useTransparentBackground || amaSettings?.backgroundMode === 'transparent'
        ? 'transparent'
        : amaSettings?.backgroundMode === 'solid'
          ? amaSettings.backgroundColor
          : customGradientCss || builtinGradients[amaSettings?.backgroundGradient || 'classic'] || 'linear-gradient(180deg, #00ffff, #0000ff)';

    return (
        <div className={styles.visualizer} ref={visualizerRootRef} style={{ background, opacity }}>
            <div className={styles.audioMotionHost} ref={canvasRef} />
            <canvas aria-hidden="true" className={styles.spectrumGlowCanvas} ref={spectrumGlowCanvasRef} />
            {mergeFullscreen ? (
                shouldRenderMergedEffects && mergedEffectsRoot ? createPortal(
                    <>
                        <canvas aria-hidden="true" className={styles.particlesCanvas} ref={particlesCanvasRef} />
                        <canvas aria-hidden="true" className={styles.effectsCanvas} ref={effectsCanvasRef} />
                    </>,
                    mergedEffectsRoot,
                ) : null
            ) : (
                <>
                    <canvas aria-hidden="true" className={styles.particlesCanvas} ref={particlesCanvasRef} />
                    <canvas aria-hidden="true" className={styles.effectsCanvas} ref={effectsCanvasRef} />
                </>
            )}
            {amaSettings?.showFPS && (
                <div aria-hidden="true" className={styles.fpsCounter}>
                    {displayFps}
                </div>
            )}
        </div>
    );
};

export const Visualizer = ({
    isPersistentMergedLayer = false,
    mergeFullscreen = false,
    spectrumRadial,
    spectrumCoverColor = false,
}: VisualizerProps = {}) => {
    const { expanded, visualizerExpanded, visualizerReturnToPlayer } = useFullScreenPlayerStore();
    const { setStore } = useFullScreenPlayerStoreActions();

    const handleToggleFullscreen = () => {
        if (visualizerExpanded) {
            setStore({
                expanded: visualizerReturnToPlayer,
                visualizerExpanded: false,
                visualizerReturnToPlayer: false,
            });
        } else {
            setStore({
                expanded: false,
                visualizerExpanded: true,
                visualizerReturnToPlayer: expanded,
            });
        }
    };

    return (
        <div className={styles.container}>
            <Group
                className={styles.iconGroup}
                gap="xs"
                pos="absolute"
                right="var(--theme-spacing-sm)"
                top="var(--theme-spacing-sm)"
            >
                <ActionIcon
                    icon={visualizerExpanded ? 'shrink' : 'expand'}
                    iconProps={{ size: 'lg' }}
                    onClick={handleToggleFullscreen}
                    variant="subtle"
                />
                <ActionIcon
                    icon="settings2"
                    iconProps={{ size: 'lg' }}
                    onClick={openVisualizerSettingsModal}
                    variant="subtle"
                />
            </Group>
            <ComponentErrorBoundary>
                <VisualizerInner
                    isPersistentMergedLayer={isPersistentMergedLayer}
                    mergeFullscreen={mergeFullscreen}
                    spectrumRadial={spectrumRadial}
                    spectrumCoverColor={spectrumCoverColor}
                />
            </ComponentErrorBoundary>
        </div>
    );
};
