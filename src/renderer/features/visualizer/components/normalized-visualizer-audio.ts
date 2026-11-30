type NormalizedAudioInputs = {
    nodes: AudioNode[];
    destroy: () => void;
};

/**
 * Создаёт отдельную аудиоветку только для визуализатора. Она измеряет уровень
 * сигнала до собственного GainNode и плавно компенсирует изменение громкости
 * плеера, не меняя громкость, слышимую пользователем.
 */
export function createNormalizedVisualizerAudio(
    context: AudioContext,
    inputNodes: AudioNode[],
    enabled: boolean,
    sensitivity: number,
): NormalizedAudioInputs {
    if (!enabled || inputNodes.length === 0) {
        return { nodes: inputNodes, destroy: () => undefined };
    }

    const normalizedSensitivity = Math.max(0, Math.min(200, sensitivity));
    const targetRms = 0.08 * (normalizedSensitivity / 100);
    const entries = inputNodes.map((source) => {
        const analyser = context.createAnalyser();
        analyser.fftSize = 2048;
        analyser.smoothingTimeConstant = 0;
        const samples = new Float32Array(analyser.fftSize);
        const gain = context.createGain();
        gain.gain.value = 1;
        source.connect(analyser);
        source.connect(gain);
        return { analyser, gain, samples, source, currentGain: 1 };
    });

    let frame = 0;
    let lastUpdate = 0;
    const update = (time: number) => {
        if (time - lastUpdate >= 50) {
            lastUpdate = time;
            for (const entry of entries) {
                entry.analyser.getFloatTimeDomainData(entry.samples);
                let sumSquares = 0;
                for (const sample of entry.samples) sumSquares += sample * sample;
                const rms = Math.sqrt(sumSquares / entry.samples.length);

                // На тишине не пытаемся бесконечно усиливать шумовой фон.
                const desiredGain =
                    normalizedSensitivity === 0 || rms < 0.000001
                        ? 1
                        : Math.max(0.01, Math.min(1000, targetRms / rms));
                const timeConstant = desiredGain > entry.currentGain ? 0.08 : 0.3;
                entry.gain.gain.setTargetAtTime(desiredGain, context.currentTime, timeConstant);
                entry.currentGain = desiredGain;
            }
        }
        frame = requestAnimationFrame(update);
    };
    frame = requestAnimationFrame(update);

    return {
        nodes: entries.map(({ gain }) => gain),
        destroy: () => {
            cancelAnimationFrame(frame);
            for (const entry of entries) {
                try {
                    entry.source.disconnect(entry.analyser);
                } catch {
                    // Уже отключено.
                }
                try {
                    entry.source.disconnect(entry.gain);
                } catch {
                    // Уже отключено.
                }
                try {
                    entry.analyser.disconnect();
                } catch {
                    // Уже отключено.
                }
                try {
                    entry.gain.disconnect();
                } catch {
                    // Уже отключено.
                }
            }
        },
    };
}
