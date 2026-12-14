import { FilterButton } from '/@/renderer/features/shared/components/filter-button';
import { Button } from '/@/shared/components/button/button';
import { Group } from '/@/shared/components/group/group';
import { Modal } from '/@/shared/components/modal/modal';
import { MultiSelect } from '/@/shared/components/multi-select/multi-select';
import { NumberInput } from '/@/shared/components/number-input/number-input';
import { SegmentedControl } from '/@/shared/components/segmented-control/segmented-control';
import { Stack } from '/@/shared/components/stack/stack';
import { Text } from '/@/shared/components/text/text';
import { TextInput } from '/@/shared/components/text-input/text-input';
import { useDisclosure } from '/@/shared/hooks/use-disclosure';

type SegmentValue = 'all' | 'available' | 'unavailable' | 'yes' | 'no';

export interface YoutubeFiltersModalProps {
    channels: Array<{ label: string; value: string }>;
    channelFilter: string[];
    setChannelFilter: (value: string[]) => void;
    availabilityFilter: SegmentValue;
    setAvailabilityFilter: (value: SegmentValue) => void;
    watchedFilter: SegmentValue;
    setWatchedFilter: (value: SegmentValue) => void;
    favoriteFilter: SegmentValue;
    setFavoriteFilter: (value: SegmentValue) => void;
    minDuration: string;
    setMinDuration: (value: string) => void;
    maxDuration: string;
    setMaxDuration: (value: string) => void;
    publishedFrom: string;
    setPublishedFrom: (value: string) => void;
    publishedTo: string;
    setPublishedTo: (value: string) => void;
    minimumRating: string;
    setMinimumRating: (value: string) => void;
}

const filterSegments = (label: string, value: string, onChange: (value: 'all' | 'yes' | 'no') => void) => (
    <Stack gap="xs">
        <Text fw={500} size="sm">{label}</Text>
        <SegmentedControl
            data={[
                { label: 'Любое', value: 'all' },
                { label: 'Да', value: 'yes' },
                { label: 'Нет', value: 'no' },
            ]}
            onChange={(next) => onChange(next as 'all' | 'yes' | 'no')}
            size="sm"
            value={value}
            w="100%"
        />
    </Stack>
);

export const YoutubeFiltersModal = (props: YoutubeFiltersModalProps) => {
    const [opened, handlers] = useDisclosure(false);
    const isActive = props.channelFilter.length > 0
        || props.availabilityFilter !== 'all'
        || props.watchedFilter !== 'all'
        || props.favoriteFilter !== 'all'
        || props.minDuration !== '' || props.maxDuration !== ''
        || props.publishedFrom !== '' || props.publishedTo !== ''
        || props.minimumRating !== '';

    const reset = () => {
        props.setChannelFilter([]);
        props.setAvailabilityFilter('all');
        props.setWatchedFilter('all');
        props.setFavoriteFilter('all');
        props.setMinDuration('');
        props.setMaxDuration('');
        props.setPublishedFrom('');
        props.setPublishedTo('');
        props.setMinimumRating('');
    };

    return (
        <>
            <FilterButton isActive={isActive} onClick={handlers.toggle} />
            <Modal
                handlers={handlers}
                opened={opened}
                size="lg"
                styles={{
                    content: { height: '100%', maxHeight: '720px', maxWidth: 'var(--theme-content-max-width)', width: '100%' },
                }}
                title={
                    <Group justify="space-between" style={{ paddingRight: '3rem', width: '100%' }}>
                        <Text fw={600} size="lg">Фильтры</Text>
                        <Button onClick={reset} size="compact-sm" variant="subtle">Сбросить</Button>
                    </Group>
                }
            >
                <Stack gap="lg" p="md">
                    <Stack gap="xs">
                        <Text fw={500} size="sm">Каналы</Text>
                        <MultiSelect
                            clearable
                            data={props.channels}
                            onChange={props.setChannelFilter}
                            placeholder="Все каналы"
                            searchable
                            value={props.channelFilter}
                            width="100%"
                        />
                    </Stack>
                    <Stack gap="xs">
                        <Text fw={500} size="sm">Доступность видео</Text>
                        <SegmentedControl
                            data={[
                                { label: 'Любая', value: 'all' },
                                { label: 'Доступные', value: 'available' },
                                { label: 'Недоступные', value: 'unavailable' },
                            ]}
                            onChange={(value) => props.setAvailabilityFilter(value as SegmentValue)}
                            size="sm"
                            value={props.availabilityFilter}
                            w="100%"
                        />
                    </Stack>
                    <Group grow align="flex-start">
                        {filterSegments('Прослушано', props.watchedFilter, props.setWatchedFilter)}
                        {filterSegments('Избранное', props.favoriteFilter, props.setFavoriteFilter)}
                    </Group>
                    <Stack gap="xs">
                        <Text fw={500} size="sm">Длительность, минут</Text>
                        <Group grow>
                            <NumberInput min={0} onChange={(value) => props.setMinDuration(String(value ?? ''))} placeholder="От" value={props.minDuration === '' ? '' : Number(props.minDuration)} />
                            <NumberInput min={0} onChange={(value) => props.setMaxDuration(String(value ?? ''))} placeholder="До" value={props.maxDuration === '' ? '' : Number(props.maxDuration)} />
                        </Group>
                    </Stack>
                    <Stack gap="xs">
                        <Text fw={500} size="sm">Дата публикации</Text>
                        <Group grow>
                            <TextInput onChange={(event) => props.setPublishedFrom(event.currentTarget.value)} type="date" value={props.publishedFrom} />
                            <TextInput onChange={(event) => props.setPublishedTo(event.currentTarget.value)} type="date" value={props.publishedTo} />
                        </Group>
                    </Stack>
                    <Stack gap="xs">
                        <Text fw={500} size="sm">Минимальный рейтинг</Text>
                        <SegmentedControl
                            data={[
                                { label: 'Любой', value: '' },
                                { label: '1+', value: '1' },
                                { label: '2+', value: '2' },
                                { label: '3+', value: '3' },
                                { label: '4+', value: '4' },
                                { label: '5', value: '5' },
                            ]}
                            onChange={props.setMinimumRating}
                            size="sm"
                            value={props.minimumRating}
                            w="100%"
                        />
                    </Stack>
                </Stack>
            </Modal>
        </>
    );
};
