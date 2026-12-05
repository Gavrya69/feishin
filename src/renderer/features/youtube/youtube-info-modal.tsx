import { Table } from '/@/shared/components/table/table';

const LABELS: Record<string, string> = {
    id: 'ID', external_id: 'Внешний ID', url: 'URL', channel_url: 'Ссылка на канал', imageUrl: 'Ссылка на изображение',
    avatar_url: 'Ссылка на аватар', banner_url: 'Ссылка на баннер', custom_avatar_url: 'Пользовательский аватар',
    title: 'Название', name: 'Имя', description: 'Описание', channel_description: 'Описание канала',
    channel_title: 'Канал', published_at: 'Дата публикации', last_video_published_at: 'Дата последнего видео',
    last_checked_at: 'Последняя проверка', added_at: 'Дата добавления', first_seen_at: 'Первое обнаружение', date_added: 'Дата добавления',
    duration_seconds: 'Длительность (секунды)', subscriber_count: 'Подписчики', public_video_count: 'Публичные видео',
    video_count: 'Количество видео', item_count: 'Импортировано видео', channel_view_count: 'Просмотры канала',
    view_count: 'Просмотры', known_duration_seconds: 'Общая известная длительность (секунды)', all_videos: 'Все видео',
    enabled: 'Включён', provider: 'Источник', subscription_id: 'ID подписки', custom_cover_path: 'Путь к обложке канала',
    cachedAudio: 'Аудио в кэше', cache: 'Кэш', file_size: 'Размер файла', status: 'Статус', cached: 'В кэше',
    path: 'Путь', error: 'Ошибка', tags: 'Теги', categories: 'Категории', language: 'Язык',
    favorite: 'Избранное', rating: 'Оценка', watched: 'Прослушано', resume_seconds: 'Позиция остановки (секунды)',
    play_count: 'Количество воспроизведений', last_played_at: 'Последнее воспроизведение', audio_codec: 'Аудиокодек', audio_bitrate: 'Битрейт аудио',
    sample_rate: 'Частота дискретизации', audio_bit_depth: 'Разрядность', audio_channels: 'Аудиоканалы',
    thumbnail: 'Миниатюра', channel_country: 'Страна', channel_custom_url: 'Пользовательская ссылка канала',
    channel_created_at: 'Дата создания канала', created_at: 'Дата создания', release_date: 'Дата выхода',
    allVideos: 'Все видео', songCount: 'Импортировано видео', youtubeAllVideos: 'Режим всех видео', owner: 'Владелец',
    custom_cover_url: 'Пользовательская обложка', thumbnail_url: 'Ссылка на миниатюру',
};

type InfoRow = { label: string; value: string };

const formatLabel = (key: string) => LABELS[key] || key
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/_/g, ' ')
    .replace(/^\w/, (letter) => letter.toUpperCase());

const formatValue = (value: unknown): string => {
    if (value === null || value === undefined || value === '') return '—';
    if (typeof value === 'boolean') return value ? 'Да' : 'Нет';
    if (typeof value === 'string' || typeof value === 'number') return String(value);
    if (Array.isArray(value)) {
        if (value.every((item) => item === null || ['string', 'number', 'boolean'].includes(typeof item))) {
            return value.map((item) => item === null ? '—' : typeof item === 'boolean' ? (item ? 'Да' : 'Нет') : String(item)).join(', ') || '—';
        }
        return value.map((item) => {
            if (item && typeof item === 'object') {
                return Object.entries(item as Record<string, unknown>)
                    .map(([key, itemValue]) => `${formatLabel(key)}: ${formatValue(itemValue)}`)
                    .join('; ');
            }
            return String(item ?? '—');
        }).join('\n') || '—';
    }
    return '[object]';
};

const flattenInfo = (data: unknown, parent = ''): InfoRow[] => {
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
        return [{ label: parent || 'Значение', value: formatValue(data) }];
    }

    return Object.entries(data as Record<string, unknown>).flatMap(([key, value]) => {
        const label = parent ? `${parent} / ${formatLabel(key)}` : formatLabel(key);
        if (value && typeof value === 'object' && !Array.isArray(value)) {
            const children = flattenInfo(value, label);
            return children.length ? children : [{ label, value: '—' }];
        }
        return [{ label, value: formatValue(value) }];
    });
};

export const YoutubeInfoModal = ({ data }: { data: unknown }) => {
    const rows = flattenInfo(data);

    return (
        <div style={{ maxHeight: '70vh', overflow: 'auto', width: '100%' }}>
            <Table layout="fixed" striped withTableBorder>
                <Table.Thead>
                    <Table.Tr>
                        <Table.Th style={{ width: '34%' }}>Поле</Table.Th>
                        <Table.Th>Значение</Table.Th>
                    </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                    {rows.map((row, index) => (
                        <Table.Tr key={`${row.label}-${index}`}>
                            <Table.Th style={{ verticalAlign: 'top', overflowWrap: 'anywhere' }}>{row.label}</Table.Th>
                            <Table.Td style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{row.value}</Table.Td>
                        </Table.Tr>
                    ))}
                </Table.Tbody>
            </Table>
        </div>
    );
};
