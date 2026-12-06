import { useState } from 'react';

import { closeAllModals, openModal } from '/@/shared/components/modal/modal';
import { ModalButton } from '/@/shared/components/modal/model-shared';
import { TextInput } from '/@/shared/components/text-input/text-input';
import { Stack } from '/@/shared/components/stack/stack';
import { Group } from '/@/shared/components/group/group';
import { Text } from '/@/shared/components/text/text';
import { toast } from '/@/shared/components/toast/toast';
import { YoutubeCategory } from '/@/renderer/features/youtube/hooks/use-youtube-categories';

const CreateCategoryForm = ({ onCreate }: { onCreate: (name: string) => Promise<void> }) => {
    const [name, setName] = useState('');
    const [saving, setSaving] = useState(false);

    return (
        <form onSubmit={async (event) => {
            event.preventDefault();
            if (!name.trim() || saving) return;
            setSaving(true);
            try {
                await onCreate(name.trim());
                closeAllModals();
            } catch (error) {
                toast.error({ message: error instanceof Error ? error.message : 'Не удалось создать категорию' });
            } finally {
                setSaving(false);
            }
        }}>
            <Stack>
                <TextInput autoFocus label="Название категории" maxLength={80} onChange={(event) => setName(event.currentTarget.value)} placeholder="Например, Nightcore" value={name} />
                <Group justify="flex-end">
                    <ModalButton onClick={() => closeAllModals()} type="button" variant="subtle">Отмена</ModalButton>
                    <ModalButton disabled={!name.trim() || saving} loading={saving} type="submit">Создать</ModalButton>
                </Group>
            </Stack>
        </form>
    );
};

const DeleteCategoryForm = ({ categories, onDelete }: { categories: YoutubeCategory[]; onDelete: (id: number) => Promise<void> }) => {
    const [categoryId, setCategoryId] = useState(String(categories[0]?.id ?? ''));
    const [deleting, setDeleting] = useState(false);
    const selected = categories.find((category) => String(category.id) === categoryId);

    return (
        <Stack>
            <label style={{ display: 'grid', gap: 6 }}>
                <Text size="sm">Категория</Text>
                <select onChange={(event) => setCategoryId(event.currentTarget.value)} style={{ background: 'var(--theme-colors-surface)', border: '1px solid var(--theme-colors-border)', borderRadius: 'var(--theme-radius-md)', color: 'var(--theme-colors-text)', padding: '9px 10px' }} value={categoryId}>
                    {categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}
                </select>
            </label>
            <Text isMuted size="sm">Каналы из категории не удаляются. После удаления категории они останутся в общем списке без категории.</Text>
            <Group justify="flex-end">
                <ModalButton onClick={() => closeAllModals()} type="button" variant="subtle">Отмена</ModalButton>
                <ModalButton color="red" disabled={!selected || deleting} loading={deleting} onClick={async () => {
                    if (!selected || deleting) return;
                    setDeleting(true);
                    try {
                        await onDelete(selected.id);
                        closeAllModals();
                    } catch (error) {
                        toast.error({ message: error instanceof Error ? error.message : 'Не удалось удалить категорию' });
                    } finally {
                        setDeleting(false);
                    }
                }}>Удалить</ModalButton>
            </Group>
        </Stack>
    );
};

export const openCreateYoutubeCategoryModal = (onCreate: (name: string) => Promise<void>) => {
    openModal({ children: <CreateCategoryForm onCreate={onCreate} />, size: 'sm', title: 'Создать категорию YouTube' });
};

export const openDeleteYoutubeCategoryModal = (categories: YoutubeCategory[], onDelete: (id: number) => Promise<void>) => {
    if (!categories.length) {
        toast.info({ message: 'Нет созданных категорий для удаления.' });
        return;
    }
    openModal({ children: <DeleteCategoryForm categories={categories} onDelete={onDelete} />, size: 'sm', title: 'Удалить категорию YouTube' });
};
