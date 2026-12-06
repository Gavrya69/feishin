import { useState } from 'react';

import { closeAllModals, openModal } from '/@/shared/components/modal/modal';
import { ModalButton } from '/@/shared/components/modal/model-shared';
import { TextInput } from '/@/shared/components/text-input/text-input';
import { Stack } from '/@/shared/components/stack/stack';
import { Group } from '/@/shared/components/group/group';
import { Text } from '/@/shared/components/text/text';
import { toast } from '/@/shared/components/toast/toast';
import type { YoutubeCategory } from '/@/renderer/features/youtube/hooks/use-youtube-categories';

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
    const [saving, setSaving] = useState(false);
    const [clearing, setClearing] = useState(false);
    const fields: Array<{ key: 'quick_refresh_limit' | 'import_video_limit' | 'retention_days' | 'prefetch_count' | 'max_cache_gb'; label: string; min: number; max: number }> = [
        { key: 'quick_refresh_limit', label: 'Видео при мелком обновлении', min: 1, max: 10000 },
        { key: 'import_video_limit', label: 'Видео при добавлении (0 = все)', min: 0, max: 10000 },
        { key: 'retention_days', label: 'Срок хранения, дней', min: 1, max: 365 },
        { key: 'prefetch_count', label: 'Предзагрузка следующих элементов', min: 0, max: 10 },
        { key: 'max_cache_gb', label: 'Лимит кэша, ГБ', min: 1, max: 1000 },
    ];

    return (
        <form onSubmit={async (event) => {
            event.preventDefault();
            if (saving) return;
            setSaving(true);
            try {
                await onSave({
                    quick_refresh_limit: Math.max(1, Math.min(10000, Math.round(draft.quick_refresh_limit || 1))),
                    import_video_limit: Math.max(0, Math.min(10000, Math.round(draft.import_video_limit || 0))),
                    retention_days: Math.max(1, Math.min(365, Math.round(draft.retention_days || 1))),
                    prefetch_count: Math.max(0, Math.min(10, Math.round(draft.prefetch_count || 0))),
                    max_cache_gb: Math.max(1, Math.min(1000, Math.round(draft.max_cache_gb || 1))),
                    show_cache_notifications: draft.show_cache_notifications,
                });
                closeAllModals();
                toast.success({ message: 'Настройки кэша сохранены.' });
            } catch (error) {
                toast.error({ message: error instanceof Error ? error.message : 'Не удалось сохранить настройки кэша' });
            } finally {
                setSaving(false);
            }
        }}>
            <Stack gap="md">
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '1rem' }}>
                    {fields.map((field) => (
                        <label key={field.key} style={{ display: 'grid', gap: '.4rem', minWidth: 0, fontSize: '.875rem', color: 'var(--theme-colors-text-secondary)' }}>
                            {field.label}
                            <input max={field.max} min={field.min} onChange={(event) => setDraft((current) => ({ ...current, [field.key]: Number(event.currentTarget.value) }))} style={inputStyle} type="number" value={draft[field.key]} />
                        </label>
                    ))}
                </div>
                <label style={{ display: 'flex', alignItems: 'center', gap: '.6rem' }}>
                    <input checked={draft.show_cache_notifications} onChange={(event) => setDraft((current) => ({ ...current, show_cache_notifications: event.currentTarget.checked }))} type="checkbox" />
                    Показывать уведомления о кэшировании аудио
                </label>
                <Text isMuted size="sm">Папка кэша: <code>{settings.cache_dir}</code></Text>
                <Text isMuted size="sm">Занято: {((cacheInfo?.used_bytes || 0) / 1024 / 1024 / 1024).toFixed(2)} / {draft.max_cache_gb} ГБ. Кэш не подключается к Navidrome.</Text>
                <Text isMuted size="sm">Короткое обновление проверяет последние N видео; полное — все публикации канала. При первом подключении собираются все видео, если не задан отдельный лимит импорта.</Text>
                <Group justify="space-between" wrap="wrap">
                    <ModalButton color="red" disabled={clearing} loading={clearing} onClick={async () => {
                        setClearing(true);
                        try { await onClear(); }
                        catch (error) { toast.error({ message: error instanceof Error ? error.message : 'Не удалось очистить кэш' }); }
                        finally { setClearing(false); }
                    }} type="button" variant="subtle">Очистить кэш</ModalButton>
                    <Group justify="flex-end">
                        <ModalButton onClick={() => closeAllModals()} type="button" variant="subtle">Отмена</ModalButton>
                        <ModalButton loading={saving} type="submit">Сохранить</ModalButton>
                    </Group>
                </Group>
            </Stack>
        </form>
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
