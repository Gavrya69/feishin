export type VisualizerAudioPipelineOptions = {
    normalizationEnabled: boolean;
    sensitivity: number;
};

export type VisualizerAudioPipeline = {
    inputs: GainNode[];
    analyzer: AnalyserNode;
    setOptions: (options: Partial<VisualizerAudioPipelineOptions>) => void;
    destroy: () => void;
};

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

/**
 * Создаёт отдельную аудиоветку только для визуализатора. Основной звук не меняется.
 * При включённой нормализации плавно компенсирует средний уровень входного сигнала.
 * Чувствительность совместима с глобальной настройкой Feishin: 0–200%, где 0 — bypass.
 */
export function createVisualizerAudioPipeline(
    context: AudioContext,
    sourceNodes: AudioNode[],
    initialOptions: VisualizerAudioPipelineOptions,
): VisualizerAudioPipeline {
    const analyzer = context.createAnalyser();
    analyzer.fftSize = 4096;
    // The adaptive reaction tracker handles its own envelope smoothing; keep FFT input responsive.
    analyzer.smoothingTimeConstant = 0.35;

    const branches = sourceNodes.map((source) => {
        const gain = context.createGain();
        const levelAnalyzer = context.createAnalyser();
        levelAnalyzer.fftSize = 2048;
        levelAnalyzer.smoothingTimeConstant = 0;

        const buffer = new Float32Array(levelAnalyzer.fftSize);
        source.connect(gain);
        source.connect(levelAnalyzer);
        gain.connect(analyzer);

        return { buffer, currentGain: 1, gain, lastAppliedGain: 1, levelAnalyzer, source };
    });

    let options = { ...initialOptions };
    let animationFrame = 0;
    let destroyed = false;

    const update = () => {
        if (destroyed) return;

        branches.forEach((branch) => {
            branch.levelAnalyzer.getFloatTimeDomainData(branch.buffer);

            let squareSum = 0;
            for (let i = 0; i < branch.buffer.length; i++) {
                squareSum += branch.buffer[i] * branch.buffer[i];
            }
            const rms = Math.sqrt(squareSum / branch.buffer.length);

            // Не усиливаем тишину и очень слабый фоновый шум.
            const sensitivity = clamp(options.sensitivity, 0, 200);
            const shouldNormalize = options.normalizationEnabled && sensitivity > 0 && rms >= 0.000001;
            let outputGain = 1;
            if (shouldNormalize) {
                const targetRms = 0.08 * (sensitivity / 100);
                const targetGain = clamp(targetRms / rms, 0.01, 1000);
                const smoothing = targetGain > branch.currentGain ? 0.08 : 0.3;
                branch.currentGain += (targetGain - branch.currentGain) * smoothing;
                outputGain = clamp(branch.currentGain, 0.01, 1000);
            } else {
                // Turning normalization off (or setting 0%) is a true pass-through.
                branch.currentGain = 1;
            }
            if (Math.abs(outputGain - branch.lastAppliedGain) > 0.015) {
                branch.gain.gain.setTargetAtTime(outputGain, context.currentTime, 0.035);
                branch.lastAppliedGain = outputGain;
            }
        });

        animationFrame = requestAnimationFrame(update);
    };

    update();

    return {
        inputs: branches.map((branch) => branch.gain),
        analyzer,
        setOptions(nextOptions) {
            options = { ...options, ...nextOptions };
        },
        destroy() {
            if (destroyed) return;
            destroyed = true;
            cancelAnimationFrame(animationFrame);

            for (const branch of branches) {
                try {
                    branch.source.disconnect(branch.gain);
                } catch {
                    // Соединение могло быть удалено при перестройке аудиографа.
                }
                try {
                    branch.source.disconnect(branch.levelAnalyzer);
                } catch {
                    // Соединение могло быть удалено при перестройке аудиографа.
                }
                try {
                    branch.gain.disconnect(analyzer);
                    branch.gain.disconnect();
                    branch.levelAnalyzer.disconnect();
                } catch {
                    // Узел уже мог быть уничтожен браузером.
                }
            }

            try {
                analyzer.disconnect();
            } catch {
                // Игнорируем повторное отключение.
            }
        },
    };
}
