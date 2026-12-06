import { useEffect, useState } from 'react';
import clsx from 'clsx';

import { ListConfigTable } from '/@/renderer/features/shared/components/list-config-menu';
import { Switch } from '/@/shared/components/switch/switch';
import { ActionIcon, ActionIconGroup } from '/@/shared/components/action-icon/action-icon';
import { Checkbox } from '/@/shared/components/checkbox/checkbox';
import tableConfigStyles from '/@/renderer/features/shared/components/table-config.module.css';
import { useLocalStorage } from '/@/shared/hooks/use-local-storage';
import { closeAllModals, openModal } from '/@/shared/components/modal/modal';
import { ModalButton } from '/@/shared/components/modal/model-shared';
import { TextInput } from '/@/shared/components/text-input/text-input';
import { Stack } from '/@/shared/components/stack/stack';
import { Group } from '/@/shared/components/group/group';
import { Text } from '/@/shared/components/text/text';
import { toast } from '/@/shared/components/toast/toast';
import { YOUTUBE_DISABLED_CATEGORY_IDS_KEY, type YoutubeCategory } from '/@/renderer/features/youtube/hooks/use-youtube-categories';

export type YoutubeCacheSettings = {
    retention_days: number;
    prefetch_count: number;
    max_cache_gb: number;
    cache_dir: string;
    show_cache_notifications: boolean;
    import_video_limit: number;
    quick_refresh_limit: number;
};

export type YoutubeCacheInfo = { used_bytes: number; limit_bytes: number; items: Array<{ video_id: string; status: string }> };

const inputStyle: React.CSSProperties = {
    minWidth: 0,
    width: '100%',
    boxSizing: 'border-box',
    padding: '.6rem .7rem',
    border: '1px solid var(--theme-colors-border)',
    borderRadius: 'var(--theme-radius-md)',
    background: 'var(--theme-colors-surface)',
    color: 'var(--theme-colors-text)',
};

const YoutubeCacheSettingsForm = ({
    settings,
    cacheInfo,
    onSave,
    onClear,
}: {
    settings: YoutubeCacheSettings;
    cacheInfo: YoutubeCacheInfo | null;
    onSave: (patch: Partial<YoutubeCacheSettings>) => Promise<void>;
    onClear: () => Promise<void>;
}) => {
    const [draft, setDraft] = useState(settings);
    const [rawDraft, setRawDraft] = useState({
        quick_refresh_limit: String(settings.quick_refresh_limit),
        import_video_limit: String(settings.import_video_limit),
        retention_days: String(settings.retention_days),
        prefetch_count: String(settings.prefetch_count),
        max_cache_gb: String(settings.max_cache_gb),
    });
    const [clearing, setClearing] = useState(false);
    const [pending, setPending] = useState<Set<string>>(new Set());
    const fields: Array<{ key: 'quick_refresh_limit' | 'import_video_limit' | 'retention_days' | 'prefetch_count' | 'max_cache_gb'; label: string; min: number; max: number }> = [
        { key: 'quick_refresh_limit', label: 'Видео при мелком обновлении', min: 1, max: 10000 },
        { key: 'import_video_limit', label: 'Видео при добавлении (0 = все)', min: 0, max: 10000 },
        { key: 'retention_days', label: 'Срок хранения, дней', min: 1, max: 365 },
        { key: 'prefetch_count', label: 'Предзагрузка следующих элементов', min: 0, max: 10 },
        { key: 'max_cache_gb', label: 'Лимит кэша, ГБ', min: 1, max: 1000 },
    ];

    const saveField = async (key: keyof YoutubeCacheSettings, value: YoutubeCacheSettings[keyof YoutubeCacheSettings]) => {
        setPending((current) => new Set(current).add(key));
        try {
            await onSave({ [key]: value } as Partial<YoutubeCacheSettings>);
        } catch (error) {
            toast.error({ message: error instanceof Error ? error.message : 'Не удалось сохранить настройку кэша' });
        } finally {
            setPending((current) => { const next = new Set(current); next.delete(key); return next; });
        }
    };

    return (
        <Stack gap="md">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '1rem' }}>
                {fields.map((field) => (
                    <label key={field.key} style={{ display: 'grid', gap: '.4rem', minWidth: 0, fontSize: '.875rem', color: 'var(--theme-colors-text-secondary)' }}>
                        {field.label}
                        <input
                            max={field.max}
                            min={field.min}
                            onBlur={() => {
                                const normalized = String(draft[field.key]);
                                setRawDraft((current) => ({ ...current, [field.key]: normalized }));
                            }}
                            onChange={(event) => {
                                // Read the value synchronously and keep blank input editable while typing.
                                const rawValue = event.currentTarget.value;
                                setRawDraft((current) => ({ ...current, [field.key]: rawValue }));
                                if (!rawValue.trim()) return;
                                const parsed = Number(rawValue);
                                if (!Number.isFinite(parsed)) return;
                                const value = Math.max(field.min, Math.min(field.max, Math.round(parsed)));
                                setDraft((current) => ({ ...current, [field.key]: value }));
                                void saveField(field.key, value);
                            }}
                            style={inputStyle}
                            type="number"
                            value={rawDraft[field.key]}
                        />
                    </label>
                ))}
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: '.6rem' }}>
                <input
                    checked={draft.show_cache_notifications}
                    onChange={(event) => {
                        const checked = event.currentTarget.checked;
                        setDraft((current) => ({ ...current, show_cache_notifications: checked }));
                        void saveField('show_cache_notifications', checked);
                    }}
                    type="checkbox"
                />
                Показывать уведомления о кэшировании аудио
                {pending.has('show_cache_notifications') && <Text isMuted size="xs">Сохранение…</Text>}
            </label>
            <Text isMuted size="sm">Папка кэша: <code>{settings.cache_dir}</code></Text>
            <Text isMuted size="sm">Занято: {((cacheInfo?.used_bytes || 0) / 1024 / 1024 / 1024).toFixed(2)} / {draft.max_cache_gb} ГБ. Кэш не подключается к Navidrome.</Text>
            <Text isMuted size="sm">Короткое обновление проверяет последние N видео; полное — все публикации канала. При первом подключении собираются все видео, если не задан отдельный лимит импорта.</Text>
            <Group justify="center" wrap="wrap">
                <ModalButton
                    color="red"
                    disabled={clearing}
                    loading={clearing}
                    onClick={async () => {
                        setClearing(true);
                        try { await onClear(); }
                        catch (error) { toast.error({ message: error instanceof Error ? error.message : 'Не удалось очистить кэш' }); }
                        finally { setClearing(false); }
                    }}
                    style={{ display: 'flex', justifyContent: 'center', textAlign: 'center', minWidth: '9rem' }}
                    type="button"
                    variant="subtle"
                >
                    <span style={{ display: 'block', width: '100%', textAlign: 'center' }}>Очистить кэш</span>
                </ModalButton>
            </Group>
        </Stack>
    );
};

export const openYoutubeCacheSettingsModal = (
    settings: YoutubeCacheSettings,
    cacheInfo: YoutubeCacheInfo | null,
    onSave: (patch: Partial<YoutubeCacheSettings>) => Promise<void>,
    onClear: () => Promise<void>,
) => openModal({
    children: <YoutubeCacheSettingsForm cacheInfo={cacheInfo} onClear={onClear} onSave={onSave} settings={settings} />,
    size: 'lg',
    title: 'Настройки кэша YouTube',
});

export const YoutubeGroupingConfigPanel = ({
    initialCategories,
    isGrouped,
    onGroupingChange,
    onCreate,
    onDelete,
    onReorder,
}: {
    initialCategories: YoutubeCategory[];
    isGrouped: boolean;
    onGroupingChange: (value: boolean) => void;
    onCreate: (name: string) => Promise<YoutubeCategory>;
    onDelete: (id: number) => Promise<void>;
    onReorder: (ids: number[]) => Promise<YoutubeCategory[]>;
}) => {
    const [items, setItems] = useState(initialCategories);
    const [name, setName] = useState('');
    const [busy, setBusy] = useState(false);
    const [draggedId, setDraggedId] = useState<number | null>(null);
    const [dragOver, setDragOver] = useState<{ id: number; edge: 'top' | 'bottom' } | null>(null);
    const [groupingEnabled, setGroupingEnabled] = useState(isGrouped);
    const [disabledCategoryIds, setDisabledCategoryIds] = useLocalStorage<number[]>({
        defaultValue: [],
        key: YOUTUBE_DISABLED_CATEGORY_IDS_KEY,
    });

    useEffect(() => setItems(initialCategories), [initialCategories]);
    useEffect(() => setGroupingEnabled(isGrouped), [isGrouped]);

    const move = async (fromId: number, toId: number, edge: 'top' | 'bottom' = 'top') => {
        if (fromId === toId || busy) return;
        const from = items.findIndex((item) => item.id === fromId);
        if (from < 0 || !items.some((item) => item.id === toId)) return;
        const next = [...items];
        const [moved] = next.splice(from, 1);
        const target = next.findIndex((item) => item.id === toId);
        if (target < 0) return;
        next.splice(target + (edge === 'bottom' ? 1 : 0), 0, moved);
        setItems(next);
        try {
            setBusy(true);
            const saved = await onReorder(next.map((item) => item.id));
            setItems(saved);
        } catch (error) {
            setItems(items);
            toast.error({ message: error instanceof Error ? error.message : 'Не удалось изменить порядок категорий' });
        } finally {
            setBusy(false);
        }
    };

    return (
        <Stack gap="md">
            <Text fw={600} size="sm">Группировка каналов</Text>
            <ListConfigTable options={[
                {
                    component: <Switch checked={groupingEnabled} onChange={(event) => {
                        const next = event.currentTarget.checked;
                        setGroupingEnabled(next);
                        onGroupingChange(next);
                    }} />,
                    description: 'Группировать каналы по категориям в списке каналов и на боковой панели.',
                    id: 'youtube-category-grouping',
                    label: 'Включить группировку',
                },
            ]} />
            <Group align="center" justify="space-between" wrap="wrap">
                <Text fw={600} size="sm">Категории</Text>
                <Text isMuted size="xs">Перетащи строку или используй стрелки, чтобы изменить порядок.</Text>
            </Group>
            <form onSubmit={async (event) => {
                event.preventDefault();
                const trimmed = name.trim();
                if (!trimmed || busy) return;
                setBusy(true);
                try {
                    const created = await onCreate(trimmed);
                    setItems((current) => [...current.filter((entry) => entry.id !== created.id), created].sort((a, b) => a.sort_order - b.sort_order));
                    setName('');
                } catch (error) {
                    toast.error({ message: error instanceof Error ? error.message : 'Не удалось создать категорию' });
                } finally {
                    setBusy(false);
                }
            }}>
                <Group align="end" gap="sm" wrap="nowrap">
                    <div style={{ flex: 1, minWidth: 0 }}><TextInput label="Новая категория" maxLength={80} onChange={(event) => setName(event.currentTarget.value)} placeholder="Например, Nightcore" value={name} /></div>
                    <ModalButton disabled={!name.trim() || busy} loading={busy} type="submit">Добавить</ModalButton>
                </Group>
            </form>
            <Text isMuted size="xs">Сними галочку, чтобы временно убрать категорию из группировки. Её каналы останутся в разделе «Без категории». Удаление категории не удаляет каналы.</Text>
            <Stack gap="xs">
                {items.map((category, index) => (
                    <div
                        className={clsx(tableConfigStyles.item, {
                            [tableConfigStyles.draggedOverBottom]: dragOver?.id === category.id && dragOver.edge === 'bottom',
                            [tableConfigStyles.draggedOverTop]: dragOver?.id === category.id && dragOver.edge === 'top',
                            [tableConfigStyles.dragging]: draggedId === category.id,
                        })}
                        key={category.id}
                        onDragOver={(event) => {
                            if (draggedId === null || draggedId === category.id) return;
                            event.preventDefault();
                            const rect = event.currentTarget.getBoundingClientRect();
                            const edge = event.clientY < rect.top + rect.height / 2 ? 'top' : 'bottom';
                            setDragOver({ id: category.id, edge });
                        }}
                        onDragLeave={() => setDragOver((current) => current?.id === category.id ? null : current)}
                        onDrop={(event) => {
                            event.preventDefault();
                            const sourceId = Number(event.dataTransfer.getData('text/plain')) || draggedId;
                            const edge = dragOver?.id === category.id ? dragOver.edge : 'top';
                            if (sourceId !== null) void move(sourceId, category.id, edge);
                            setDraggedId(null);
                            setDragOver(null);
                        }}
                        onDragEnd={() => { setDraggedId(null); setDragOver(null); }}
                    >
                        <Group gap="sm" wrap="nowrap">
                            <ActionIcon
                                draggable={!busy}
                                icon="dragVertical"
                                iconProps={{ size: 'md' }}
                                onDragStart={(event) => {
                                    setDraggedId(category.id);
                                    event.dataTransfer.effectAllowed = 'move';
                                    event.dataTransfer.setData('text/plain', String(category.id));
                                }}
                                size="xs"
                                style={{ cursor: busy ? 'default' : 'grab' }}
                                variant="default"
                            />
                            <Checkbox
                                checked={!disabledCategoryIds.includes(category.id)}
                                disabled={busy}
                                label={category.name}
                                onChange={(event) => {
                                    const enabled = event.currentTarget.checked;
                                    setDisabledCategoryIds((current) => enabled
                                        ? current.filter((id) => id !== category.id)
                                        : current.includes(category.id) ? current : [...current, category.id]);
                                }}
                                size="sm"
                            />
                        </Group>
                        <Group gap="xs" wrap="nowrap">
                            <ActionIconGroup className={tableConfigStyles.group}>
                                <ActionIcon disabled={index === 0 || busy} icon="arrowUp" iconProps={{ size: 'md' }} onClick={() => void move(category.id, items[index - 1].id, 'top')} size="xs" tooltip={{ label: 'Вверх' }} variant="subtle" />
                                <ActionIcon disabled={index === items.length - 1 || busy} icon="arrowDown" iconProps={{ size: 'md' }} onClick={() => void move(category.id, items[index + 1].id, 'bottom')} size="xs" tooltip={{ label: 'Вниз' }} variant="subtle" />
                            </ActionIconGroup>
                            <ActionIcon
                                color="red"
                                disabled={busy}
                                icon="delete"
                                iconProps={{ size: 'md' }}
                                onClick={async () => {
                                    if (busy) return;
                                    setBusy(true);
                                    try {
                                        await onDelete(category.id);
                                        setItems((current) => current.filter((entry) => entry.id !== category.id));
                                        setDisabledCategoryIds((current) => current.filter((id) => id !== category.id));
                                    } catch (error) {
                                        toast.error({ message: error instanceof Error ? error.message : 'Не удалось удалить категорию' });
                                    } finally {
                                        setBusy(false);
                                    }
                                }}
                                size="xs"
                                tooltip={{ label: 'Удалить категорию' }}
                                variant="subtle"
                            />
                        </Group>
                    </div>
                ))}
                {!items.length && <Text isMuted size="sm">Категорий пока нет.</Text>}
            </Stack>
        </Stack>
    );
};

const YoutubeGroupingSettingsForm = ({
    initialCategories,
    isGrouped,
    onGroupingChange,
    onCreate,
    onDelete,
    onReorder,
}: {
    initialCategories: YoutubeCategory[];
    isGrouped: boolean;
    onGroupingChange: (value: boolean) => void;
    onCreate: (name: string) => Promise<YoutubeCategory>;
    onDelete: (id: number) => Promise<void>;
    onReorder: (ids: number[]) => Promise<YoutubeCategory[]>;
}) => {
    const [items, setItems] = useState(initialCategories);
    const [name, setName] = useState('');
    const [busy, setBusy] = useState(false);
    const [draggedId, setDraggedId] = useState<number | null>(null);
    const move = async (fromId: number, toId: number) => {
        if (fromId === toId || busy) return;
        const from = items.findIndex((item) => item.id === fromId);
        const to = items.findIndex((item) => item.id === toId);
        if (from < 0 || to < 0) return;
        const next = [...items];
        const [moved] = next.splice(from, 1);
        next.splice(to, 0, moved);
        setItems(next);
        try {
            setBusy(true);
            const saved = await onReorder(next.map((item) => item.id));
            setItems(saved);
        } catch (error) {
            setItems(items);
            toast.error({ message: error instanceof Error ? error.message : 'Не удалось изменить порядок категорий' });
        } finally {
            setBusy(false);
        }
    };

    return (
        <Stack gap="md">
            <label style={{ display: 'flex', alignItems: 'center', gap: '.6rem' }}>
                <input checked={isGrouped} onChange={(event) => onGroupingChange(event.currentTarget.checked)} type="checkbox" />
                Группировать каналы по категориям в списке и боковой панели
            </label>
            <form onSubmit={async (event) => {
                event.preventDefault();
                const trimmed = name.trim();
                if (!trimmed || busy) return;
                setBusy(true);
                try {
                    const created = await onCreate(trimmed);
                    setItems((current) => [...current, created].sort((a, b) => a.sort_order - b.sort_order));
                    setName('');
                } catch (error) {
                    toast.error({ message: error instanceof Error ? error.message : 'Не удалось создать категорию' });
                } finally { setBusy(false); }
            }}>
                <Group align="end" gap="sm" wrap="nowrap">
                    <div style={{ flex: 1, minWidth: 0 }}><TextInput label="Новая категория" maxLength={80} onChange={(event) => setName(event.currentTarget.value)} placeholder="Например, Nightcore" value={name} /></div>
                    <ModalButton disabled={!name.trim() || busy} loading={busy} type="submit">Добавить</ModalButton>
                </Group>
            </form>
            <Text isMuted size="sm">Перетащи категории, чтобы изменить порядок. Удаление категории не удаляет каналы: они останутся без категории.</Text>
            <Stack gap="xs">
                {items.map((category, index) => (
                    <div
                        draggable={!busy}
                        key={category.id}
                        onDragEnd={() => setDraggedId(null)}
                        onDragOver={(event) => event.preventDefault()}
                        onDragStart={(event) => { setDraggedId(category.id); event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', String(category.id)); }}
                        onDrop={(event) => { event.preventDefault(); const sourceId = Number(event.dataTransfer.getData('text/plain')) || draggedId; if (sourceId) void move(sourceId, category.id); setDraggedId(null); }}
                        style={{ display: 'flex', alignItems: 'center', gap: '.6rem', padding: '.6rem .7rem', border: '1px solid var(--theme-colors-border)', borderRadius: 'var(--theme-radius-md)', background: draggedId === category.id ? 'var(--theme-colors-surface)' : 'transparent', opacity: busy ? .65 : 1, cursor: busy ? 'default' : 'grab' }}
                    >
                        <span aria-hidden="true" style={{ opacity: .7, userSelect: 'none' }}>⠿</span>
                        <Text style={{ flex: 1, minWidth: 0 }} truncate>{category.name}</Text>
                        <button aria-label={`Переместить ${category.name} вверх`} disabled={index === 0 || busy} onClick={() => void move(category.id, items[index - 1].id)} type="button">↑</button>
                        <button aria-label={`Переместить ${category.name} вниз`} disabled={index === items.length - 1 || busy} onClick={() => void move(category.id, items[index + 1].id)} type="button">↓</button>
                        <button disabled={busy} onClick={async () => {
                            if (busy) return;
                            setBusy(true);
                            try { await onDelete(category.id); setItems((current) => current.filter((entry) => entry.id !== category.id)); }
                            catch (error) { toast.error({ message: error instanceof Error ? error.message : 'Не удалось удалить категорию' }); }
                            finally { setBusy(false); }
                        }} type="button">Удалить</button>
                    </div>
                ))}
                {!items.length && <Text isMuted size="sm">Категорий пока нет.</Text>}
            </Stack>
            <Group justify="flex-end">
                <ModalButton onClick={() => closeAllModals()} type="button">Готово</ModalButton>
            </Group>
        </Stack>
    );
};

export const openYoutubeGroupingSettingsModal = (
    categories: YoutubeCategory[],
    isGrouped: boolean,
    onGroupingChange: (value: boolean) => void,
    onCreate: (name: string) => Promise<YoutubeCategory>,
    onDelete: (id: number) => Promise<void>,
    onReorder: (ids: number[]) => Promise<YoutubeCategory[]>,
) => openModal({
    children: <YoutubeGroupingSettingsForm initialCategories={categories} isGrouped={isGrouped} onCreate={onCreate} onDelete={onDelete} onGroupingChange={onGroupingChange} onReorder={onReorder} />,
    size: 'md',
    title: 'Настройки группировки YouTube',
});
