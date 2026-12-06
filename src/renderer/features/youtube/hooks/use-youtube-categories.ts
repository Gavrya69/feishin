import { useCallback, useEffect, useState } from 'react';

const API = 'http://127.0.0.1:8765/public/youtube';
export const YOUTUBE_CATEGORIES_CHANGED_EVENT = 'youtube:categories-changed';
export const YOUTUBE_GROUP_BY_CATEGORY_KEY = 'youtube_group_by_category';
export const YOUTUBE_DISABLED_CATEGORY_IDS_KEY = 'youtube_disabled_category_ids';

export type YoutubeCategory = {
    id: number;
    name: string;
    sort_order: number;
    created_at?: string;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await fetch(`${API}${path}`, {
        ...init,
        headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Bridge вернул HTTP ${response.status}`);
    return body as T;
}

export const notifyYoutubeCategoriesChanged = () => {
    window.dispatchEvent(new CustomEvent(YOUTUBE_CATEGORIES_CHANGED_EVENT));
    window.dispatchEvent(new CustomEvent('youtube:subscriptions-changed', { detail: { source: 'category' } }));
};

export const useYoutubeCategories = () => {
    const [categories, setCategories] = useState<YoutubeCategory[]>([]);

    const reload = useCallback(async () => {
        const result = await request<{ categories: YoutubeCategory[] }>('/categories');
        setCategories(result.categories);
        return result.categories;
    }, []);

    useEffect(() => {
        const load = () => void reload().catch(() => undefined);
        void reload().catch(() => undefined);
        window.addEventListener(YOUTUBE_CATEGORIES_CHANGED_EVENT, load);
        return () => window.removeEventListener(YOUTUBE_CATEGORIES_CHANGED_EVENT, load);
    }, [reload]);

    const createCategory = useCallback(async (name: string) => {
        const result = await request<{ category: YoutubeCategory }>('/categories', {
            method: 'POST',
            body: JSON.stringify({ name }),
        });
        await reload();
        notifyYoutubeCategoriesChanged();
        return result.category;
    }, [reload]);

    const deleteCategory = useCallback(async (categoryId: number) => {
        await request(`/categories/${categoryId}`, { method: 'DELETE' });
        await reload();
        notifyYoutubeCategoriesChanged();
    }, [reload]);

    const reorderCategories = useCallback(async (categoryIds: number[]) => {
        const result = await request<{ categories: YoutubeCategory[] }>('/categories/order', {
            method: 'PUT',
            body: JSON.stringify({ category_ids: categoryIds }),
        });
        setCategories(result.categories);
        notifyYoutubeCategoriesChanged();
        return result.categories;
    }, []);

    const assignCategory = useCallback(async (subscriptionId: number, categoryId: number | null) => {
        await request(`/subscriptions/${subscriptionId}/category`, {
            method: 'PUT',
            body: JSON.stringify({ category_id: categoryId }),
        });
        window.dispatchEvent(new CustomEvent('youtube:subscriptions-changed', { detail: { source: 'category' } }));
    }, []);

    return { assignCategory, categories, createCategory, deleteCategory, reorderCategories, reload };
};
