export type AudioReactionMode = 'adaptive' | 'flux';

export interface AdaptiveReactionState {
    average: number;
    level: number;
    initialized: boolean;
    previousLevel: number;
    mode: AudioReactionMode;
}

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

export const createAdaptiveReactionState = (): AdaptiveReactionState => ({
    average: 0,
    level: 0,
    initialized: false,
    previousLevel: 0,
    mode: 'adaptive',
});

/**
 * Reads a frequency-band RMS in linear amplitude units from AnalyserNode dB data.
 * Using FloatFrequencyData avoids treating the byte-encoded dB values as linear volume.
 */
export const getFrequencyBandRms = (
    data: Float32Array,
    analyzer: AnalyserNode,
    minHz: number,
    maxHz: number,
): number => {
    const sampleRate = analyzer.context?.sampleRate || 44100;
    const binWidth = sampleRate / analyzer.fftSize;
    const firstBin = Math.max(0, Math.floor(Math.max(0, minHz) / binWidth));
    const lastBin = Math.min(data.length - 1, Math.ceil(Math.max(minHz, maxHz) / binWidth));
    if (firstBin > lastBin || data.length === 0) return 0;

    let squaredSum = 0;
    let count = 0;
    for (let bin = firstBin; bin <= lastBin; bin++) {
        const decibels = data[bin];
        if (!Number.isFinite(decibels) || decibels <= -90) continue;
        const amplitude = 10 ** (decibels / 20);
        squaredSum += amplitude * amplitude;
        count++;
    }

    return count ? Math.sqrt(squaredSum / count) : 0;
};

/**
 * Adaptive band reaction: compares the current band energy with its own recent
 * average, so quiet and loud tracks do not require the same absolute threshold.
 * A response value around 0.6 represents the band's normal local level; peaks
 * above roughly 1.65x that average approach 1.0.
 */
export const updateAdaptiveReaction = (
    state: AdaptiveReactionState,
    rawLevel: number,
    deltaMs: number,
    thresholdPercent: number,
    sensitivityPercent: number,
    responseMs: number,
): number => {
    const dt = clamp(deltaMs, 0, 100);
    const level = Math.max(0, Number.isFinite(rawLevel) ? rawLevel : 0);

    if (!state.initialized) {
        state.average = Math.max(level, 0.00002);
        state.initialized = true;
    }

    // The local reference follows broad volume changes slowly, but the reaction
    // itself can still respond quickly to transients in the selected band.
    const averageAlpha = 1 - Math.exp(-dt / 2200);
    state.average += (level - state.average) * averageAlpha;

    const hasSignal = level > 0.0000316; // approximately -90 dBFS
    const relativeLevel = hasSignal
        ? clamp(level / Math.max(state.average * 1.65, 0.00002), 0, 1)
        : 0;
    const threshold = clamp(thresholdPercent / 100, 0, 0.95);
    const gatedLevel = relativeLevel <= threshold
        ? 0
        : (relativeLevel - threshold) / (1 - threshold);
    const sensitivity = clamp(sensitivityPercent / 100, 0, 5);
    const target = clamp(gatedLevel * sensitivity, 0, 1);

    const responseAlpha = responseMs <= 0
        ? 1
        : 1 - Math.exp(-dt / Math.max(16, responseMs));
    state.level += (target - state.level) * responseAlpha;
    return clamp(state.level, 0, 1);
};

/**
 * Alternative onset-oriented detector. It reacts to positive changes in the selected
 * band's energy rather than its absolute adaptive level. Threshold, sensitivity and
 * response speed retain the same meanings and ranges as the adaptive mode.
 */
export const updateSpectralFluxReaction = (
    state: AdaptiveReactionState,
    rawLevel: number,
    deltaMs: number,
    thresholdPercent: number,
    sensitivityPercent: number,
    responseMs: number,
): number => {
    const dt = clamp(deltaMs, 0, 100);
    const level = Math.max(0, Number.isFinite(rawLevel) ? rawLevel : 0);

    if (!state.initialized) {
        state.average = Math.max(level, 0.00002);
        state.previousLevel = level;
        state.level = 0;
        state.initialized = true;
    }

    const baseline = Math.max(state.average, 0.00002);
    const positiveChange = Math.max(0, level - state.previousLevel);
    state.previousLevel = level;

    // Follow broad track dynamics slowly, but evaluate frame-to-frame rises immediately.
    state.average += (level - state.average) * (1 - Math.exp(-dt / 2200));
    const flux = level > 0.0000316
        ? clamp(positiveChange / Math.max(baseline * 0.15, 0.00002), 0, 1)
        : 0;
    const threshold = clamp(thresholdPercent / 100, 0, 0.95);
    const gated = flux <= threshold ? 0 : (flux - threshold) / (1 - threshold);
    const sensitivity = clamp(sensitivityPercent / 100, 0, 5);
    const target = clamp(gated * sensitivity, 0, 1);
    // Give attacks a faster rise and keep the configured response time for the tail.
    // This lets a short transient remain visible instead of disappearing after one frame.
    const timeConstant = target > state.level
        ? Math.max(12, responseMs * 0.25)
        : Math.max(16, responseMs);
    const responseAlpha = responseMs <= 0
        ? 1
        : 1 - Math.exp(-dt / timeConstant);

    state.level += (target - state.level) * responseAlpha;
    return clamp(state.level, 0, 1);
};

/** Shared entry point for the globally selected audio-reaction model. */
export const updateAudioReaction = (
    state: AdaptiveReactionState,
    rawLevel: number,
    deltaMs: number,
    thresholdPercent: number,
    sensitivityPercent: number,
    responseMs: number,
    mode: AudioReactionMode = 'adaptive',
): number => {
    if (state.mode !== mode) {
        state.average = 0;
        state.level = 0;
        state.initialized = false;
        state.previousLevel = 0;
        state.mode = mode;
    }

    return mode === 'flux'
        ? updateSpectralFluxReaction(
              state,
              rawLevel,
              deltaMs,
              thresholdPercent,
              sensitivityPercent,
              responseMs,
          )
        : updateAdaptiveReaction(
              state,
              rawLevel,
              deltaMs,
              thresholdPercent,
              sensitivityPercent,
              responseMs,
          );
};

