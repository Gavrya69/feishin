import { useTranslation } from 'react-i18next';

import { FullscreenPlayerSettings } from '/@/renderer/features/settings/components/general/fullscreen-player-settings';
import {
    ListConfigBooleanControl,
    ListConfigTable,
} from '/@/renderer/features/shared/components/list-config-menu';
import {
    PlayerItem,
    useSettingsStoreActions,
    useFullScreenPlayerStore,
    useFullScreenPlayerStoreActions,
    useGeneralSettings,
    useSettingsStore,
} from '/@/renderer/store';
import { Fieldset } from '/@/shared/components/fieldset/fieldset';
import { NumberInput } from '/@/shared/components/number-input/number-input';
import { ColorInput } from '/@/shared/components/color-input/color-input';
import { Divider } from '/@/shared/components/divider/divider';
import { Group } from '/@/shared/components/group/group';
import { Button } from '/@/shared/components/button/button';
import { Text } from '/@/shared/components/text/text';
import { SegmentedControl } from '/@/shared/components/segmented-control/segmented-control';
import { Select } from '/@/shared/components/select/select';
import { Slider } from '/@/shared/components/slider/slider';
import { Stack } from '/@/shared/components/stack/stack';

export const FullScreenPlayerSettingsForm = () => {
    const { t } = useTranslation();
    const {
        coverArtSize,
        mergeVisualizer, mergeVisualizerRadial, mergeVisualizerCoverGradient,
        dynamicBackground,
        dynamicImageBlur,
        dynamicIsImage,
        opacity,
        playerItemAlignment,
        titleDisplayType,
        titleLineCount,
        useImageAspectRatio,
    } = useFullScreenPlayerStore();
    const { setStore } = useFullScreenPlayerStoreActions();
    const { playerItems, fullscreenTransitionDuration, fullscreenTransitionEasing } = useGeneralSettings();
    const { setSettings } = useSettingsStoreActions();
    const visualizerType = useSettingsStore((state) => state.visualizer.type);

    const isTitleEnabled = !playerItems.find((item) => item.id === PlayerItem.TITLE)?.disabled;

    const playerOptions = [
        {
            component: (
                <ListConfigBooleanControl
                    onChange={(value) => setStore({ dynamicBackground: value })}
                    value={!!dynamicBackground}
                />
            ),
            id: 'dynamicBackground',
            label: t('page.fullscreenPlayer.config.dynamicBackground'),
        },
        {
            component: (
                <ListConfigBooleanControl
                    onChange={(value) => setStore({ dynamicIsImage: value })}
                    value={!!dynamicIsImage}
                />
            ),
            id: 'dynamicIsImage',
            isHidden: !dynamicBackground,
            label: t('page.fullscreenPlayer.config.dynamicIsImage'),
        },
        {
            component: (
                <Slider
                    defaultValue={dynamicImageBlur}
                    label={(value) => `${value} rem`}
                    marks={[
                        { label: '1.5', value: 1.5 },
                        { label: '3.0', value: 3 },
                        { label: '4.5', value: 4.5 },
                    ]}
                    max={6}
                    min={0}
                    onChangeEnd={(value) => setStore({ dynamicImageBlur: Number(value) })}
                    step={0.5}
                    w="50%"
                />
            ),
            id: 'dynamicImageBlur',
            isHidden: !(dynamicBackground && dynamicIsImage),
            label: t('page.fullscreenPlayer.config.dynamicImageBlur'),
        },
        {
            component: (
                <Slider
                    defaultValue={opacity}
                    label={(value) => `${value} %`}
                    marks={[
                        { label: '25%', value: 25 },
                        { label: '50%', value: 50 },
                        { label: '75%', value: 75 },
                    ]}
                    max={100}
                    min={0}
                    onChangeEnd={(value) => setStore({ opacity: Number(value) })}
                    w="50%"
                />
            ),
            id: 'opacity',
            isHidden: !dynamicBackground,
            label: t('page.fullscreenPlayer.config.opacity'),
        },
        {
            component: (
                <ListConfigBooleanControl
                    onChange={(value) => setStore({ useImageAspectRatio: value })}
                    value={useImageAspectRatio}
                />
            ),
            id: 'useImageAspectRatio',
            label: t('page.fullscreenPlayer.config.useImageAspectRatio'),
        },
        {
            component: (
                <Slider
                    defaultValue={coverArtSize}
                    label={(value) => `${value}px`}
                    marks={[
                        { label: '60px', value: 60 },
                        { label: '80px', value: 80 },
                        { label: '100px', value: 100 },
                    ]}
                    max={100}
                    min={55}
                    onChangeEnd={(value) => setStore({ coverArtSize: Number(value) })}
                    w="50%"
                />
            ),
            id: 'coverArtSize',
            label: t('page.fullscreenPlayer.config.coverArtSize'),
        },
        {
            component: (
                <SegmentedControl
                    data={[
                        { label: t('common.left'), value: 'left' },
                        { label: t('common.center'), value: 'center' },
                        { label: t('common.right'), value: 'right' },
                    ]}
                    onChange={(value) =>
                        setStore({ playerItemAlignment: value as 'center' | 'left' | 'right' })
                    }
                    value={playerItemAlignment}
                    w="100%"
                />
            ),
            id: 'playerItemAlignment',
            label: t('page.fullscreenPlayer.config.playerItemAlignment'),
        },
        {
            component: (
                <Select
                    data={[
                        {
                            label: t('page.fullscreenPlayer.config.titleDisplayType', {
                                context: 'optionMultiLine',
                            }),
                            value: 'multiLine',
                        },
                        {
                            label: t('page.fullscreenPlayer.config.titleDisplayType', {
                                context: 'optionScroll',
                            }),
                            value: 'scroll',
                        },
                    ]}
                    onChange={(value) =>
                        setStore({ titleDisplayType: value as 'multiLine' | 'scroll' })
                    }
                    value={titleDisplayType}
                    width="100%"
                />
            ),
            id: 'titleDisplayType',
            isHidden: !isTitleEnabled,
            label: t('page.fullscreenPlayer.config.titleDisplayType'),
        },
        {
            component: (
                <NumberInput
                    defaultValue={titleLineCount}
                    hideControls={false}
                    max={10}
                    min={1}
                    onBlur={(e) => setStore({ titleLineCount: Number(e.currentTarget.value) })}
                    step={1}
                    width={100}
                />
            ),
            id: 'titleLineCount',
            isHidden: !(isTitleEnabled && titleDisplayType === 'multiLine'),
            label: t('page.fullscreenPlayer.config.titleLineCount'),
        },
    ];

    return (
        <Stack>
            <Fieldset legend={t('page.fullscreenPlayer.config.visualizerMerge')} p="md" styles={{ legend: { fontWeight: 700 } }}>
                <Stack>
                    <ListConfigTable options={[
                        { id: 'mergeVisualizer', label: t('page.fullscreenPlayer.config.mergeVisualizer'), isHidden: visualizerType !== 'audiomotionanalyzer', component: (
                            <ListConfigBooleanControl onChange={(value) => setStore({ mergeVisualizer: value })} value={mergeVisualizer} />
                        ) },
                        { id: 'mergeVisualizerRadial', label: t('page.fullscreenPlayer.config.mergeVisualizerRadial'), isHidden: visualizerType !== 'audiomotionanalyzer', component: (
                            <ListConfigBooleanControl onChange={(value) => setStore({ mergeVisualizerRadial: value })} value={mergeVisualizerRadial} />
                        ) },
                        { id: 'mergeVisualizerCoverGradient', label: t('page.fullscreenPlayer.config.mergeVisualizerCoverGradient'), isHidden: visualizerType !== 'audiomotionanalyzer', component: (
                            <ListConfigBooleanControl onChange={(value) => setStore({ mergeVisualizerCoverGradient: value })} value={mergeVisualizerCoverGradient} />
                        ) },
                    ]} />
                </Stack>
            </Fieldset>
            <FullScreenCoverEffectsSettings />
            <Fieldset legend={t('page.fullscreenPlayer.config.animation')} p="md" styles={{ legend: { fontWeight: 700 } }}>
                <div style={{ alignItems: 'center', display: 'flex', gap: '1rem', minWidth: 0, width: '100%' }}>
                    <Select
                        data={[
                            { label: t('page.fullscreenPlayer.config.animationEasingLinear'), value: 'linear' },
                            { label: t('page.fullscreenPlayer.config.animationEasingQuadratic'), value: 'easeOutQuad' },
                            { label: t('page.fullscreenPlayer.config.animationEasingCubic'), value: 'easeOutCubic' },
                        ]}
                        onChange={(value) =>
                            setSettings({
                                general: {
                                    fullscreenTransitionEasing: value as 'linear' | 'easeOutQuad' | 'easeOutCubic',
                                },
                            })
                        }
                        value={fullscreenTransitionEasing === 'easeInQuad' || fullscreenTransitionEasing === 'easeInCubic'
                            ? fullscreenTransitionEasing === 'easeInQuad' ? 'easeOutQuad' : 'easeOutCubic'
                            : fullscreenTransitionEasing}
                        width="45%"
                    />
                    <div style={{ boxSizing: 'border-box', flex: 1, minWidth: 0, paddingRight: '2rem' }}>
                        <Slider
                            defaultValue={fullscreenTransitionDuration}
                            label={(value) => `${value} ms`}
                            marks={[
                                { label: '0 ms', value: 0 },
                                { label: '500 ms', value: 500 },
                                { label: '1000 ms', value: 1000 },
                            ]}
                            max={1000}
                            min={0}
                            onChangeEnd={(value) =>
                                setSettings({ general: { fullscreenTransitionDuration: Number(value) } })
                            }
                            step={50}
                            style={{ minWidth: 0, width: '100%' }}
                        />
                    </div>
                </div>
            </Fieldset>
            <Fieldset p="md">
                <ListConfigTable options={playerOptions} />
            </Fieldset>
            <Fieldset p="md">
                <FullscreenPlayerSettings showDescription={false} />
            </Fieldset>
        </Stack>
    );
};


const FULLSCREEN_FREQUENCIES = [
    { label: 'Свой диапазон', value: 'custom' },
    { label: 'Басы', value: 'bass' },
    { label: 'Нижняя середина', value: 'lower-mid' },
    { label: 'Середина', value: 'mid' },
    { label: 'Верхняя середина', value: 'upper-mid' },
    { label: 'Высокие', value: 'treble' },
];

const COVER_FREQUENCY_RANGES: Record<string, [number, number]> = {
    bass: [20, 250], 'lower-mid': [250, 500], mid: [500, 2000],
    'upper-mid': [2000, 6000], treble: [6000, 20000],
};

const FullScreenCoverEffectsSettings = () => {
    const { t } = useTranslation();
    const settings = useFullScreenPlayerStore();
    const { setStore } = useFullScreenPlayerStoreActions();
    const update = (key: string, value: unknown) => setStore({ [key]: value } as any);

    const renderReaction = (prefix: 'coverGlow' | 'coverScale') => {
        const enabled = prefix === 'coverGlow' ? settings.coverGlowEnabled : settings.coverScaleEnabled;
        const react = prefix === 'coverGlow' ? settings.coverGlowReact : settings.coverScaleReact;
        const frequency = prefix === 'coverGlow' ? settings.coverGlowFrequency : settings.coverScaleFrequency;
        const minFreq = prefix === 'coverGlow' ? settings.coverGlowMinFreq : settings.coverScaleMinFreq;
        const maxFreq = prefix === 'coverGlow' ? settings.coverGlowMaxFreq : settings.coverScaleMaxFreq;
        const sensitivity = prefix === 'coverGlow' ? settings.coverGlowSensitivity : settings.coverScaleSensitivity;
        const threshold = prefix === 'coverGlow' ? settings.coverGlowThreshold : settings.coverScaleThreshold;
        const speed = prefix === 'coverGlow' ? settings.coverGlowSpeed : settings.coverScaleSpeed;
        const updateFrequency = (value: string | null) => {
            const next = value || 'bass';
            update(`${prefix}Frequency`, next);
            if (next !== 'custom') {
                const [min, max] = COVER_FREQUENCY_RANGES[next] || COVER_FREQUENCY_RANGES.bass;
                update(`${prefix}MinFreq`, min);
                update(`${prefix}MaxFreq`, max);
            }
        };

        return (
            <Stack gap="sm">
                <div style={{ display: 'grid', gap: '0.75rem', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', minWidth: 0 }}>
                    <Button disabled={!enabled} onClick={() => update(`${prefix}React`, !react)} style={{ fontStyle: 'normal', fontWeight: 400, minWidth: 0 }} variant={react ? 'filled' : 'default'}>
                        {t('page.fullscreenPlayer.config.reactToSound')}
                    </Button>
                    <div style={{ minWidth: 0 }}>
                        <Stack gap="sm">
                            <Text size="sm" style={{ fontStyle: 'italic', fontWeight: 400 }} ta="center">{t('page.fullscreenPlayer.config.sensitivity')}</Text>
                            <Slider disabled={!enabled || !react} value={sensitivity} label={null} max={200} min={0} step={5} onChange={(value) => update(`${prefix}Sensitivity`, value)} style={{ width: '100%' }} />
                            <Text size="sm" ta="center">{sensitivity}%</Text>
                        </Stack>
                    </div>
                    <div style={{ minWidth: 0 }}>
                        <Stack gap="sm">
                            <Text size="sm" style={{ fontStyle: 'italic', fontWeight: 400 }} ta="center">{t('page.fullscreenPlayer.config.threshold')}</Text>
                            <Slider disabled={!enabled || !react} value={threshold} label={null} max={100} min={0} step={5} onChange={(value) => update(`${prefix}Threshold`, value)} style={{ width: '100%' }} />
                            <Text size="sm" ta="center">{threshold}%</Text>
                        </Stack>
                    </div>
                    <div style={{ minWidth: 0 }}>
                        <Stack gap="sm">
                            <Text size="sm" style={{ fontStyle: 'italic', fontWeight: 400 }} ta="center">{t('page.fullscreenPlayer.config.responseSpeed')}</Text>
                            <Slider disabled={!enabled || !react} value={speed} label={null} max={500} min={0} step={10} onChange={(value) => update(`${prefix}Speed`, value)} style={{ width: '100%' }} />
                            <Text size="sm" ta="center">{speed} ms</Text>
                        </Stack>
                    </div>
                </div>
                <div style={{ display: 'grid', gap: '0.75rem', gridTemplateColumns: '1.25fr 1fr 1fr', minWidth: 0 }}>
                    <Select data={FULLSCREEN_FREQUENCIES} disabled={!enabled || !react} label={t('page.fullscreenPlayer.config.frequencyRange')} onChange={updateFrequency} value={frequency} />
                    <NumberInput disabled={!enabled || !react || frequency !== 'custom'} label={t('page.fullscreenPlayer.config.minFrequency')} min={20} max={Math.max(20, maxFreq)} step={10} value={minFreq} onChange={(value) => { if (value !== '' && Number.isFinite(Number(value))) update(`${prefix}MinFreq`, Math.min(Number(value), maxFreq)); }} width="100%" />
                    <NumberInput disabled={!enabled || !react || frequency !== 'custom'} label={t('page.fullscreenPlayer.config.maxFrequency')} min={minFreq} max={22000} step={10} value={maxFreq} onChange={(value) => { if (value !== '' && Number.isFinite(Number(value))) update(`${prefix}MaxFreq`, Math.max(Number(value), minFreq)); }} width="100%" />
                </div>
            </Stack>
        );
    };

    return (
        <Fieldset legend={t('page.fullscreenPlayer.config.coverAudioEffects')} p="md" styles={{ legend: { fontWeight: 700 } }}>
            <Stack gap="md">
                <Text style={{ fontStyle: 'italic', fontWeight: 400 }}>{t('page.fullscreenPlayer.config.coverGlow')}</Text>
                <div style={{ display: 'grid', gap: '0.75rem', gridTemplateColumns: 'minmax(130px, 0.9fr) repeat(3, minmax(0, 1fr))', minWidth: 0 }}>
                    <Button onClick={() => update('coverGlowEnabled', !settings.coverGlowEnabled)} style={{ fontStyle: 'normal', fontWeight: 400, minWidth: 0 }} variant={settings.coverGlowEnabled ? 'filled' : 'default'}>
                        {t('page.fullscreenPlayer.config.coverGlow')}
                    </Button>
                    <div style={{ minWidth: 0 }}>
                        <ColorInput aria-label="Цвет свечения обложки" disabled={!settings.coverGlowEnabled} format="hex" label={null} styles={{ label: { display: 'none' } }} value={settings.coverGlowColor} onChangeEnd={(value) => update('coverGlowColor', value)} />
                    </div>
                    <div style={{ minWidth: 0 }}>
                        <Stack gap="sm">
                            <Text size="sm" style={{ fontStyle: 'italic', fontWeight: 400 }} ta="center">
                                {t('page.fullscreenPlayer.config.radius')}
                            </Text>
                            <Slider disabled={!settings.coverGlowEnabled} value={settings.coverGlowRadius} label={null} max={60} min={0} step={1} onChange={(value) => update('coverGlowRadius', value)} style={{ width: '100%' }} />
                            <Text size="sm" ta="center">{settings.coverGlowRadius} px</Text>
                        </Stack>
                    </div>
                    <div style={{ minWidth: 0 }}>
                        <Stack gap="sm">
                            <Text size="sm" style={{ fontStyle: 'italic', fontWeight: 400 }} ta="center">
                                {t('page.fullscreenPlayer.config.intensity')}
                            </Text>
                            <Slider disabled={!settings.coverGlowEnabled} value={settings.coverGlowIntensity} label={null} max={5} min={0} step={0.1} onChange={(value) => update('coverGlowIntensity', value)} style={{ width: '100%' }} />
                            <Text size="sm" ta="center">{settings.coverGlowIntensity.toFixed(1)}</Text>
                        </Stack>
                    </div>
                </div>
                {renderReaction('coverGlow')}
                <Divider />
                <Text style={{ fontStyle: 'italic', fontWeight: 400 }}>{t('page.fullscreenPlayer.config.coverScale')}</Text>
                <div style={{ display: 'grid', gap: '0.75rem', gridTemplateColumns: 'minmax(150px, 0.65fr) minmax(0, 1.35fr)', minWidth: 0 }}>
                    <Button onClick={() => update('coverScaleEnabled', !settings.coverScaleEnabled)} style={{ fontStyle: 'normal', fontWeight: 400, minWidth: 0 }} variant={settings.coverScaleEnabled ? 'filled' : 'default'}>
                        {t('page.fullscreenPlayer.config.coverScale')}
                    </Button>
                    <div style={{ minWidth: 0, paddingRight: '0.5rem' }}>
                        <Stack gap="sm">
                            <Text size="sm" style={{ fontStyle: 'italic', fontWeight: 400 }} ta="center">
                                {t('page.fullscreenPlayer.config.scaleMultiplier')}
                            </Text>
                            <Slider disabled={!settings.coverScaleEnabled} value={Math.min(1.20, Math.max(1, settings.coverScaleMultiplier))} label={null} max={1.20} min={1} step={0.005} onChange={(value) => update('coverScaleMultiplier', value)} style={{ width: '100%' }} />
                            <Text size="sm" ta="center" style={{ fontStyle: 'normal', fontWeight: 400 }}>×{settings.coverScaleMultiplier.toFixed(3)}</Text>
                        </Stack>
                    </div>
                </div>
                {renderReaction('coverScale')}
            </Stack>
        </Fieldset>
    );
};
