import { useState, useCallback, useEffect, useMemo, memo, type MouseEvent, type ReactNode } from 'react';
import { generatePath, Link, useLocation, useNavigate } from 'react-router';
import { motion } from 'motion/react';
import { useDragDrop } from '/@/renderer/hooks/use-drag-drop';
import { useLocalStorage } from '/@/shared/hooks/use-local-storage';
import collapsedSidebarItemStyles from './collapsed-sidebar-item.module.css';
import styles from './sidebar-playlist-list.module.css';

import { ItemImage } from '/@/renderer/components/item-image/item-image';
import imageColumnStyles from '/@/renderer/components/item-list/item-table-list/columns/image-column.module.css';
import { ItemRowPlayControls } from '/@/renderer/features/shared/components/item-row-play-controls';
import { PlayButton } from '/@/renderer/features/shared/components/play-button';
import { LONG_PRESS_PLAY_BEHAVIOR, PlayTooltip } from '/@/renderer/features/shared/components/play-button-group';
import { usePlayer } from '/@/renderer/features/player/context/player-context';
import { YoutubeChannelAction, YoutubeChannelContextMenu } from '/@/renderer/features/youtube/youtube-context-menus';
import { youtubeSongForVideo } from '/@/renderer/features/youtube/youtube-video-list';
import { YoutubeInfoModal } from '/@/renderer/features/youtube/youtube-info-modal';
import { useYoutubeCategories, YoutubeCategory, YOUTUBE_DISABLED_CATEGORY_IDS_KEY, YOUTUBE_GROUP_BY_CATEGORY_KEY } from '/@/renderer/features/youtube/hooks/use-youtube-categories';
import { startYoutubeRefreshToast } from '/@/renderer/features/youtube/api/youtube-refresh-progress';
import { connectYoutubeChannel, fetchAllYoutubeVideos, isYoutubeConnectCancelled, refreshAllYoutubeChannels, refreshYoutubeChannel, youtubeRequest as request } from '/@/renderer/features/youtube/api/youtube-client';
import { openYoutubeConnectChannelModal } from '/@/renderer/features/youtube/components/youtube-connect-channel-modal';
import {
    YoutubeChannelListItem,
    YoutubeSubscription,
    youtubeChannelToListItem,
} from '/@/renderer/features/youtube/youtube-types';
import { AppRoute } from '/@/renderer/router/routes';
import { usePlayButtonBehavior, useSidebarPlaylistMode } from '/@/renderer/store';
import { ActionIcon } from '/@/shared/components/action-icon/action-icon';
import { YoutubeRefreshButton } from '/@/renderer/features/youtube/components/youtube-refresh-button';
import { Accordion } from '/@/shared/components/accordion/accordion';
import { animationProps } from '/@/shared/components/animations/animation-props';
import { animationVariants } from '/@/shared/components/animations/animation-variants';
import { Divider } from '/@/shared/components/divider/divider';
import { Group } from '/@/shared/components/group/group';
import { Icon } from '/@/shared/components/icon/icon';
import { Stack } from '/@/shared/components/stack/stack';
import { Text } from '/@/shared/components/text/text';
import { Tooltip } from '/@/shared/components/tooltip/tooltip';
import { openModal } from '/@/shared/components/modal/modal';
import { toast } from '/@/shared/components/toast/toast';
import { LibraryItem } from '/@/shared/types/domain-types';
import { DragOperation, DragTarget } from '/@/shared/types/drag-and-drop';
import { Play } from '/@/shared/types/types';

const BRIDGE_SERVER_ID = 'youtube-bridge';
const SUBSCRIPTIONS_CHANGED_EVENT = 'youtube:subscriptions-changed';
const MotionLink = motion.create(Link);
const playlistRowDimVariants = animationVariants.combine(animationVariants.fadeIn, { hidden: { opacity: 0.5 } });
const YOUTUBE_CHANNEL_ORDER_KEY = 'youtube_channel_order';
const YOUTUBE_SIDEBAR_COLLAPSED_GROUPS_KEY = 'youtube_sidebar_collapsed_category_groups';
const YOUTUBE_GROUP_TRANSITION = { duration: 0.22, ease: 'easeInOut' } as const;

type SubscriptionResponse = { subscriptions: YoutubeSubscription[] };
const notifySubscriptionsChanged = () => {
    window.dispatchEvent(new CustomEvent(SUBSCRIPTIONS_CHANGED_EVENT, { detail: { source: 'sidebar' } }));
};

const loadVideoList = (subscriptionId: number) => fetchAllYoutubeVideos(subscriptionId);

const useYoutubeSidebarData = () => {
    const [subscriptions, setSubscriptions] = useState<YoutubeSubscription[]>([]);
    const [loading, setLoading] = useState(false);
    const [refreshing, setRefreshing] = useState(false);
    const [loadError, setLoadError] = useState('');

    const reload = useCallback(async () => {
        const result = await request<SubscriptionResponse>('/subscriptions');
        setSubscriptions(result.subscriptions);
        setLoadError('');
    }, []);

    useEffect(() => {
        let active = true;
        setLoading(true);
        const load = () => reload().catch((error: unknown) => {
            if (active) setLoadError(error instanceof Error ? error.message : 'Bridge недоступен');
        });
        void load().finally(() => { if (active) setLoading(false); });
        const handleSubscriptionsChanged = (event: Event) => {
            if ((event as CustomEvent<{ source?: string }>).detail?.source === 'sidebar') return;
            void load();
        };
        window.addEventListener(SUBSCRIPTIONS_CHANGED_EVENT, handleSubscriptionsChanged);
        return () => {
            active = false;
            window.removeEventListener(SUBSCRIPTIONS_CHANGED_EVENT, handleSubscriptionsChanged);
        };
    }, [reload]);

    const refreshAll = useCallback(async (full = false) => {
        setRefreshing(true);
        const progressToast = startYoutubeRefreshToast('/subscriptions/refresh-all/progress', full ? 'Полностью обновляю все YouTube-каналы' : 'Быстро обновляю YouTube-каналы', true);
        try {
            const result = await refreshAllYoutubeChannels(full);
            const added = result.results.reduce((sum, item) => sum + (item.added || 0), 0);
            const updated = result.results.reduce((sum, item) => sum + (item.updated || 0), 0);
            const failed = result.results.filter((item) => item.error).length;
            await reload();
            notifySubscriptionsChanged();
            const summary = `${result.cancelled ? 'Остановлено пользователем. ' : ''}Проверено каналов: ${result.checked}. Новых видео: ${added}. Обновлено: ${updated}.${failed ? ` Ошибок: ${failed}.` : ''}`;
            progressToast.finish(summary);
        } catch (error) {
            const message = error instanceof Error ? error.message : 'Не удалось обновить каналы YouTube';
            if (message.toLowerCase().includes('остановлено пользователем')) progressToast.finish('Обновление остановлено пользователем.');
            else progressToast.fail(message);
        } finally {
            setRefreshing(false);
        }
    }, [reload]);

    const connectChannel = useCallback(async (
        url: string,
        reportProgress?: (message: string) => void,
        signal?: AbortSignal,
    ): Promise<boolean | string> => {
        setLoading(true);
        try {
            const result = await connectYoutubeChannel(url, { signal, onProgress: reportProgress });
            if (result.alreadyExists) {
                const message = `Канал «${result.subscription.title}» уже есть в списке подключённых.`;
                reportProgress?.(message);
                return message;
            }
            await reload();
            notifySubscriptionsChanged();
            toast.success({ message: `Канал «${result.subscription.title}» подключён. Новых видео: ${result.refresh?.added ?? 0}.` });
            return true;
        } catch (error) {
            if (isYoutubeConnectCancelled(error)) return false;
            const message = error instanceof Error ? error.message : 'Не удалось подключить канал';
            toast.error({ message });
            return message;
        } finally {
            setLoading(false);
        }
    }, [reload]);

    const refreshChannel = useCallback(async (subscription: YoutubeSubscription, full = false) => {
        setRefreshing(true);
        const progressToast = startYoutubeRefreshToast(`/subscriptions/${subscription.id}/progress`, `${full ? 'Полностью обновляю' : 'Быстро обновляю'} «${subscription.title}»`);
        try {
            const result = await refreshYoutubeChannel(subscription.id, full);
            await reload();
            notifySubscriptionsChanged();
            progressToast.finish(`«${subscription.title}»: новых видео — ${result.added}; обновлено — ${result.updated ?? 0}; Shorts пропущено — ${result.shorts_skipped ?? 0}.`);
        } catch (error) {
            const message = error instanceof Error ? error.message : 'Не удалось обновить канал';
            if (message.toLowerCase().includes('остановлено пользователем')) progressToast.finish('Обновление остановлено пользователем.');
            else progressToast.fail(message);
        } finally {
            setRefreshing(false);
        }
    }, [reload]);

    const removeChannel = useCallback(async (subscription: YoutubeSubscription): Promise<boolean> => {
        if (!window.confirm(`Отключить канал «${subscription.title}»? Уже скачанные файлы останутся в кэше.`)) return false;
        try {
            await request(`/subscriptions/${subscription.id}`, { method: 'DELETE' });
            await reload();
            notifySubscriptionsChanged();
            toast.success({ message: `Канал «${subscription.title}» отключён.` });
            return true;
        } catch (error) {
            toast.error({ message: error instanceof Error ? error.message : 'Не удалось отключить канал' });
            return false;
        }
    }, [reload]);

    return { connectChannel, loadError, loading, refreshAll, refreshChannel, refreshing, removeChannel, subscriptions };
};

const channelRoute = (item: YoutubeChannelListItem) =>
    generatePath(AppRoute.YOUTUBE_DETAIL, {
        subscriptionId: String(item.youtubeSubscription?.id ?? item.id.replace(/^youtube:/, '')),
    });

const YoutubeSidebarRow = memo(({
    iconOnly = false,
    item,
    onAction,
    onReorder,
    categories,
    onAssignCategory,
}: {
    iconOnly?: boolean;
    item: YoutubeChannelListItem;
    onAction: (action: YoutubeChannelAction, item: YoutubeChannelListItem) => void;
    onReorder: (sourceIds: string[], targetId: string, edge: 'bottom' | 'top' | null) => void;
    categories: YoutubeCategory[];
    onAssignCategory: (item: YoutubeChannelListItem, categoryId: number | null) => void;
}) => {
    const location = useLocation();
    const playButtonBehavior = usePlayButtonBehavior();
    const sidebarPlaylistMode = useSidebarPlaylistMode();
    const isCompact = sidebarPlaylistMode === 'compact';
    const [isHovered, setIsHovered] = useState(false);
    const { isDraggedOver, isDragging, ref: dragRef } = useDragDrop<HTMLAnchorElement>({
        drag: {
            getId: () => [item.id],
            getItem: () => [item],
            itemType: LibraryItem.PLAYLIST,
            operation: [DragOperation.ADD, DragOperation.REORDER],
            target: DragTarget.PLAYLIST,
        },
        drop: {
            canDrop: ({ source }) => {
                const draggedItems = source.item as Array<{ id?: string }> | undefined;
                return source.itemType === LibraryItem.PLAYLIST
                    && source.type === DragTarget.PLAYLIST
                    && (source.operation?.includes(DragOperation.REORDER) ?? false)
                    && !!draggedItems?.length
                    && draggedItems.every((draggedItem) => typeof draggedItem.id === 'string' && draggedItem.id.startsWith('youtube:'));
            },
            getData: () => ({ id: [item.id], item: [item], itemType: LibraryItem.PLAYLIST, type: DragTarget.PLAYLIST }),
            onDrag: () => undefined,
            onDragLeave: () => undefined,
            onDrop: ({ edge, source }) => {
                if (edge === 'top' || edge === 'bottom') onReorder(source.id, item.id, edge);
            },
        },
        isEnabled: true,
    });
    const route = channelRoute(item);
    const isActive = location.pathname === route;

    const handlePlay = (playType: Play) => onAction(
        playType === Play.NEXT ? 'next' : playType === Play.LAST ? 'last' : playType === Play.SHUFFLE ? 'shuffle' : 'play',
        item,
    );

    const handleContextMenu = (event: MouseEvent<HTMLAnchorElement>) => {
        event.preventDefault();
        event.stopPropagation();
        YoutubeChannelContextMenu.call({ event, item, onAction, categories, onAssignCategory });
    };

    const image = (
        <ItemImage
            containerClassName={styles.imageContainer}
            id={item.imageId}
            itemType={LibraryItem.PLAYLIST}
            src={item.imageUrl}
            type="table"
            serverId={BRIDGE_SERVER_ID}
        />
    );

    return (
        <MotionLink
            {...animationProps.fadeIn}
            animate={isDragging ? 'hidden' : 'show'}
            className={[
                styles.row,
                isDraggedOver ? styles.rowDraggedOver : '',
                isCompact && !iconOnly ? styles.rowCompact : '',
                isHovered && !iconOnly ? styles.rowHover : '',
                iconOnly ? styles.rowIconOnly : '',
            ].filter(Boolean).join(' ')}
            onContextMenu={handleContextMenu}
            onMouseEnter={() => setIsHovered(true)}
            onMouseLeave={() => setIsHovered(false)}
            initial={false}
            ref={dragRef}
            variants={playlistRowDimVariants}
            state={{ item }}
            to={route}
        >
            {iconOnly ? (
                <Tooltip label={item.name} openDelay={0} position="right">
                    <div className={`${styles.iconOnlyImage} ${isActive ? styles.iconOnlyImageActive : ''}`}>
                        {image}
                        {isHovered && (
                            <div className={imageColumnStyles.playButtonOverlay}>
                                <PlayTooltip type={playButtonBehavior}>
                                    <PlayButton
                                        fill
                                        onClick={() => handlePlay(playButtonBehavior)}
                                        onLongPress={() => handlePlay(LONG_PRESS_PLAY_BEHAVIOR[playButtonBehavior])}
                                    />
                                </PlayTooltip>
                            </div>
                        )}
                    </div>
                </Tooltip>
            ) : isCompact ? (
                <>
                    <Text className={`${styles.compactName} ${isActive ? styles.nameActive : ''}`} fw={500} size="md">
                        {item.name}
                    </Text>
                    {isHovered && <ItemRowPlayControls className={`${styles.controls} ${styles.controlsCompact}`} onPlay={handlePlay} />}
                </>
            ) : (
                <>
                    <div className={styles.rowGroup}>
                        {image}
                        <div className={styles.metadata}>
                            <Text className={`${styles.name} ${isActive ? styles.nameActive : ''}`} fw={500} size="md">
                                {item.name}
                            </Text>
                            <div className={styles.metadataGroup}>
                                <div className={`${styles.metadataGroupItem} ${styles.metadataGroupItemNoShrink}`}>
                                    <Icon color="muted" icon="itemSong" size="sm" />
                                    <Text isMuted size="sm">{item.songCount || 0}</Text>
                                </div>
                                {item.youtubeSubscription?.subscriber_count != null && (
                                    <div className={`${styles.metadataGroupItem} ${styles.metadataGroupItemNoShrink}`}>
                                        <Icon color="muted" icon="user" size="sm" />
                                        <Text isMuted size="sm">{Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(item.youtubeSubscription.subscriber_count)}</Text>
                                    </div>
                                )}
                            </div>
                        </div>
                    </div>
                    {isHovered && <ItemRowPlayControls className={styles.controls} onPlay={handlePlay} />}
                </>
            )}
        </MotionLink>
    );
});

const useYoutubeChannelOrder = (subscriptions: YoutubeSubscription[]) => {
    const [savedOrder, setSavedOrder] = useLocalStorage<string[]>({
        defaultValue: [],
        key: YOUTUBE_CHANNEL_ORDER_KEY,
    });

    const channelItems = useMemo(() => {
        const items = subscriptions.map((subscription) => youtubeChannelToListItem(subscription));
        const byId = new Map(items.map((item) => [item.id, item]));
        const ordered = savedOrder.map((id) => byId.get(id)).filter((item): item is YoutubeChannelListItem => !!item);
        const orderedIds = new Set(ordered.map((item) => item.id));
        return [...ordered, ...items.filter((item) => !orderedIds.has(item.id))];
    }, [savedOrder, subscriptions]);

    const handleReorder = useCallback((sourceIds: string[], targetId: string, edge: 'bottom' | 'top' | null) => {
        if (!edge) return;
        const currentIds = channelItems.map((item) => item.id);
        const validSourceIds = sourceIds.filter((id) => currentIds.includes(id));
        const targetIndex = currentIds.indexOf(targetId);
        if (!validSourceIds.length || targetIndex < 0 || validSourceIds.includes(targetId)) return;

        const idsWithoutSources = currentIds.filter((id) => !validSourceIds.includes(id));
        const targetIndexWithoutSources = idsWithoutSources.indexOf(targetId);
        if (targetIndexWithoutSources < 0) return;
        const insertIndex = Math.max(0, Math.min(
            edge === 'top' ? targetIndexWithoutSources : targetIndexWithoutSources + 1,
            idsWithoutSources.length,
        ));
        setSavedOrder([
            ...idsWithoutSources.slice(0, insertIndex),
            ...validSourceIds,
            ...idsWithoutSources.slice(insertIndex),
        ]);
    }, [channelItems, setSavedOrder]);

    return { channelItems, handleReorder };
};

const YoutubeSidebarCategoryGroup = ({
    children,
    collapsed,
    compact = false,
    groupId,
    onToggle,
    title,
}: {
    children: ReactNode;
    collapsed: boolean;
    compact?: boolean;
    groupId: string;
    onToggle: (groupId: string) => void;
    title: string;
}) => (
    <div className={styles.youtubeCategoryGroup}>
        <button
            aria-expanded={!collapsed}
            className={styles.youtubeCategoryHeader}
            onClick={() => onToggle(groupId)}
            type="button"
        >
            <Text className={styles.youtubeCategoryHeaderText} fw={600} isMuted size={compact ? 'xs' : 'sm'} ta={compact ? 'center' : 'left'}>
                {title}
            </Text>
            <Icon icon={collapsed ? 'arrowRightS' : 'arrowDownS'} size="sm" />
        </button>
        <motion.div
            animate={{ height: collapsed ? 0 : 'auto', opacity: collapsed ? 0 : 1 }}
            className={styles.youtubeCategoryCollapse}
            initial={false}
            transition={YOUTUBE_GROUP_TRANSITION}
        >
            {children}
        </motion.div>
    </div>
);

export const SidebarYoutubeList = () => {
    const navigate = useNavigate();
    const location = useLocation();
    const player = usePlayer();
    const data = useYoutubeSidebarData();
    const categoryData = useYoutubeCategories();
    const [groupByCategory] = useLocalStorage<boolean>({ defaultValue: false, key: YOUTUBE_GROUP_BY_CATEGORY_KEY });
    const [disabledCategoryIds] = useLocalStorage<number[]>({ defaultValue: [], key: YOUTUBE_DISABLED_CATEGORY_IDS_KEY });
    const [collapsedCategoryGroups, setCollapsedCategoryGroups] = useLocalStorage<string[]>({ defaultValue: [], key: YOUTUBE_SIDEBAR_COLLAPSED_GROUPS_KEY });
    const toggleCategoryGroup = useCallback((groupId: string) => {
        setCollapsedCategoryGroups((current) => current.includes(groupId)
            ? current.filter((id) => id !== groupId)
            : [...current, groupId]);
    }, [setCollapsedCategoryGroups]);

    const { channelItems, handleReorder } = useYoutubeChannelOrder(data.subscriptions);
    const unassignedChannelItems = channelItems.filter((item) => {
        const categoryId = item.youtubeSubscription?.category_id;
        return !categoryId || disabledCategoryIds.includes(categoryId) || !categoryData.categories.some((category) => category.id === categoryId);
    });

    const assignChannelCategory = useCallback((item: YoutubeChannelListItem, categoryId: number | null) => {
        const subscriptionId = item.youtubeSubscription?.id;
        if (!subscriptionId) return;
        void categoryData.assignCategory(subscriptionId, categoryId).then(() => {
            toast.success({ message: categoryId == null ? `«${item.name}» убран из категории.` : `«${item.name}» перемещён в категорию.` });
        }).catch((error: unknown) => toast.error({ message: error instanceof Error ? error.message : 'Не удалось изменить категорию канала' }));
    }, [categoryData]);
    const categoryMenuProps = {
        categories: categoryData.categories,
        onAssignCategory: assignChannelCategory,
    };

    const playChannel = useCallback(async (item: YoutubeChannelListItem, playType: Play) => {
        try {
            if (!item.youtubeSubscription) return;
            const videos = await loadVideoList(item.youtubeSubscription.id);
            if (!videos.length) {
                toast.info({ message: `В канале «${item.name}» пока нет видео. Нажми «Обновить», чтобы проверить публикации.` });
                return;
            }
            player.addToQueueByData(
                videos.map((video) => youtubeSongForVideo(video, BRIDGE_SERVER_ID)),
                playType,
                undefined,
                null,
                true,
            );
        } catch (error) {
            toast.error({ message: error instanceof Error ? error.message : 'Не удалось добавить видео в очередь' });
        }
    }, [player]);

    const handleAction = useCallback((action: YoutubeChannelAction, item: YoutubeChannelListItem) => {
        const subscription = item.youtubeSubscription;
        switch (action) {
            case 'open-videos':
                navigate(channelRoute(item), { state: { item } });
                break;
            case 'refresh':
                if (subscription) void data.refreshChannel(subscription);
                break;
            case 'refresh-all':
                void data.refreshAll();
                break;
            case 'remove':
                if (subscription) {
                    void data.removeChannel(subscription).then((deleted) => {
                        if (deleted && location.pathname === channelRoute(item)) navigate(AppRoute.YOUTUBE);
                    });
                }
                break;
            case 'open':
                if (subscription) {
                    const url = subscription.external_id.startsWith('UC')
                        ? `https://www.youtube.com/channel/${subscription.external_id}`
                        : `https://www.youtube.com/${subscription.external_id.replace(/^\//, '')}`;
                    window.open(url, '_blank', 'noopener,noreferrer');
                }
                break;
            case 'info':
                openModal({
                    children: <YoutubeInfoModal data={{ ...item, subscription: subscription || null }} />,
                    size: 'lg',
                    title: item.name,
                });
                break;
            case 'play': void playChannel(item, Play.NOW); break;
            case 'next': void playChannel(item, Play.NEXT); break;
            case 'last': void playChannel(item, Play.LAST); break;
            case 'shuffle': void playChannel(item, Play.SHUFFLE); break;
        }
    }, [data, location.pathname, navigate, playChannel]);

    const openConnectModal = () => openYoutubeConnectChannelModal(data.connectChannel);

    return (
        <>
            <Divider my="xs" />
            <Accordion.Item value="youtube">
                <Accordion.Control component="div" role="button" style={{ userSelect: 'none' }}>
                    <Group gap="xs" justify="space-between" pr="var(--theme-spacing-md)" wrap="nowrap">
                        <Text className={styles.name} fw={500}>YouTube</Text>
                        <Group gap="xs" wrap="nowrap">
                            <YoutubeRefreshButton
                                loading={data.refreshing}
                                onQuickRefresh={() => void data.refreshAll(false)}
                                onFullRefresh={() => void data.refreshAll(true)}
                                size="xs"
                            />
                            <ActionIcon
                                icon="add"
                                iconProps={{ size: 'lg' }}
                                onClick={(event) => { event.stopPropagation(); openConnectModal(); }}
                                size="xs"
                                tooltip={{ label: 'Подключить канал' }}
                                variant="subtle"
                            />
                            <ActionIcon
                                component={Link}
                                icon="list"
                                iconProps={{ size: 'lg' }}
                                onClick={(event) => event.stopPropagation()}
                                size="xs"
                                to={AppRoute.YOUTUBE}
                                tooltip={{ label: 'Просмотреть каналы' }}
                                variant="subtle"
                            />
                        </Group>
                    </Group>
                </Accordion.Control>
                <Accordion.Panel className={styles.panel}>
                    {data.loading ? <Text isMuted size="sm">Загрузка каналов…</Text> : null}
                    {data.loadError && <Text c="red" size="sm">Не удалось загрузить каналы: {data.loadError}</Text>}
                    {groupByCategory ? (
                        <>
                            {categoryData.categories.filter((category) => !disabledCategoryIds.includes(category.id)).map((category) => {
                                const items = channelItems.filter((item) => item.youtubeSubscription?.category_id === category.id);
                                if (!items.length) return null;
                                const groupId = `category-${category.id}`;
                                return (
                                    <YoutubeSidebarCategoryGroup collapsed={collapsedCategoryGroups.includes(groupId)} groupId={groupId} key={groupId} onToggle={toggleCategoryGroup} title={category.name}>
                                        {items.map((item) => <YoutubeSidebarRow {...categoryMenuProps} item={item} key={item.id} onAction={handleAction} onReorder={handleReorder} />)}
                                    </YoutubeSidebarCategoryGroup>
                                );
                            })}
                            {unassignedChannelItems.length > 0 && (
                                <YoutubeSidebarCategoryGroup collapsed={collapsedCategoryGroups.includes('category-unassigned')} groupId="category-unassigned" onToggle={toggleCategoryGroup} title="Без категории">
                                    {unassignedChannelItems.map((item) => <YoutubeSidebarRow {...categoryMenuProps} item={item} key={item.id} onAction={handleAction} onReorder={handleReorder} />)}
                                </YoutubeSidebarCategoryGroup>
                            )}
                        </>
                    ) : channelItems.map((item) => (
                        <YoutubeSidebarRow {...categoryMenuProps} item={item} key={item.id} onAction={handleAction} onReorder={handleReorder} />
                    ))}
                    {!data.loading && !data.loadError && channelItems.length === 0 && (
                        <Text isMuted size="sm">Каналы не подключены. Нажми «+», чтобы добавить канал.</Text>
                    )}
                </Accordion.Panel>
            </Accordion.Item>
        </>
    );
};

export const MobileSidebarYoutubeList = SidebarYoutubeList;

export const CollapsedSidebarYoutubeList = () => {
    const [isOpen, setIsOpen] = useState(true);
    const navigate = useNavigate();
    const location = useLocation();
    const player = usePlayer();
    const data = useYoutubeSidebarData();
    const categoryData = useYoutubeCategories();
    const [groupByCategory] = useLocalStorage<boolean>({ defaultValue: false, key: YOUTUBE_GROUP_BY_CATEGORY_KEY });
    const [disabledCategoryIds] = useLocalStorage<number[]>({ defaultValue: [], key: YOUTUBE_DISABLED_CATEGORY_IDS_KEY });
    const [collapsedCategoryGroups, setCollapsedCategoryGroups] = useLocalStorage<string[]>({ defaultValue: [], key: YOUTUBE_SIDEBAR_COLLAPSED_GROUPS_KEY });
    const toggleCategoryGroup = useCallback((groupId: string) => {
        setCollapsedCategoryGroups((current) => current.includes(groupId)
            ? current.filter((id) => id !== groupId)
            : [...current, groupId]);
    }, [setCollapsedCategoryGroups]);
    const { channelItems, handleReorder } = useYoutubeChannelOrder(data.subscriptions);
    const unassignedChannelItems = channelItems.filter((item) => {
        const categoryId = item.youtubeSubscription?.category_id;
        return !categoryId || disabledCategoryIds.includes(categoryId) || !categoryData.categories.some((category) => category.id === categoryId);
    });
    const assignChannelCategory = useCallback((item: YoutubeChannelListItem, categoryId: number | null) => {
        const subscriptionId = item.youtubeSubscription?.id;
        if (!subscriptionId) return;
        void categoryData.assignCategory(subscriptionId, categoryId).catch((error: unknown) => toast.error({ message: error instanceof Error ? error.message : 'Не удалось изменить категорию канала' }));
    }, [categoryData]);
    const categoryMenuProps = {
        categories: categoryData.categories,
        onAssignCategory: assignChannelCategory,
    };

    const playChannel = useCallback(async (item: YoutubeChannelListItem, playType: Play) => {
        try {
            if (!item.youtubeSubscription) return;
            const videos = await loadVideoList(item.youtubeSubscription.id);
            if (!videos.length) return toast.info({ message: `В канале «${item.name}» пока нет видео.` });
            player.addToQueueByData(videos.map((video) => youtubeSongForVideo(video, BRIDGE_SERVER_ID)), playType, undefined, null, true);
        } catch (error) {
            toast.error({ message: error instanceof Error ? error.message : 'Не удалось добавить видео в очередь' });
        }
    }, [player]);

    const handleAction = useCallback((action: YoutubeChannelAction, item: YoutubeChannelListItem) => {
        const subscription = item.youtubeSubscription;
        switch (action) {
            case 'open-videos': navigate(channelRoute(item), { state: { item } }); break;
            case 'refresh': if (subscription) void data.refreshChannel(subscription); break;
            case 'refresh-all': void data.refreshAll(); break;
            case 'remove':
                if (subscription) {
                    void data.removeChannel(subscription).then((deleted) => {
                        if (deleted && location.pathname === channelRoute(item)) navigate(AppRoute.YOUTUBE);
                    });
                }
                break;
            case 'open':
                if (subscription) window.open(
                    subscription.external_id.startsWith('UC') ? `https://www.youtube.com/channel/${subscription.external_id}` : `https://www.youtube.com/${subscription.external_id.replace(/^\//, '')}`,
                    '_blank', 'noopener,noreferrer',
                );
                break;
            case 'info':
                openModal({
                    children: <YoutubeInfoModal data={{ ...item, subscription: subscription || null }} />,
                    size: 'lg',
                    title: item.name,
                });
                break;
            case 'play': void playChannel(item, Play.NOW); break;
            case 'next': void playChannel(item, Play.NEXT); break;
            case 'last': void playChannel(item, Play.LAST); break;
            case 'shuffle': void playChannel(item, Play.SHUFFLE); break;
        }
    }, [data, location.pathname, navigate, playChannel]);

    return (
        <div className={styles.collapsedList}>
            <Divider mx="md" />
            <Link className={styles.collapsedHeader} to={AppRoute.YOUTUBE}>
                <Text className={collapsedSidebarItemStyles.textWrapper} fw="600" isMuted size="xs">YouTube</Text>
            </Link>
            <Group gap="xs" justify="center" wrap="nowrap">
                <ActionIcon
                    icon={isOpen ? 'arrowUpS' : 'arrowDownS'}
                    onClick={() => setIsOpen((open) => !open)}
                    size="xs"
                    tooltip={{ label: isOpen ? 'Свернуть' : 'Развернуть' }}
                    variant="subtle"
                />
                <YoutubeRefreshButton loading={data.refreshing} onQuickRefresh={() => void data.refreshAll(false)} onFullRefresh={() => void data.refreshAll(true)} size="xs" />
                <ActionIcon icon="add" onClick={() => openYoutubeConnectChannelModal(data.connectChannel)} size="xs" tooltip={{ label: 'Подключить канал' }} variant="subtle" />
                <ActionIcon component={Link} icon="list" to={AppRoute.YOUTUBE} size="xs" tooltip={{ label: 'Просмотреть каналы' }} variant="subtle" />
            </Group>
            {isOpen && (groupByCategory ? (
                <>
                    {categoryData.categories.filter((category) => !disabledCategoryIds.includes(category.id)).map((category) => {
                        const items = channelItems.filter((item) => item.youtubeSubscription?.category_id === category.id);
                        if (!items.length) return null;
                        const groupId = `category-${category.id}`;
                        return (
                            <YoutubeSidebarCategoryGroup collapsed={collapsedCategoryGroups.includes(groupId)} compact groupId={groupId} key={groupId} onToggle={toggleCategoryGroup} title={category.name}>
                                {items.map((item) => <YoutubeSidebarRow {...categoryMenuProps} iconOnly item={item} key={item.id} onAction={handleAction} onReorder={handleReorder} />)}
                            </YoutubeSidebarCategoryGroup>
                        );
                    })}
                    {unassignedChannelItems.length > 0 && (
                        <YoutubeSidebarCategoryGroup collapsed={collapsedCategoryGroups.includes('category-unassigned')} compact groupId="category-unassigned" onToggle={toggleCategoryGroup} title="Без категории">
                            {unassignedChannelItems.map((item) => <YoutubeSidebarRow {...categoryMenuProps} iconOnly item={item} key={item.id} onAction={handleAction} onReorder={handleReorder} />)}
                        </YoutubeSidebarCategoryGroup>
                    )}
                </>
            ) : channelItems.map((item) => (
                <YoutubeSidebarRow {...categoryMenuProps} iconOnly item={item} key={item.id} onAction={handleAction} onReorder={handleReorder} />
            )))}
        </div>
    );
};
