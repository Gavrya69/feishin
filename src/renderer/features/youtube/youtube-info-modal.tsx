import { Group } from '/@/shared/components/group/group';
import { Stack } from '/@/shared/components/stack/stack';
import { Text } from '/@/shared/components/text/text';

export type YoutubeInfoRow = { label: string; value: unknown };

const displayValue = (value: unknown) => {
    if (value === null || value === undefined || value === '') return '—';
    if (typeof value === 'boolean') return value ? 'Да' : 'Нет';
    if (Array.isArray(value)) return value.length ? value.join(', ') : '—';
    if (typeof value === 'object') return JSON.stringify(value, null, 2);
    return String(value);
};

export const YoutubeInfoModal = ({ rows }: { rows: YoutubeInfoRow[] }) => (
    <Stack gap="sm">
        {rows.map(({ label, value }) => (
            <Group align="flex-start" gap="md" key={label} wrap="nowrap">
                <Text fw={600} style={{ flex: '0 0 170px' }}>{label}</Text>
                <Text style={{ flex: '1 1 auto', overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}>{displayValue(value)}</Text>
            </Group>
        ))}
    </Stack>
);
