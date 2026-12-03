import merge from 'lodash/merge';
import omit from 'lodash/omit';
import { devtools, persist } from 'zustand/middleware';
import { immer } from 'zustand/middleware/immer';
import { shallow } from 'zustand/shallow';
import { createWithEqualityFn } from 'zustand/traditional';

export type FullScreenPlayerItemAlignment = 'center' | 'left' | 'right';

export interface FullScreenPlayerSlice extends FullScreenPlayerState {
    actions: {
        setStore: (data: Partial<FullScreenPlayerSlice>) => void;
    };
}

export type FullScreenPlayerTitleDisplayType = 'multiLine' | 'scroll';

interface FullScreenPlayerState {
    activeTab: 'lyrics' | 'queue' | 'related' | string;
    coverArtSize: number;
    coverGlowEnabled: boolean;
    coverGlowColor: string;
    coverGlowRadius: number;
    coverGlowIntensity: number;
    coverGlowReact: boolean;
    coverGlowSensitivity: number;
    coverGlowThreshold: number;
    coverGlowSpeed: number;
    coverGlowFrequency: 'bass' | 'lower-mid' | 'mid' | 'upper-mid' | 'treble' | 'custom';
    coverGlowMinFreq: number;
    coverGlowMaxFreq: number;
    coverScaleEnabled: boolean;
    coverScaleMultiplier: number;
    coverScaleReact: boolean;
    coverScaleSensitivity: number;
    coverScaleThreshold: number;
    coverScaleSpeed: number;
    coverScaleFrequency: 'bass' | 'lower-mid' | 'mid' | 'upper-mid' | 'treble' | 'custom';
    coverScaleMinFreq: number;
    coverScaleMaxFreq: number;
    mergeVisualizer: boolean;
    mergeVisualizerRadial: boolean;
    mergeVisualizerCoverGradient: boolean;
    dynamicBackground?: boolean;
    dynamicImageBlur: number;
    dynamicIsImage?: boolean;
    expanded: boolean;
    opacity: number;
    playerItemAlignment: FullScreenPlayerItemAlignment;
    titleDisplayType: FullScreenPlayerTitleDisplayType;
    titleLineCount: number;
    useImageAspectRatio: boolean;
    visualizerExpanded: boolean;
    visualizerReturnToPlayer: boolean;
}

export const useFullScreenPlayerStore = createWithEqualityFn<FullScreenPlayerSlice>()(
    persist(
        devtools(
            immer((set, get) => ({
                actions: {
                    setStore: (data) => {
                        set({ ...get(), ...data });
                    },
                },
                activeTab: '',
                coverArtSize: 75,
                coverGlowEnabled: false,
                coverGlowColor: '#66ccff',
                coverGlowRadius: 18,
                coverGlowIntensity: 1.5,
                coverGlowReact: true,
                coverGlowSensitivity: 70,
                coverGlowThreshold: 15,
                coverGlowSpeed: 100,
                coverGlowFrequency: 'bass',
                coverGlowMinFreq: 20,
                coverGlowMaxFreq: 250,
                coverScaleEnabled: false,
                coverScaleMultiplier: 1.035,
                coverScaleReact: true,
                coverScaleSensitivity: 35,
                coverScaleThreshold: 15,
                coverScaleSpeed: 100,
                coverScaleFrequency: 'bass',
                coverScaleMinFreq: 20,
                coverScaleMaxFreq: 250,
                mergeVisualizer: false,
                mergeVisualizerRadial: false,
                mergeVisualizerCoverGradient: false,
                dynamicBackground: true,
                dynamicImageBlur: 6,
                dynamicIsImage: false,
                expanded: false,
                opacity: 25,
                playerItemAlignment: 'center',
                titleDisplayType: 'scroll',
                titleLineCount: 1,
                useImageAspectRatio: false,
                visualizerExpanded: false,
                visualizerReturnToPlayer: false,
            })),
            { name: 'store_full_screen_player' },
        ),
        {
            merge: (persistedState, currentState) => {
                return merge(currentState, persistedState);
            },
            migrate: (persistedState, version) => {
                if (version <= 2) {
                    return {} as FullScreenPlayerState;
                }

                if (version <= 4) {
                    const state = persistedState as { coverArtSize?: number | string };
                    const legacyCoverArtSizeMap: Record<string, number> = {
                        large: 100,
                        medium: 75,
                        small: 50,
                    };

                    if (typeof state.coverArtSize === 'string') {
                        state.coverArtSize = legacyCoverArtSizeMap[state.coverArtSize] ?? 75;
                    }
                }

                if (version < 7) {
                    const state = persistedState as Partial<FullScreenPlayerState>;
                    if (typeof state.coverScaleMultiplier === 'number') {
                        state.coverScaleMultiplier = Math.min(1.12, Math.max(1, state.coverScaleMultiplier));
                    }
                    if (typeof state.coverScaleSensitivity === 'number') {
                        state.coverScaleSensitivity = Math.min(60, state.coverScaleSensitivity);
                    }
                    if (typeof state.coverGlowSensitivity === 'number') {
                        state.coverGlowSensitivity = Math.min(70, state.coverGlowSensitivity);
                    }
                    for (const key of ['coverGlowThreshold', 'coverScaleThreshold'] as const) {
                        if (typeof state[key] === 'number' && state[key]! > 35) state[key] = 15;
                    }
                }

                if (version < 8) {
                    const state = persistedState as Partial<FullScreenPlayerState>;
                    if (typeof state.coverScaleMultiplier === 'number') {
                        state.coverScaleMultiplier = Math.min(1.06, Math.max(1, state.coverScaleMultiplier));
                    }
                    if (typeof state.coverScaleSensitivity === 'number') {
                        state.coverScaleSensitivity = Math.min(35, state.coverScaleSensitivity);
                    }
                }

                if (version < 9) {
                    const state = persistedState as Partial<FullScreenPlayerState>;
                    if (typeof state.coverScaleMultiplier === 'number') {
                        state.coverScaleMultiplier = Math.min(1.10, Math.max(1, state.coverScaleMultiplier));
                    }
                    if (typeof state.coverScaleSensitivity === 'number') {
                        state.coverScaleSensitivity = Math.min(200, Math.max(0, state.coverScaleSensitivity));
                    }
                }

                return persistedState;
            },
            name: 'store_full_screen_player',
            // `visualizerReturnToPlayer` is transient navigation intent used only to route
            // the "shrink visualizer" action back to the full-screen player; it isn't
            // meaningful across app restarts, so it's excluded from persistence.
            partialize: (state) => omit(state, ['visualizerReturnToPlayer']),
            version: 9,
        },
    ),
);

export const useFullScreenPlayerStoreActions = () =>
    useFullScreenPlayerStore((state) => state.actions);

export const useSetFullScreenPlayerStore = () =>
    useFullScreenPlayerStore((state) => state.actions.setStore);

export const useFullScreenPlayerOverlayState = () =>
    useFullScreenPlayerStore(
        (state) => ({
            expanded: state.expanded,
            visualizerExpanded: state.visualizerExpanded,
        }),
        shallow,
    );
