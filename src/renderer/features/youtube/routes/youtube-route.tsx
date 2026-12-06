import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'motion/react';
import { generatePath, Link, useNavigate, useParams } from 'react-router';

import styles from './youtube-route.module.css';

import { ItemControls } from '/@/renderer/components/item-list/types';
import {
    YOUTUBE_CHANNEL_TABLE_COLUMNS,
    YOUTUBE_SONG_TABLE_COLUMNS,
} from '/@/renderer/components/item-list/item-table-list/default-columns';
import { eventEmitter } from '/@/renderer/events/event-emitter';
import { ListContext } from '/@/renderer/context/list-context';
import { AnimatedPage } from '/@/renderer/features/shared/components/animated-page';
import { FilterBar } from '/@/renderer/features/shared/components/filter-bar';
import { LibraryHeader, LibraryHeaderMenu } from '/@/renderer/features/shared/components/library-header';
import { LibraryHeaderBar } from '/@/renderer/features/shared/components/library-header-bar';
import { PageHeader } from '/@/renderer/components/page-header/page-header';
import { ListConfigMenu, SONG_DISPLAY_TYPES } from '/@/renderer/features/shared/components/list-config-menu';
import { ListDisplayTypeToggleButton } from '/@/renderer/features/shared/components/list-display-type-toggle-button';
import { YoutubeRefreshButton } from '/@/renderer/features/youtube/components/youtube-refresh-button';
import { ListSearchInput } from '/@/renderer/features/shared/components/list-search-input';
import { CLIENT_SIDE_SONG_FILTERS, ListSortByDropdownControlled } from '/@/renderer/features/shared/components/list-sort-by-dropdown';
import { ListSortOrderToggleButton } from '/@/renderer/features/shared/components/list-sort-order-toggle-button';
import { MoreButton } from '/@/renderer/features/shared/components/more-button';
import { usePlayer } from '/@/renderer/features/player/context/player-context';
import { searchLibraryItems } from '/@/renderer/features/shared/utils';
import { useSearchTermFilter } from '/@/renderer/features/shared/hooks/use-search-term-filter';
import { useSortByFilter } from '/@/renderer/features/shared/hooks/use-sort-by-filter';
import { useSortOrderFilter } from '/@/renderer/features/shared/hooks/use-sort-order-filter';
import { YoutubeVideoContextMenu, YoutubeChannelContextMenu, YoutubeChannelAction, YoutubeVideoAction } from '/@/renderer/features/youtube/youtube-context-menus';
import { YoutubeTableActionsProvider } from '/@/renderer/features/youtube/youtube-table-context';
import { YoutubeChannelList } from '/@/renderer/features/youtube/youtube-channel-list';
import { YoutubeVideoList, youtubeSongForVideo } from '/@/renderer/features/youtube/youtube-video-list';
import { YoutubeInfoModal } from '/@/renderer/features/youtube/youtube-info-modal';
import { startYoutubeRefreshToast } from '/@/renderer/features/youtube/api/youtube-refresh-progress';
import { useYoutubeCategories, YOUTUBE_DISABLED_CATEGORY_IDS_KEY, YOUTUBE_GROUP_BY_CATEGORY_KEY } from '/@/renderer/features/youtube/hooks/use-youtube-categories';
import { openYoutubeCacheSettingsModal, YoutubeGroupingConfigPanel } from '/@/renderer/features/youtube/components/youtube-settings-modals';
import type { YoutubeCacheInfo, YoutubeCacheSettings } from '/@/renderer/features/youtube/components/youtube-settings-modals';
import {
    YoutubeChannelListItem,
    YoutubeSong,
    YoutubeSubscription,
    YoutubeVideoData,
    youtubeChannelToListItem,
} from '/@/renderer/features/youtube/youtube-types';

import { useLocalStorage } from '/@/shared/hooks/use-local-storage';
import { useElementSize } from '/@/shared/hooks/use-element-size';
import { useListSettings } from '/@/renderer/store/settings.store';
import { closeAllModals as closeSharedModals, openModal } from '/@/shared/components/modal/modal';
import { ModalButton } from '/@/shared/components/modal/model-shared';
import { TextInput } from '/@/shared/components/text-input/text-input';
import { LibraryItem, PlaylistListSort, SongListSort, SortOrder, Song } from '/@/shared/types/domain-types';
import { AppRoute } from '/@/renderer/router/routes';
import { ItemListKey, ListDisplayType, Play } from '/@/shared/types/types';
import { ActionIcon } from '/@/shared/components/action-icon/action-icon';
import { Button } from '/@/shared/components/button/button';
import { Divider } from '/@/shared/components/divider/divider';
import { Group } from '/@/shared/components/group/group';
import { Icon } from '/@/shared/components/icon/icon';
import { Stack } from '/@/shared/components/stack/stack';
import { Text } from '/@/shared/components/text/text';
import { Tooltip } from '/@/shared/components/tooltip/tooltip';
import { toast } from '/@/shared/components/toast/toast';
import { watchYouTubeCache } from '/@/renderer/features/youtube/api/youtube-audio';
import { FileButton } from '/@/shared/components/file-button/file-button';

const API = 'http://127.0.0.1:8765/public/youtube';
const BRIDGE_SERVER_ID = 'youtube-bridge';
const notifyYoutubeSubscriptionsChanged = () => {
    window.dispatchEvent(new CustomEvent('youtube:subscriptions-changed', { detail: { source: 'route' } }));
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

const VIDEO_PAGE_SIZE = 2000;

async function fetchYoutubeVideos(subscriptionId: number | null, limit = VIDEO_PAGE_SIZE, offset = 0) {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (subscriptionId !== null) params.set('subscription_id', String(subscriptionId));
    return request<{ items: YoutubeVideoData[] }>(`/videos?${params.toString()}`);
}

function youtubeChannelUrl(subscription: YoutubeSubscription) {
    return subscription.external_id.startsWith('UC')
        ? `https://www.youtube.com/channel/${subscription.external_id}`
        : `https://www.youtube.com/${subscription.external_id.replace(/^\//, '')}`;
}

function youtubeChannelSortValue(item: YoutubeChannelListItem, sortBy: string): string | number {
    switch (sortBy) {
        case 'subscribers': return item.youtubeSubscription?.subscriber_count ?? -1;
        case PlaylistListSort.SONG_COUNT: return item.youtubeSubscription?.public_video_count ?? -1;
        case 'channelViews': return item.youtubeSubscription?.channel_view_count ?? -1;
        case 'createdAt': return item.youtubeSubscription?.channel_created_at ?? '';
        case 'lastVideo': return item.youtubeSubscription?.last_video_published_at ?? '';
        case PlaylistListSort.DURATION: return item.youtubeSubscription?.known_duration_seconds ?? 0;
        case PlaylistListSort.UPDATED_AT: return item.youtubeLastCheckedAt ?? '';
        case PlaylistListSort.OWNER: return item.owner ?? '';
        case PlaylistListSort.PUBLIC: return item.public ? 1 : 0;
        case PlaylistListSort.NAME:
        default: return item.name;
    }
}

function sortYoutubeChannels(
    items: YoutubeChannelListItem[],
    sortBy: string,
    sortOrder: SortOrder | null | undefined,
) {
    const direction = sortOrder === SortOrder.DESC ? -1 : 1;
    return [...items].sort((a, b) => {
        if (a.youtubeAllVideos || b.youtubeAllVideos) {
            return a.youtubeAllVideos ? (b.youtubeAllVideos ? 0 : -1) : 1;
        }
        const left = youtubeChannelSortValue(a, sortBy);
        const right = youtubeChannelSortValue(b, sortBy);
        const result = typeof left === 'number' && typeof right === 'number'
            ? left - right
            : String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: 'base' });
        return result * direction;
    });
}

const YOUTUBE_CHANNEL_SORT_FILTERS = [
    { defaultOrder: SortOrder.ASC, name: 'Name', value: PlaylistListSort.NAME },
    { defaultOrder: SortOrder.DESC, name: 'Subscribes', value: 'subscribers' },
    { defaultOrder: SortOrder.DESC, name: 'Video', value: PlaylistListSort.SONG_COUNT },
    { defaultOrder: SortOrder.DESC, name: 'Channel views', value: 'channelViews' },
    { defaultOrder: SortOrder.DESC, name: 'Created', value: 'createdAt' },
    { defaultOrder: SortOrder.DESC, name: 'Last video', value: 'lastVideo' },
    { defaultOrder: SortOrder.DESC, name: 'Duration', value: PlaylistListSort.DURATION },
    { defaultOrder: SortOrder.DESC, name: 'Last refreshed', value: PlaylistListSort.UPDATED_AT },
];

const YOUTUBE_SORT_LABELS: Record<string, string> = {
    id: 'ID', album: 'Album', albumArtist: 'Album Artist', artist: 'Artist', bpm: 'BPM',
    channels: 'Channels', comment: 'Note', duration: 'Duration', favorited: 'Favorite',
    genre: 'Genre', name: 'Title', random: 'Random', sortName: 'Sort Name',
    playCount: 'Play Count', rating: 'Rating', recentlyPlayed: 'Last Played',
    recentlyAdded: 'Date Added', releaseDate: 'Date', releaseYear: 'Release Year', year: 'Year',
};

const YOUTUBE_VIDEO_SORT_FILTERS = [
    ...CLIENT_SIDE_SONG_FILTERS.map((filter) => ({
        ...filter,
        name: YOUTUBE_SORT_LABELS[String(filter.value)] || String(filter.value),
    })),
    { defaultOrder: SortOrder.DESC, name: 'Date', value: SongListSort.RELEASE_DATE },
    { defaultOrder: SortOrder.DESC, name: 'Views', value: 'youtubeViews' },
    { defaultOrder: SortOrder.DESC, name: 'Listened', value: 'youtubeWatched' },
    { defaultOrder: SortOrder.DESC, name: 'Stopped at', value: 'youtubeResume' },
    { defaultOrder: SortOrder.DESC, name: 'Cache', value: 'youtubeCache' },
    { defaultOrder: SortOrder.DESC, name: 'Bit depth', value: 'youtubeBitDepth' },
    { defaultOrder: SortOrder.DESC, name: 'Bitrate', value: 'youtubeBitRate' },
    { defaultOrder: SortOrder.ASC, name: 'Codec', value: 'youtubeCodec' },
    { defaultOrder: SortOrder.DESC, name: 'Sample rate', value: 'youtubeSampleRate' },
    { defaultOrder: SortOrder.DESC, name: 'Channels', value: 'youtubeChannels' },
    { defaultOrder: SortOrder.DESC, name: 'Size', value: 'youtubeSize' },
    { defaultOrder: SortOrder.ASC, name: 'Path', value: 'youtubePath' },
    { defaultOrder: SortOrder.ASC, name: 'URL', value: 'youtubeUrl' },
];

function sortYoutubeVideos(items: YoutubeSong[], sortBy: string, sortOrder: SortOrder | null | undefined): YoutubeSong[] {
    const direction = sortOrder === SortOrder.ASC ? 1 : -1;
    const value = (song: YoutubeSong): string | number => {
        const video = song.youtubeData;
        switch (sortBy) {
            case SongListSort.ID: return video.id;
            case SongListSort.NAME: case SongListSort.SORT_NAME: return video.title.toLocaleLowerCase();
            case SongListSort.ARTIST: case SongListSort.ALBUM: case SongListSort.ALBUM_ARTIST: return (video.channel_title || '').toLocaleLowerCase();
            case SongListSort.DURATION: return video.duration_seconds ?? -1;
            case SongListSort.RELEASE_DATE: return video.published_at || '';
            case SongListSort.RELEASE_YEAR: case SongListSort.YEAR: return video.published_at ? Number(video.published_at.slice(0, 4)) : -1;
            case SongListSort.BPM: return video.bpm ?? -1;
            case SongListSort.CHANNELS: return video.audio_channels ?? -1;
            case SongListSort.COMMENT: return (video.description || '').toLocaleLowerCase();
            case SongListSort.GENRE: return (video.categories || video.tags || []).join(', ').toLocaleLowerCase();
            case SongListSort.PLAY_COUNT: return video.play_count ?? 0;
            case SongListSort.RATING: return video.rating ?? 0;
            case SongListSort.FAVORITED: return video.favorite ? 1 : 0;
            case SongListSort.RECENTLY_PLAYED: return video.last_played_at || '';
            case SongListSort.RECENTLY_ADDED: return video.date_added || '';
            case 'youtubeViews': return video.view_count ?? -1;
            case 'youtubeWatched': return video.watched ? 1 : 0;
            case 'youtubeResume': return video.resume_seconds ?? 0;
            case 'youtubeCache': return video.cache.cached ? 1 : 0;
            case 'youtubeBitDepth': return video.audio_bit_depth ?? -1;
            case 'youtubeBitRate': return video.audio_bitrate ?? -1;
            case 'youtubeCodec': return (video.audio_codec || '').toLocaleLowerCase();
            case 'youtubeSampleRate': return video.sample_rate ?? -1;
            case 'youtubeChannels': return video.audio_channels ?? -1;
            case 'youtubeSize': return video.cache.cached ? video.cache.file_size ?? 0 : -1;
            case 'youtubePath': return video.cache.path || '';
            case 'youtubeUrl': return video.url;
            default: return video.date_added || '';
        }
    };
    return [...items].sort((a, b) => {
        const left = value(a); const right = value(b);
        const result = typeof left === 'number' && typeof right === 'number'
            ? left - right
            : String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: 'base' });
        return result * direction;
    });
}


const YoutubeChannelForm = ({
    onCancel,
    onSubmit,
}: {
    onCancel: () => void;
    onSubmit: (url: string, onProgress?: (message: string) => void) => Promise<boolean | string>;
}) => {
    const [url, setUrl] = useState('');
    const [submitting, setSubmitting] = useState(false);
    const [progress, setProgress] = useState('');
    const [formError, setFormError] = useState('');

    return (
        <form onSubmit={async (event) => {
            event.preventDefault();
            if (!url.trim()) return;
            setSubmitting(true);
            setProgress('Ищу канал и подключаюсь к YouTube Data API…');
            setFormError('');
            try {
                const result = await onSubmit(url.trim(), setProgress);
                if (result === true) onCancel();
                else if (typeof result === 'string') setFormError(result);
                else setFormError('Не удалось подключить канал. Проверь ссылку и доступность YouTube.');
            } finally {
                setSubmitting(false);
            }
        }}>
            <Stack>
                <TextInput
                    autoFocus
                    label="Ссылка на канал YouTube или @handle"
                    onChange={(event) => setUrl(event.currentTarget.value)}
                    placeholder="https://www.youtube.com/@channel"
                    required
                    value={url}
                />
                {submitting && <Text size="sm">{progress || 'Ищу канал и подключаюсь к YouTube Data API…'}</Text>}
                {formError && <Text c="red" size="sm">{formError}</Text>}
                <Group justify="flex-end">
                    <ModalButton onClick={onCancel} type="button" variant="subtle">Отмена</ModalButton>
                    <ModalButton disabled={!url.trim() || submitting} loading={submitting} type="submit">
                        Подключить канал
                    </ModalButton>
                </Group>
            </Stack>
        </form>
    );
};

const YouTubeRoute = () => {
    const { subscriptionId: routeSubscriptionId } = useParams();
    const navigate = useNavigate();
    const player = usePlayer();
    const [subscriptions, setSubscriptions] = useState<YoutubeSubscription[]>([]);
    const { assignCategory, categories, createCategory, deleteCategory, reorderCategories } = useYoutubeCategories();
    const [groupByCategory, setGroupByCategory] = useLocalStorage<boolean>({ defaultValue: false, key: YOUTUBE_GROUP_BY_CATEGORY_KEY });
    const [disabledCategoryIds] = useLocalStorage<number[]>({ defaultValue: [], key: YOUTUBE_DISABLED_CATEGORY_IDS_KEY });
    const [videos, setVideos] = useState<YoutubeVideoData[]>([]);
    const [hasMoreVideos, setHasMoreVideos] = useState(false);
    const [loadingMoreVideos, setLoadingMoreVideos] = useState(false);
    const videoOffsetRef = useRef(0);
    const videoScopeRef = useRef<string | null>(null);
    const activeVideoScopeRef = useRef(routeSubscriptionId ?? 'root');
    activeVideoScopeRef.current = routeSubscriptionId ?? 'root';
    const [allVideosCover, setAllVideosCover] = useState<string | null>(null);
    const [allVideosRandomCover, setAllVideosRandomCover] = useState<string | null>(null);
    const [cacheSettings, setCacheSettings] = useState<YoutubeCacheSettings | null>(null);
    const cacheSettingsRef = useRef<YoutubeCacheSettings | null>(null);
    const cacheSaveQueueRef = useRef<Promise<void>>(Promise.resolve());
    const activeAddOperationRef = useRef<{ cancelRequested: boolean; subscriptionId?: number; created: boolean } | null>(null);
    const [cacheInfo, setCacheInfo] = useState<YoutubeCacheInfo | null>(null);
    const [collapsedChannelGroups, setCollapsedChannelGroups] = useState<Set<string>>(() => new Set());
    const { ref: categoryGroupsRef, width: categoryGroupsWidth } = useElementSize();
    const channelListSettings = useListSettings(ItemListKey.YOUTUBE_CHANNEL);
    const [headerCollapsed, setHeaderCollapsed] = useLocalStorage<boolean>({ defaultValue: false, key: 'playlist-header-collapsed' });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const { searchTerm } = useSearchTermFilter('');
    const { sortBy: channelSortBy, setSortBy: setChannelSortBy } = useSortByFilter<string>(PlaylistListSort.NAME, ItemListKey.YOUTUBE_CHANNEL);
    const { sortOrder: channelSortOrder } = useSortOrderFilter(SortOrder.ASC, ItemListKey.YOUTUBE_CHANNEL);
    const { sortBy: songSortBy, setSortBy: setSongSortBy } = useSortByFilter<string>(SongListSort.RECENTLY_ADDED, ItemListKey.YOUTUBE_SONG);
    const { sortOrder: songSortOrder } = useSortOrderFilter(SortOrder.DESC, ItemListKey.YOUTUBE_SONG);

    const isDetailRoute = routeSubscriptionId !== undefined;
    const isAllVideosRoute = routeSubscriptionId === 'all';
    const parsedSubscriptionId = routeSubscriptionId && !isAllVideosRoute ? Number(routeSubscriptionId) : null;
    const selectedSubscriptionId = parsedSubscriptionId !== null && Number.isInteger(parsedSubscriptionId)
        ? parsedSubscriptionId
        : null;
    const selectedSubscription = useMemo(
        () => subscriptions.find((item) => item.id === selectedSubscriptionId),
        [subscriptions, selectedSubscriptionId],
    );
    const detailRouteInvalid = isDetailRoute && !isAllVideosRoute && selectedSubscriptionId === null;

    const loadSubscriptions = useCallback(async () => {
        const result = await request<{ subscriptions: YoutubeSubscription[] }>('/subscriptions');
        setSubscriptions(result.subscriptions);
    }, []);

    const loadAllVideosCover = useCallback(async () => {
        const result = await request<{ url: string | null }>('/all-cover');
        setAllVideosCover(result.url);
    }, []);

    const uploadChannelCover = useCallback(async (file: File) => {
        if (!selectedSubscription && !isAllVideosRoute) return;
        if (!['image/jpeg', 'image/png', 'image/webp', 'image/gif'].includes(file.type)) {
            toast.error({ message: 'Поддерживаются JPEG, PNG, WebP и GIF.' });
            return;
        }
        const path = isAllVideosRoute ? '/all-cover' : `/subscriptions/${selectedSubscription!.id}/cover`;
        const response = await fetch(`${API}${path}`, {
            method: 'PUT',
            headers: { 'Content-Type': file.type },
            body: file,
        });
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.detail || 'Не удалось загрузить обложку');
        if (isAllVideosRoute) await loadAllVideosCover();
        else await loadSubscriptions();
        notifyYoutubeSubscriptionsChanged();
        toast.success({ message: 'Обложка обновлена.' });
    }, [isAllVideosRoute, loadAllVideosCover, loadSubscriptions, selectedSubscription]);

    const resetChannelCover = useCallback(async () => {
        if (!selectedSubscription && !isAllVideosRoute) return;
        const path = isAllVideosRoute ? '/all-cover' : `/subscriptions/${selectedSubscription!.id}/cover`;
        const response = await fetch(`${API}${path}`, { method: 'DELETE' });
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.detail || 'Не удалось сбросить обложку');
        if (isAllVideosRoute) {
            setAllVideosCover(null);
            const thumbnails = videos.map((video) => video.thumbnail).filter((value): value is string => !!value);
            setAllVideosRandomCover(thumbnails.length ? thumbnails[Math.floor(Math.random() * thumbnails.length)] : null);
        } else {
            await loadSubscriptions();
        }
        notifyYoutubeSubscriptionsChanged();
        toast.success({ message: isAllVideosRoute ? 'Выбрана случайная обложка видео.' : 'Возвращена текущая обложка канала.' });
    }, [isAllVideosRoute, loadSubscriptions, selectedSubscription, videos]);

    const loadVideos = useCallback(async () => {
        const scope = routeSubscriptionId ?? 'root';
        if (videoScopeRef.current !== scope) {
            videoScopeRef.current = scope;
            videoOffsetRef.current = 0;
        }
        const previousOffset = videoOffsetRef.current;
        const limit = Math.max(VIDEO_PAGE_SIZE, Math.min(previousOffset || VIDEO_PAGE_SIZE, 2000));
        const result = await fetchYoutubeVideos(selectedSubscriptionId, limit, 0);
        if (activeVideoScopeRef.current !== scope) return;
        setVideos((current) => {
            if (previousOffset <= limit) return result.items;
            const refreshedIds = new Set(result.items.map((video) => video.id));
            return [...result.items, ...current.filter((video) => !refreshedIds.has(video.id))];
        });
        videoOffsetRef.current = Math.max(previousOffset, result.items.length);
        setHasMoreVideos(result.items.length === limit || previousOffset > limit);
        setAllVideosRandomCover((current) => current || result.items.map((video) => video.thumbnail).filter((value): value is string => !!value)[0] || null);
    }, [routeSubscriptionId, selectedSubscriptionId]);

    const loadMoreVideos = useCallback(async () => {
        if (loadingMoreVideos || !hasMoreVideos) return;
        setLoadingMoreVideos(true);
        try {
            const scope = routeSubscriptionId ?? 'root';
            const result = await fetchYoutubeVideos(selectedSubscriptionId, VIDEO_PAGE_SIZE, videoOffsetRef.current);
            if (activeVideoScopeRef.current !== scope) return;
            setVideos((current) => {
                const existing = new Set(current.map((video) => video.id));
                return [...current, ...result.items.filter((video) => !existing.has(video.id))];
            });
            videoOffsetRef.current += result.items.length;
            setHasMoreVideos(result.items.length === VIDEO_PAGE_SIZE);
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось загрузить следующую страницу видео');
            setHasMoreVideos(false);
        } finally {
            setLoadingMoreVideos(false);
        }
    }, [hasMoreVideos, loadingMoreVideos, routeSubscriptionId, selectedSubscriptionId]);

    const loadCacheSettings = useCallback(async () => {
        const [settings, cache] = await Promise.all([
            request<YoutubeCacheSettings>('/cache/settings'),
            request<YoutubeCacheInfo>('/cache'),
        ]);
        cacheSettingsRef.current = settings;
        setCacheSettings(settings);
        setCacheInfo(cache);
        return { settings, cache };
    }, []);

    const reload = useCallback(async () => {
        setError('');
        try {
            const tasks = [loadSubscriptions(), loadVideos(), loadCacheSettings(), loadAllVideosCover()];
            await Promise.all(tasks);
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось подключиться к Bridge');
        }
    }, [loadAllVideosCover, loadCacheSettings, loadSubscriptions, loadVideos]);

    useEffect(() => { void reload(); }, [reload]);
    useEffect(() => {
        const handleSubscriptionsChanged = (event: Event) => {
            if ((event as CustomEvent<{ source?: string }>).detail?.source === 'route') return;
            void reload().catch(() => undefined);
        };
        window.addEventListener('youtube:subscriptions-changed', handleSubscriptionsChanged);
        return () => window.removeEventListener('youtube:subscriptions-changed', handleSubscriptionsChanged);
    }, [reload]);
    useEffect(() => {
        const handleStateUpdate = (event: Event) => {
            const detail = (event as CustomEvent<Partial<YoutubeVideoData> & { id?: string }>).detail;
            if (!detail?.id) return;
            setVideos((items) => items.map((item) => item.id === detail.id ? { ...item, ...detail } : item));
        };
        window.addEventListener('youtube:state-updated', handleStateUpdate);
        return () => window.removeEventListener('youtube:state-updated', handleStateUpdate);
    }, []);
    useEffect(() => {
        const timer = window.setInterval(() => { void loadVideos().catch(() => undefined); }, 8000);
        return () => window.clearInterval(timer);
    }, [loadVideos]);

    const addChannel = useCallback(async (url: string, reportProgress?: (message: string) => void): Promise<boolean | string> => {
        setLoading(true);
        setError('');
        const operation = { cancelRequested: false, created: false, subscriptionId: undefined as number | undefined };
        activeAddOperationRef.current = operation;
        reportProgress?.('Ищу канал и подключаюсь к YouTube Data API…');
        try {
            const result = await request<{ subscription: YoutubeSubscription; already_exists?: boolean }>('/subscriptions', {
                method: 'POST',
                body: JSON.stringify({ url }),
            });
            if (result.already_exists) {
                const message = `Канал «${result.subscription.title}» уже есть в списке подключённых.`;
                reportProgress?.(message);
                return message;
            }
            const subscriptionId = result.subscription.id;
            operation.subscriptionId = subscriptionId;
            operation.created = true;
            if (operation.cancelRequested) {
                await request(`/subscriptions/${subscriptionId}`, { method: 'DELETE' }).catch(() => undefined);
                await loadSubscriptions();
                reportProgress?.('Подключение отменено.');
                return false;
            }
            reportProgress?.('Канал найден. Получаю список публикаций…');
            let polling = true;
            const progressTimer = window.setInterval(() => {
                if (!polling) return;
                void request<{ message?: string; processed?: number; total?: number; done?: boolean }>(`/subscriptions/${subscriptionId}/progress`)
                    .then((progress) => {
                        if (!polling || !progress.message) return;
                        const hasCount = /\d+\s*(?:из|\/)\s*\d+/i.test(progress.message);
                        const count = progress.total && !hasCount ? ` (${progress.processed ?? 0}/${progress.total})` : '';
                        reportProgress?.(`${progress.message}${count}`);
                    })
                    .catch(() => undefined);
            }, 500);
            let refresh: { added: number; updated?: number; shorts_skipped?: number; cancelled?: boolean };
            try {
                refresh = await request<{ added: number; updated?: number; shorts_skipped?: number; cancelled?: boolean }>(`/subscriptions/${subscriptionId}/refresh?all_videos=true`, { method: 'POST' });
            } finally {
                polling = false;
                window.clearInterval(progressTimer);
            }
            if (operation.cancelRequested || refresh.cancelled) {
                await request(`/subscriptions/${subscriptionId}`, { method: 'DELETE' }).catch(() => undefined);
                await Promise.all([loadSubscriptions(), loadVideos()]);
                reportProgress?.('Подключение отменено.');
                return false;
            }
            await Promise.all([loadSubscriptions(), loadCacheSettings()]);
            notifyYoutubeSubscriptionsChanged();
            navigate(generatePath(AppRoute.YOUTUBE_DETAIL, { subscriptionId: String(result.subscription.id) }));
            return true;
        } catch (e) {
            if (operation.cancelRequested) {
                if (operation.created && operation.subscriptionId) {
                    await request(`/subscriptions/${operation.subscriptionId}`, { method: 'DELETE' }).catch(() => undefined);
                    await loadSubscriptions().catch(() => undefined);
                }
                return false;
            }
            const message = e instanceof Error ? e.message : 'Не удалось подключить канал';
            setError(message);
            return message;
        } finally {
            if (activeAddOperationRef.current === operation) activeAddOperationRef.current = null;
            setLoading(false);
        }
    }, [loadCacheSettings, loadSubscriptions, loadVideos, navigate]);

    const cancelAddChannel = useCallback(() => {
        const operation = activeAddOperationRef.current;
        if (operation) {
            operation.cancelRequested = true;
            if (operation.subscriptionId && operation.created) {
                void request(`/subscriptions/${operation.subscriptionId}/cancel`, { method: 'POST' }).catch(() => undefined);
            }
        }
        closeSharedModals();
    }, []);

    const openAddChannelModal = useCallback(() => {
        openModal({
            children: <YoutubeChannelForm onCancel={cancelAddChannel} onSubmit={addChannel} />,
            size: 'sm',
            title: 'Подключить YouTube-канал',
        });
    }, [addChannel, cancelAddChannel]);

    const refreshAllChannels = useCallback(async (full = false) => {
        setLoading(true);
        setError('');
        const progressToast = startYoutubeRefreshToast('/subscriptions/refresh-all/progress', full ? 'Полностью обновляю все YouTube-каналы' : 'Быстро обновляю YouTube-каналы', true);
        try {
            const result = await request<{ checked: number; cancelled?: boolean; results: Array<{ added?: number; updated?: number; error?: string; cancelled?: boolean }> }>(`/subscriptions/refresh-all${full ? '?all_videos=true' : ''}`, { method: 'POST' });
            const added = result.results.reduce((sum, item) => sum + (item.added || 0), 0);
            const updated = result.results.reduce((sum, item) => sum + (item.updated || 0), 0);
            videoOffsetRef.current += added;
            const failed = result.results.filter((item) => item.error).length;
            const summary = `${result.cancelled ? 'Остановлено пользователем. ' : ''}Проверено каналов: ${result.checked}. Новых видео: ${added}. Обновлено: ${updated}.${failed ? ` Ошибок: ${failed}.` : ''}`;
            await Promise.all([loadSubscriptions(), loadVideos()]);
            notifyYoutubeSubscriptionsChanged();
            progressToast.finish(summary);
        } catch (e) {
            const message = e instanceof Error ? e.message : 'Не удалось обновить каналы';
            if (message.toLowerCase().includes('остановлено пользователем')) {
                progressToast.finish('Обновление остановлено пользователем.');
            } else {
                setError(message);
                progressToast.fail(message);
            }
        } finally {
            setLoading(false);
        }
    }, [loadSubscriptions, loadVideos]);

    const refreshChannel = useCallback(async (subscription: YoutubeSubscription, full = false) => {
        setLoading(true);
        setError('');
        const progressToast = startYoutubeRefreshToast(`/subscriptions/${subscription.id}/progress`, `${full ? 'Полностью обновляю' : 'Быстро обновляю'} «${subscription.title}»`);
        try {
            const result = await request<{ added: number; updated?: number; shorts_skipped?: number; cancelled?: boolean }>(`/subscriptions/${subscription.id}/refresh${full ? '?all_videos=true' : ''}`, { method: 'POST' });
            videoOffsetRef.current += result.added;
            const summary = result.cancelled ? `Обновление «${subscription.title}» остановлено пользователем. Новых видео до остановки: ${result.added}; обновлено: ${result.updated ?? 0}.` : `«${subscription.title}»: новых видео — ${result.added}; обновлено — ${result.updated ?? 0}; Shorts пропущено — ${result.shorts_skipped ?? 0}.`;
            await Promise.all([loadSubscriptions(), loadVideos()]);
            notifyYoutubeSubscriptionsChanged();
            progressToast.finish(summary);
        } catch (e) {
            const message = e instanceof Error ? e.message : 'Не удалось обновить канал';
            if (message.toLowerCase().includes('остановлено пользователем')) {
                progressToast.finish('Обновление остановлено пользователем.');
            } else {
                setError(message);
                progressToast.fail(message);
            }
        } finally {
            setLoading(false);
        }
    }, [loadSubscriptions, loadVideos]);

    const cacheVideo = useCallback(async (video: YoutubeVideoData) => {
        setError('');
        try {
            await request('/cache', { method: 'POST', body: JSON.stringify({ video_id: video.id }) });
            void watchYouTubeCache(video.id, video.title);
            await Promise.all([loadVideos(), loadCacheSettings()]);
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось поставить загрузку в очередь');
        }
    }, [loadCacheSettings, loadVideos]);

    const removeCachedVideo = useCallback(async (video: YoutubeVideoData) => {
        try {
            await request(`/cache/${video.id}`, { method: 'DELETE' });
            if (cacheSettings?.show_cache_notifications) toast.success({ message: `Удалено из кэша: ${video.title}` });
            await Promise.all([loadVideos(), loadCacheSettings()]);
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось удалить файл кэша');
        }
    }, [cacheSettings?.show_cache_notifications, loadCacheSettings, loadVideos]);

    const setFavorite = useCallback(async (video: YoutubeVideoData, favorite: boolean) => {
        setVideos((items) => items.map((item) => item.id === video.id ? { ...item, favorite } : item));
        try {
            await request(`/videos/${video.id}/state`, { method: 'PATCH', body: JSON.stringify({ favorite }) });
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось сохранить избранное');
            await loadVideos().catch(() => undefined);
        }
    }, [loadVideos]);

    const setRating = useCallback(async (video: YoutubeVideoData, rating: number) => {
        setVideos((items) => items.map((item) => item.id === video.id ? { ...item, rating: rating || null } : item));
        try {
            await request(`/videos/${video.id}/state`, { method: 'PATCH', body: JSON.stringify({ rating }) });
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось сохранить оценку');
            await loadVideos().catch(() => undefined);
        }
    }, [loadVideos]);

    const playVideo = useCallback(async (video: YoutubeVideoData, playType: Play = Play.NOW) => {
        setError('');
        try {
            if (playType !== Play.NOW) {
                await request('/cache', { method: 'POST', body: JSON.stringify({ video_id: video.id }) });
                void watchYouTubeCache(video.id, video.title);
                player.addToQueueByData([youtubeSongForVideo(video, BRIDGE_SERVER_ID)], playType, video.id, null, true);
                return;
            }
            if (!video.cache.cached) {
                await request('/cache', { method: 'POST', body: JSON.stringify({ video_id: video.id }) });
                void watchYouTubeCache(video.id, video.title);
                for (let attempt = 0; attempt < 300; attempt += 1) {
                    await new Promise((resolve) => window.setTimeout(resolve, 1000));
                    const latest = await request<{ status: string; cached?: boolean; error?: string | null }>(`/cache/status/${video.id}`);
                    if (latest.status === 'error') throw new Error(latest.error || 'Ошибка загрузки аудио');
                    if (latest.cached || latest.status === 'ready') break;
                    if (attempt === 299) throw new Error('Загрузка занимает слишком много времени');
                }
            }
            player.addToQueueByData([youtubeSongForVideo(video, BRIDGE_SERVER_ID)], Play.NOW, video.id, null, true);
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось воспроизвести видео');
        } finally {
            await loadVideos().catch(() => undefined);
        }
    }, [loadVideos, player]);

    const removeChannel = useCallback(async (item: YoutubeChannelListItem) => {
        const subscription = item.youtubeSubscription;
        if (!subscription) return;
        if (!window.confirm(`Отключить канал «${subscription.title}»? Уже скачанные файлы останутся в кэше.`)) return;
        try {
            await request(`/subscriptions/${subscription.id}`, { method: 'DELETE' });
            if (selectedSubscriptionId === subscription.id) navigate(AppRoute.YOUTUBE);
            await Promise.all([loadSubscriptions(), loadVideos()]);
            notifyYoutubeSubscriptionsChanged();
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось отключить канал');
        }
    }, [loadSubscriptions, loadVideos, navigate, selectedSubscriptionId]);

    const clearCache = useCallback(async () => {
        try {
            const result = await request<{ removed: number; removed_files?: number; skipped?: number }>('/cache/clear', { method: 'POST' });
            toast.success({ message: `Кэш очищен. Записей удалено: ${result.removed}, файлов: ${result.removed_files ?? 0}.${result.skipped ? ` Пропущено защищённых или недоступных элементов: ${result.skipped}.` : ''}` });
            await Promise.all([loadVideos(), loadCacheSettings()]);
        } catch (e) {
            const message = e instanceof Error ? e.message : 'Не удалось очистить кэш';
            setError(message);
            throw new Error(message);
        }
    }, [loadCacheSettings, loadVideos]);


    const saveCacheSettings = useCallback((patch: Partial<YoutubeCacheSettings>) => {
        const task = cacheSaveQueueRef.current.catch(() => undefined).then(async () => {
            const current = cacheSettingsRef.current ?? await request<YoutubeCacheSettings>('/cache/settings');
            const next = await request<YoutubeCacheSettings>('/cache/settings', {
                method: 'PUT',
                body: JSON.stringify({ ...current, ...patch }),
            });
            cacheSettingsRef.current = next;
            setCacheSettings(next);
        });
        cacheSaveQueueRef.current = task.catch(() => undefined);
        return task;
    }, []);

    const openCacheSettings = useCallback(async () => {
        try {
            const loaded = cacheSettings && cacheInfo
                ? { settings: cacheSettings, cache: cacheInfo }
                : await loadCacheSettings();
            openYoutubeCacheSettingsModal(loaded.settings, loaded.cache, saveCacheSettings, clearCache);
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось загрузить настройки кэша');
            toast.error({ message: e instanceof Error ? e.message : 'Не удалось загрузить настройки кэша' });
        }
    }, [cacheInfo, cacheSettings, clearCache, loadCacheSettings, saveCacheSettings]);

    const getChannelVideos = useCallback(async (item: YoutubeChannelListItem) => {
        const subscriptionId = item.youtubeSubscription?.id ?? null;
        const result = await fetchYoutubeVideos(subscriptionId, 2000);
        return result.items;
    }, []);

    const playChannelList = useCallback(async (item: YoutubeChannelListItem, playType: Play = Play.NOW) => {
        try {
            setError('');
            const channelVideos = await getChannelVideos(item);
            if (!channelVideos.length) {
                return;
            }
            const songs = channelVideos.map((video) => youtubeSongForVideo(video, BRIDGE_SERVER_ID));
            player.addToQueueByData(songs, playType, undefined, null, true);
        } catch (e) {
            setError(e instanceof Error ? e.message : 'Не удалось добавить видео в очередь');
        }
    }, [getChannelVideos, player]);

    const assignChannelCategory = useCallback(async (item: YoutubeChannelListItem, categoryId: number | null) => {
        const subscriptionId = item.youtubeSubscription?.id;
        if (!subscriptionId) return;
        try {
            await assignCategory(subscriptionId, categoryId);
            toast.success({ message: categoryId == null ? `«${item.name}» убран из категории.` : `«${item.name}» перемещён в категорию.` });
        } catch (error) {
            toast.error({ message: error instanceof Error ? error.message : 'Не удалось изменить категорию канала' });
        }
    }, [assignCategory]);


    const handleChannelAction = useCallback((action: YoutubeChannelAction, item: YoutubeChannelListItem) => {
        switch (action) {
            case 'open-videos':
                navigate(generatePath(AppRoute.YOUTUBE_DETAIL, { subscriptionId: item.youtubeAllVideos ? 'all' : String(item.youtubeSubscription?.id ?? item.id.replace(/^youtube:/, '')) }));
                break;
            case 'refresh':
                if (item.youtubeSubscription) void refreshChannel(item.youtubeSubscription);
                break;
            case 'refresh-all':
                void refreshAllChannels();
                break;
            case 'remove':
                void removeChannel(item);
                break;
            case 'open':
                if (item.youtubeSubscription) window.open(youtubeChannelUrl(item.youtubeSubscription), '_blank', 'noopener,noreferrer');
                break;
            case 'info': {
                const subscription = item.youtubeSubscription || null;
                const info = {
                    id: item.id,
                    name: item.name,
                    description: item.description,
                    imageUrl: item.imageUrl,
                    songCount: item.songCount,
                    owner: item.owner,
                    youtubeAllVideos: Boolean(item.youtubeAllVideos),
                    subscription,
                };
                openModal({ children: <YoutubeInfoModal data={info} />, size: 'lg', title: item.name });
                break;
            }
            case 'play':
                void playChannelList(item, Play.NOW);
                break;
            case 'next':
                void playChannelList(item, Play.NEXT);
                break;
            case 'last':
                void playChannelList(item, Play.LAST);
                break;
            case 'shuffle':
                void playChannelList(item, Play.SHUFFLE);
                break;
        }
    }, [navigate, openModal, playChannelList, refreshAllChannels, refreshChannel, removeChannel]);

    const channelItems = useMemo(() => {
        const totalVideoCount = subscriptions.reduce((sum, item) => sum + (item.item_count ?? 0), 0);
        let items: YoutubeChannelListItem[] = [
            youtubeChannelToListItem(undefined, totalVideoCount, allVideosCover || allVideosRandomCover),
            ...subscriptions.map((subscription) => youtubeChannelToListItem(subscription)),
        ];
        if (searchTerm) items = searchLibraryItems(items, searchTerm, LibraryItem.PLAYLIST) as YoutubeChannelListItem[];
        return sortYoutubeChannels(items, channelSortBy, channelSortOrder);
    }, [allVideosCover, allVideosRandomCover, channelSortBy, channelSortOrder, searchTerm, subscriptions]);

    const channelCategoryGroups = useMemo(() => {
        const channels = channelItems.filter((item) => !item.youtubeAllVideos);
        const enabledCategories = categories.filter((category) => !disabledCategoryIds.includes(category.id));
        return enabledCategories.map((category) => ({
            id: `category-${category.id}`,
            title: category.name,
            items: channels.filter((item) => item.youtubeSubscription?.category_id === category.id),
        })).filter((group) => group.items.length > 0).concat([
            {
                id: 'category-unassigned',
                title: 'Без категории',
                items: channels.filter((item) => {
                    const categoryId = item.youtubeSubscription?.category_id;
                    return !categoryId || disabledCategoryIds.includes(categoryId) || !categories.some((category) => category.id === categoryId);
                }),
            },
        ].filter((group) => group.items.length > 0));
    }, [categories, channelItems, disabledCategoryIds]);

    const ungroupedAllVideos = useMemo(() => channelItems.filter((item) => item.youtubeAllVideos), [channelItems]);

    const toggleChannelGroup = useCallback((groupId: string) => {
        setCollapsedChannelGroups((current) => {
            const next = new Set(current);
            if (next.has(groupId)) next.delete(groupId);
            else next.add(groupId);
            return next;
        });
    }, []);

    const getChannelGroupHeight = useCallback((count: number) => {
        if (channelListSettings.display === ListDisplayType.TABLE) {
            const rowHeight = channelListSettings.table.size === 'compact' ? 40 : channelListSettings.table.size === 'large' ? 88 : 66;
            return Math.max(1, count) * rowHeight + (channelListSettings.table.enableHeader ? 42 : 0) + 2;
        }
        if (channelListSettings.display === ListDisplayType.DETAIL) {
            const detail = channelListSettings.detail ?? channelListSettings.table;
            const rowHeight = detail.size === 'compact' ? 40 : detail.size === 'large' ? 88 : 66;
            return Math.max(1, count) * rowHeight + (detail.enableHeader ? 42 : 0) + 2;
        }
        const width = Math.max(220, categoryGroupsWidth - 28);
        let columns = width >= 2560 ? 10 : width >= 1920 ? 8 : width >= 1440 ? 7 : width >= 1200 ? 6 : width >= 960 ? 5 : width >= 768 ? 4 : width >= 600 ? 3 : 2;
        if (channelListSettings.grid.size === 'large') columns = Math.max(1, Math.round(columns * 0.75));
        if (channelListSettings.grid.itemsPerRowEnabled) columns = Math.max(1, channelListSettings.grid.itemsPerRow);
        const itemWidth = width / columns;
        const enabledRows = channelListSettings.grid.rows.filter((row) => row.isEnabled).length || 1;
        const itemHeight = channelListSettings.grid.size === 'compact' ? itemWidth : itemWidth + enabledRows * 26;
        return Math.ceil(Math.max(1, count) / columns) * (itemHeight + 8) + 8;
    }, [categoryGroupsWidth, channelListSettings]);

    const rootSongs = useMemo(() => videos.map((video) => youtubeSongForVideo(video, BRIDGE_SERVER_ID)), [videos]);
    const visibleSongs = useMemo(() => {
        let list = rootSongs;
        if (searchTerm) list = searchLibraryItems(list, searchTerm, LibraryItem.SONG) as Song[];
        return sortYoutubeVideos(list as YoutubeSong[], songSortBy, songSortOrder ?? SortOrder.DESC);
    }, [rootSongs, searchTerm, songSortBy, songSortOrder]);

    const rowActions = useMemo(() => ({ cacheVideo, removeCachedVideo, setFavorite, setRating }), [cacheVideo, removeCachedVideo, setFavorite, setRating]);

    const handleVideoAction = useCallback((action: YoutubeVideoAction, video: YoutubeVideoData, playType?: Play) => {
        switch (action) {
            case 'play': case 'next': case 'last': case 'shuffle':
                void playVideo(video, playType ?? Play.NOW);
                break;
            case 'cache':
                if (video.cache.cached) void removeCachedVideo(video);
                else void cacheVideo(video);
                break;
            case 'open':
                window.open(video.url, '_blank', 'noopener,noreferrer');
                break;
            case 'info':
                openModal({ children: <YoutubeInfoModal data={{ ...video, cachedAudio: video.cache }} />, size: 'lg', title: video.title });
                break;
        }
    }, [cacheVideo, playVideo, removeCachedVideo]);

    const videoControls: Partial<ItemControls> = useMemo(() => ({
        onDoubleClick: ({ item }) => {
            const clicked = item as YoutubeSong | undefined;
            if (clicked?.youtubeData) void playVideo(clicked.youtubeData, Play.NOW);
        },
        onPlay: ({ item, playType }) => {
            const song = item as YoutubeSong | undefined;
            if (song?.youtubeData) void playVideo(song.youtubeData, playType);
        },
        onFavorite: ({ item, favorite }) => {
            const song = item as YoutubeSong | undefined;
            if (song?.youtubeData) void setFavorite(song.youtubeData, favorite);
        },
        onRating: ({ item, rating }) => {
            const song = item as YoutubeSong | undefined;
            if (song?.youtubeData) void setRating(song.youtubeData, rating);
        },
        onMore: ({ event, item }) => {
            const song = item as YoutubeSong | undefined;
            if (event && song?.youtubeData) {
                YoutubeVideoContextMenu.call({ event, song, video: song.youtubeData, onAction: handleVideoAction });
            }
        },
    }), [handleVideoAction, playVideo, setFavorite, setRating]);

    const channelControls: Partial<ItemControls> = useMemo(() => ({
        onFavorite: undefined,
        onRating: undefined,
        onDoubleClick: ({ item }) => {
            const channel = item as YoutubeChannelListItem | undefined;
            if (channel) handleChannelAction('open-videos', channel);
        },
        onPlay: ({ item, playType }) => {
            const channel = item as YoutubeChannelListItem | undefined;
            if (channel) void playChannelList(channel, playType);
        },
        onMore: ({ event, item }) => {
            const channel = item as YoutubeChannelListItem | undefined;
            if (event && channel) YoutubeChannelContextMenu.call({ event, item: channel, onAction: handleChannelAction, categories, onAssignCategory: assignChannelCategory });
        },
    }), [assignChannelCategory, categories, handleChannelAction, playChannelList]);

    const channelHeaderItem = useMemo(() => selectedSubscription
        ? youtubeChannelToListItem(selectedSubscription)
        : youtubeChannelToListItem(undefined, subscriptions.reduce((sum, item) => sum + (item.item_count ?? 0), 0), allVideosCover || allVideosRandomCover),
    [allVideosCover, allVideosRandomCover, selectedSubscription, subscriptions]);

    useEffect(() => {
        const handleRefresh = ({ key }: { key: string }) => {
            if (key === ItemListKey.YOUTUBE_CHANNEL) void refreshAllChannels();
            if (key === ItemListKey.YOUTUBE_SONG) {
                if (selectedSubscription) void refreshChannel(selectedSubscription);
                else void refreshAllChannels();
            }
        };
        eventEmitter.on('ITEM_LIST_REFRESH', handleRefresh);
        return () => eventEmitter.off('ITEM_LIST_REFRESH', handleRefresh);
    }, [refreshAllChannels, refreshChannel, selectedSubscription]);

    const listContextValue = useMemo(() => ({
        id: isDetailRoute ? routeSubscriptionId : undefined,
        itemCount: isDetailRoute ? visibleSongs.length : channelItems.length,
        listData: isDetailRoute ? visibleSongs : channelItems,
        pageKey: isDetailRoute ? ItemListKey.YOUTUBE_SONG : ItemListKey.YOUTUBE_CHANNEL,
    }), [channelItems, isDetailRoute, routeSubscriptionId, visibleSongs]);

    const openCurrentChannelMenu = (event: React.MouseEvent<HTMLButtonElement>) => {
        YoutubeChannelContextMenu.call({ event, item: channelHeaderItem, onAction: handleChannelAction, categories, onAssignCategory: assignChannelCategory });
    };

    if (detailRouteInvalid || (isDetailRoute && !isAllVideosRoute && !selectedSubscription && subscriptions.length > 0)) {
        return (
            <AnimatedPage>
                <Stack p="xl">
                    <Text fw={600} size="xl">Канал не найден</Text>
                    <Text isMuted>Канал мог быть удалён из списка YouTube.</Text>
                    <Button onClick={() => navigate(AppRoute.YOUTUBE)} leftSection={<Icon icon="arrowLeft" />}>К списку каналов</Button>
                </Stack>
            </AnimatedPage>
        );
    }

    if (!isDetailRoute) {
        return (
            <AnimatedPage>
                <ListContext.Provider value={listContextValue}>
                    <Stack gap={0} style={{ height: '100%', minHeight: 0 }}>
                        <PageHeader>
                            <LibraryHeaderBar ignoreMaxWidth>
                                <LibraryHeaderBar.PlayButton itemType={LibraryItem.SONG} songs={rootSongs} />
                                <LibraryHeaderBar.Title>YouTube</LibraryHeaderBar.Title>
                                <LibraryHeaderBar.Badge>{subscriptions.length}</LibraryHeaderBar.Badge>
                            </LibraryHeaderBar>
                            <Group>
                                <ListSearchInput />
                            </Group>
                        </PageHeader>
                        <FilterBar>
                            <Group gap="sm" justify="space-between" wrap="wrap" w="100%">
                                <Group gap="sm" wrap="wrap">
                                    <ListSortByDropdownControlled filters={YOUTUBE_CHANNEL_SORT_FILTERS} itemType={LibraryItem.PLAYLIST} setSortBy={(value) => setChannelSortBy(typeof value === 'function' ? value(channelSortBy) : value)} sortBy={channelSortBy} />
                                    <Divider orientation="vertical" />
                                    <ListSortOrderToggleButton defaultSortOrder={SortOrder.ASC} listKey={ItemListKey.YOUTUBE_CHANNEL} />
                                    <YoutubeRefreshButton disabled={loading} loading={loading} onQuickRefresh={() => void refreshAllChannels(false)} onFullRefresh={() => void refreshAllChannels(true)} />
                                </Group>
                                <Group gap="sm" wrap="nowrap">
                                    <Button leftSection={<Icon icon="add" />} onClick={openAddChannelModal} variant="subtle">Подключить канал</Button>
                                    <ListDisplayTypeToggleButton listKey={ItemListKey.YOUTUBE_CHANNEL} />
                                    <ListConfigMenu
                                        listKey={ItemListKey.YOUTUBE_CHANNEL}
                                        customGeneralContent={<YoutubeGroupingConfigPanel initialCategories={categories} isGrouped={groupByCategory} onGroupingChange={setGroupByCategory} onCreate={createCategory} onDelete={deleteCategory} onReorder={reorderCategories} />}
                                        tableColumnsData={YOUTUBE_CHANNEL_TABLE_COLUMNS.map((column) => ({ label: column.label, value: column.value }))}
                                    />
                                    <Button onClick={openCacheSettings} variant="subtle"><Icon icon="settings" /> Кэш</Button>
                                </Group>
                            </Group>
                        </FilterBar>
                        {error && <div className={styles.error}>{error}</div>}
                        {channelItems.length === 0 ? (
                            <div className={styles.empty}>{subscriptions.length ? 'Каналы не найдены.' : 'Подключи YouTube-канал, чтобы начать.'}</div>
                        ) : (
                            <div className={styles.listContent}>
                                {groupByCategory ? (
                                    <div className={styles.categoryGroups} ref={categoryGroupsRef}>
                                        {ungroupedAllVideos.length > 0 && (
                                            <section className={styles.categoryGroup}>
                                                <button aria-expanded={!collapsedChannelGroups.has('all-videos')} className={styles.categoryGroupToggle} onClick={() => toggleChannelGroup('all-videos')} type="button">
                                                    <span>Все видео</span><span>{ungroupedAllVideos.length}</span><Icon icon={collapsedChannelGroups.has('all-videos') ? 'arrowRightS' : 'arrowDownS'} />
                                                </button>
                                                <motion.div
                                                    animate={{ height: collapsedChannelGroups.has('all-videos') ? 0 : 'auto', opacity: collapsedChannelGroups.has('all-videos') ? 0 : 1 }}
                                                    className={styles.categoryGroupCollapse}
                                                    initial={false}
                                                    transition={{ duration: 0.22, ease: 'easeInOut' }}
                                                >
                                                    <div className={styles.categoryGroupList} style={{ height: `${getChannelGroupHeight(ungroupedAllVideos.length)}px` }}><YoutubeChannelList controls={channelControls} items={ungroupedAllVideos} /></div>
                                                </motion.div>
                                            </section>
                                        )}
                                        {channelCategoryGroups.map((group) => (
                                            <section className={styles.categoryGroup} key={group.id}>
                                                <button aria-expanded={!collapsedChannelGroups.has(group.id)} className={styles.categoryGroupToggle} onClick={() => toggleChannelGroup(group.id)} type="button">
                                                    <span>{group.title}</span><span>{group.items.length}</span><Icon icon={collapsedChannelGroups.has(group.id) ? 'arrowRightS' : 'arrowDownS'} />
                                                </button>
                                                <motion.div
                                                    animate={{ height: collapsedChannelGroups.has(group.id) ? 0 : 'auto', opacity: collapsedChannelGroups.has(group.id) ? 0 : 1 }}
                                                    className={styles.categoryGroupCollapse}
                                                    initial={false}
                                                    transition={{ duration: 0.22, ease: 'easeInOut' }}
                                                >
                                                    <div className={styles.categoryGroupList} style={{ height: `${getChannelGroupHeight(group.items.length)}px` }}><YoutubeChannelList controls={channelControls} items={group.items} /></div>
                                                </motion.div>
                                            </section>
                                        ))}
                                    </div>
                                ) : <YoutubeChannelList controls={channelControls} items={channelItems} />}
                            </div>
                        )}
                    </Stack>
                </ListContext.Provider>
            </AnimatedPage>
        );
    }

    const headerTitle = isAllVideosRoute ? 'Все видео' : selectedSubscription?.title || 'YouTube';

    return (
        <AnimatedPage key={`youtube-detail-${routeSubscriptionId}`}>
            <ListContext.Provider value={listContextValue}>
                <Stack gap={0} style={{ height: '100%', minHeight: 0 }}>
                    {headerCollapsed ? (
                        <PageHeader>
                            <LibraryHeaderBar ignoreMaxWidth>
                                <LibraryHeaderBar.PlayButton itemType={LibraryItem.SONG} songs={visibleSongs} />
                                <LibraryHeaderBar.Title><span style={{ display: 'block', flex: '1 1 0%', minWidth: 0, maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{selectedSubscription ? <a href={youtubeChannelUrl(selectedSubscription)} rel="noreferrer" style={{ color: 'inherit', textDecoration: 'none' }} target="_blank">{headerTitle}</a> : headerTitle}</span></LibraryHeaderBar.Title>
                                {selectedSubscription?.subscriber_count != null && (
                                    <LibraryHeaderBar.Badge>
                                        {Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(selectedSubscription.subscriber_count)}
                                    </LibraryHeaderBar.Badge>
                                )}
                                <LibraryHeaderBar.Badge>{selectedSubscription?.public_video_count ?? selectedSubscription?.item_count ?? visibleSongs.length}</LibraryHeaderBar.Badge>
                            </LibraryHeaderBar>
                            <ListSearchInput />
                        </PageHeader>
                    ) : (
                        <LibraryHeader
                            compact
                            imageOverlay={(isAllVideosRoute || selectedSubscription) ? (
                                <Group gap="xs">
                                    <FileButton accept="image/jpeg,image/png,image/webp,image/gif" onChange={(file) => {
                                        if (file) void uploadChannelCover(file).catch((error: unknown) => toast.error({ message: error instanceof Error ? error.message : 'Не удалось загрузить обложку' }));
                                    }}>
                                        {(props) => <ActionIcon {...props} icon="uploadImage" iconProps={{ size: 'lg' }} radius="xl" size="xs" variant="default" />}
                                    </FileButton>
                                    <ActionIcon disabled={isAllVideosRoute ? !allVideosCover : !selectedSubscription?.custom_avatar_url} icon="delete" iconProps={{ size: 'lg' }} onClick={(event) => {
                                        event.stopPropagation();
                                        void resetChannelCover().catch((error: unknown) => toast.error({ message: error instanceof Error ? error.message : 'Не удалось сбросить обложку' }));
                                    }} radius="xl" size="xs" variant="default" />
                                </Group>
                            ) : undefined}
                            onImageFileDrop={(isAllVideosRoute || selectedSubscription) ? uploadChannelCover : undefined}
                            imageUrl={isAllVideosRoute ? allVideosCover || allVideosRandomCover || videos[0]?.thumbnail || null : selectedSubscription?.custom_avatar_url || selectedSubscription?.avatar_url || null}
                            item={{
                                blurHash: null,
                                children: <Text component={Link} isLink to={AppRoute.YOUTUBE}>Youtube Канал</Text>,
                                imageId: null,
                                imageUrl: isAllVideosRoute ? allVideosCover || allVideosRandomCover || videos[0]?.thumbnail || null : selectedSubscription?.custom_avatar_url || selectedSubscription?.avatar_url || null,
                                route: AppRoute.YOUTUBE,
                                thumbHash: null,
                                type: LibraryItem.PLAYLIST,
                            }}
                            title={headerTitle}
                            titleHref={selectedSubscription ? youtubeChannelUrl(selectedSubscription) : undefined}
                            topRight={<ListSearchInput />}
                        >
                            <Stack gap="md" w="100%">
                                <LibraryHeaderMenu
                                    onPlay={(playType) => player.addToQueueByData(visibleSongs, playType)}
                                />
                            </Stack>
                        </LibraryHeader>
                    )}
                    <FilterBar>
                        <Group gap="sm" justify="space-between" wrap="wrap" w="100%">
                            <Group gap="sm" wrap="wrap">
                                <Button leftSection={<Icon icon="arrowLeft" />} onClick={() => navigate(AppRoute.YOUTUBE)} variant="subtle">Каналы</Button>
                                <Divider orientation="vertical" />
                                <ListSortByDropdownControlled filters={YOUTUBE_VIDEO_SORT_FILTERS} itemType={LibraryItem.SONG} setSortBy={(value) => setSongSortBy(typeof value === 'function' ? value(songSortBy) : value)} sortBy={songSortBy} />
                                <Divider orientation="vertical" />
                                <ListSortOrderToggleButton defaultSortOrder={SortOrder.DESC} listKey={ItemListKey.YOUTUBE_SONG} />
                                <YoutubeRefreshButton disabled={loading} loading={loading} onQuickRefresh={() => { if (selectedSubscription) void refreshChannel(selectedSubscription, false); else void refreshAllChannels(false); }} onFullRefresh={() => { if (selectedSubscription) void refreshChannel(selectedSubscription, true); else void refreshAllChannels(true); }} />
                                <MoreButton onClick={openCurrentChannelMenu} />
                            </Group>
                            <Group gap="sm" wrap="nowrap">
                                <Button onClick={openCacheSettings} variant="subtle"><Icon icon="settings" /> Кэш</Button>
                                <Tooltip label={headerCollapsed ? 'Развернуть заголовок' : 'Свернуть заголовок'}>
                                    <ActionIcon
                                        icon={headerCollapsed ? 'arrowDownS' : 'arrowUpS'}
                                        iconProps={{ size: 'xl' }}
                                        onClick={() => setHeaderCollapsed((value) => !value)}
                                        variant="subtle"
                                    />
                                </Tooltip>
                                <ListDisplayTypeToggleButton listKey={ItemListKey.YOUTUBE_SONG} />
                                <ListConfigMenu displayTypes={SONG_DISPLAY_TYPES} listKey={ItemListKey.YOUTUBE_SONG} tableColumnsData={YOUTUBE_SONG_TABLE_COLUMNS.map((column) => ({ label: column.label, value: column.value }))} />
                            </Group>
                        </Group>
                    </FilterBar>
                    {error && <div className={styles.error}>{error}</div>}
                    <div className={styles.videoListContent}>
                        {visibleSongs.length === 0 ? (
                            <div className={styles.empty}>{isAllVideosRoute ? 'Пока нет видео. Обнови каналы, чтобы получить публикации.' : 'В этом канале пока нет видео. Обнови канал, чтобы получить публикации.'}</div>
                        ) : (
                            <YoutubeTableActionsProvider value={rowActions}>
                                <YoutubeVideoList controls={videoControls} hasMore={hasMoreVideos} loadingMore={loadingMoreVideos} onLoadMore={loadMoreVideos} songs={visibleSongs} />
                            </YoutubeTableActionsProvider>
                        )}
                    </div>
                </Stack>
            </ListContext.Provider>
        </AnimatedPage>
    );
};

export default YouTubeRoute;
