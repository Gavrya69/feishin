import { useMemo } from 'react';
import type { ComponentProps, ReactNode } from 'react';

import { useItemListColumnReorder } from '/@/renderer/components/item-list/helpers/use-item-list-column-reorder';
import { useItemListColumnResize } from '/@/renderer/components/item-list/helpers/use-item-list-column-resize';
import { useItemListScrollPersist } from '/@/renderer/components/item-list/helpers/use-item-list-scroll-persist';
import { ItemGridList } from '/@/renderer/components/item-list/item-grid-list/item-grid-list';
import { ItemTableList } from '/@/renderer/components/item-list/item-table-list/item-table-list';
import { ItemListWithPagination } from '/@/renderer/components/item-list/item-list-pagination/item-list-pagination';
import { useItemListPagination } from '/@/renderer/components/item-list/item-list-pagination/use-item-list-pagination';
import {
    ItemTableListColumn as SharedTableColumn,
    TableColumnTextContainer,
} from '/@/renderer/components/item-list/item-table-list/item-table-list-column';
import { useGridRows } from '/@/renderer/components/item-list/helpers/use-grid-rows';
import { ItemControls } from '/@/renderer/components/item-list/types';
import { useGeneralSettings, useListSettings, usePlayerSong } from '/@/renderer/store';
import { LibraryItem } from '/@/shared/types/domain-types';
import { ItemListKey, ListDisplayType, ListPaginationType, TableColumn } from '/@/shared/types/types';
import { useYoutubeTableActions } from '/@/renderer/features/youtube/youtube-table-context';
import { Icon } from '/@/shared/components/icon/icon';
import { ActionIcon } from '/@/shared/components/action-icon/action-icon';
import { Rating } from '/@/shared/components/rating/rating';
import { openModal } from '/@/shared/components/modal/modal';
import { YOUTUBE_BRIDGE_SERVER_ID, YoutubeSong, YoutubeVideoData } from '/@/renderer/features/youtube/youtube-types';
import { YOUTUBE_SONG_TABLE_COLUMNS } from '/@/renderer/components/item-list/item-table-list/default-columns';
import { useItemDragDropState } from '/@/renderer/components/item-list/item-table-list/hooks/use-item-drag-drop-state';

const formatBytes = (value: number) => {
    if (value < 1024) return `${value} B`;
    const units = ['KB', 'MB', 'GB', 'TB'];
    let amount = value / 1024;
    let index = 0;
    while (amount >= 1024 && index < units.length - 1) { amount /= 1024; index += 1; }
    return `${amount.toFixed(amount >= 10 ? 0 : 1)} ${units[index]}`;
};

const formatDuration = (value?: number | null) => {
    if (value == null || !Number.isFinite(value)) return '—';
    const seconds = Math.floor(value);
    return `${Math.floor(seconds / 3600) ? `${Math.floor(seconds / 3600)}:` : ''}${String(Math.floor((seconds % 3600) / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
};

const CUSTOM_COLUMNS = new Set<TableColumn>([
    TableColumn.YOUTUBE_WATCHED,
    TableColumn.YOUTUBE_RESUME,
    TableColumn.YOUTUBE_CACHE,
    TableColumn.YOUTUBE_URL,
    TableColumn.YOUTUBE_VIEWS,
    TableColumn.USER_FAVORITE,
    TableColumn.USER_RATING,
    TableColumn.BIT_RATE,
    TableColumn.SIZE,
    TableColumn.COMMENT,
    TableColumn.TITLE,
]);

type SharedColumnProps = ComponentProps<typeof SharedTableColumn>;

const YoutubeCustomTableColumn = ({ column, ...props }: SharedColumnProps & { column: TableColumn }) => {
    const actions = useYoutubeTableActions();
    const isDataRow = props.enableHeader ? props.rowIndex > 0 : true;
    const row = isDataRow
        ? (props.getRowItem?.(props.rowIndex) ?? props.data[props.rowIndex]) as YoutubeSong | undefined
        : undefined;
    const { dragRef, isDraggedOver, isDragging } = useItemDragDropState({
        enableDrag: !!props.enableDrag,
        internalState: props.internalState,
        isDataRow,
        item: row,
        itemType: props.itemType,
        playerContext: props.playerContext,
        playlistId: props.playlistId,
    });
    const dragProps = { dragRef: isDataRow ? dragRef : null, isDraggedOver, isDragging };
    const video = row?.youtubeData;
    if (!row || !video) return <SharedTableColumn {...props} columnType={column} />;

    let content: ReactNode = [TableColumn.COMMENT, TableColumn.YOUTUBE_WATCHED, TableColumn.YOUTUBE_RESUME].includes(column) ? null : '—';
    if (column === TableColumn.USER_FAVORITE) {
        content = (
            <ActionIcon
                aria-label={`Favorite: ${video.title}`}
                className={video.favorite ? undefined : 'hover-only'}
                icon="favorite"
                iconProps={{ color: video.favorite ? 'primary' : 'muted', fill: video.favorite ? 'primary' : undefined, size: 'md' }}
                onClick={(event) => {
                    event.stopPropagation();
                    event.preventDefault();
                    actions?.setFavorite(video, !video.favorite);
                }}
                onDoubleClick={(event) => {
                    event.stopPropagation();
                    event.preventDefault();
                }}
                size="xs"
                variant="subtle"
            />
        );
    } else if (column === TableColumn.TITLE) {
        const unavailable = video.cache.status === 'unavailable' || /video unavailable|video is not available|this video is not available/i.test(video.cache.error || '');
        content = <span style={{ alignItems: 'center', display: 'inline-flex', gap: 7, minWidth: 0 }} title={unavailable ? `Недоступно на YouTube: ${video.cache.error || 'видео недоступно'}` : video.title}>
            {unavailable && <Icon color="error" icon="error" size="md" />}
            <span style={{ color: unavailable ? 'var(--mantine-color-red-6)' : undefined, overflow: 'hidden', textOverflow: 'ellipsis' }}>{video.title}</span>
        </span>;
    } else if (column === TableColumn.USER_RATING) {
        content = (
            <Rating
                aria-label={`Rating: ${video.title}`}
                className={video.rating ? undefined : 'hover-only-flex'}
                onChange={(rating) => actions?.setRating(video, rating)}
                size="xs"
                value={video.rating || 0}
            />
        );
    } else if (column === TableColumn.YOUTUBE_WATCHED) {
        content = video.watched
            ? <span aria-label={`Прослушано: ${video.title}`} title="Прослушано"><Icon color="primary" icon="check" size="lg" /></span>
            : null;
    } else if (column === TableColumn.YOUTUBE_RESUME) {
        content = video.watched ? '' : video.resume_seconds ? formatDuration(video.resume_seconds) : '';
    } else if (column === TableColumn.COMMENT) {
        const description = video.description || '';
        content = description ? <button onClick={(event) => {
            event.stopPropagation();
            openModal({
                children: <div style={{ maxHeight: '65vh', overflow: 'auto', overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}>{description}</div>,
                size: 'lg',
                title: `${row.name} — Note`,
            });
        }} style={{ background: 'transparent', border: 0, color: 'inherit', cursor: 'pointer', maxWidth: 180, overflow: 'hidden', padding: 0, textAlign: 'left', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title="Раскрыть описание" type="button">{description}</button> : null;
    } else if (column === TableColumn.YOUTUBE_CACHE) {
        const busy = video.cache.status === 'queued' || video.cache.status === 'downloading';
        content = <button aria-label={video.cache.cached ? `Remove cache: ${video.title}` : `Cache: ${video.title}`} disabled={busy} onClick={(event) => { event.stopPropagation(); if (video.cache.cached) actions?.removeCachedVideo(video); else actions?.cacheVideo(video); }} style={{ background: 'transparent', border: 0, color: 'inherit', cursor: busy ? 'wait' : 'pointer', padding: '2px 6px' }} type="button">{busy ? '…' : <Icon icon={video.cache.cached ? 'delete' : 'download'} />}</button>;
    } else if (column === TableColumn.YOUTUBE_VIEWS) {
        content = video.view_count == null ? '—' : new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(video.view_count);
    } else if (column === TableColumn.YOUTUBE_URL) {
        content = <a aria-label={`Open YouTube: ${video.title}`} href={video.url} onClick={(event) => event.stopPropagation()} rel="noreferrer" target="_blank"><Icon icon="externalLink" /></a>;
    } else if (column === TableColumn.BIT_RATE) {
        const bitrate = video.audio_bitrate ?? video.cache.audio_bitrate;
        content = bitrate ? `${Math.round(bitrate / 1000)} kbps` : '';
    } else if (column === TableColumn.SIZE) {
        content = video.cache.cached ? formatBytes(video.cache.file_size || 0) : '';
    }

    return <TableColumnTextContainer {...props} {...dragProps} controls={props.controls as ItemControls} type={column}>{content}</TableColumnTextContainer>;
};

const YoutubeTableColumn = (props: SharedColumnProps) => {
    const column = props.columnType ?? (props.columns[props.columnIndex].id as TableColumn);
    if (!CUSTOM_COLUMNS.has(column) || (props.enableHeader && props.rowIndex === 0)) {
        return <SharedTableColumn {...props} />;
    }
    return <YoutubeCustomTableColumn {...props} column={column} />;
};

interface YoutubeVideoListProps {
    controls: Partial<ItemControls>;
    onLoadMore?: () => void;
    hasMore?: boolean;
    loadingMore?: boolean;
    songs: YoutubeSong[];
}

export const YoutubeVideoList = ({ controls, onLoadMore, hasMore = false, loadingMore = false, songs }: YoutubeVideoListProps) => {
    const settings = useListSettings(ItemListKey.YOUTUBE_SONG);
    const currentSong = usePlayerSong();
    const activeRowId = currentSong?._serverId === YOUTUBE_BRIDGE_SERVER_ID ? currentSong.id : undefined;
    const { currentPage, onChange: onPageChange } = useItemListPagination();
    const isPaginated = settings.pagination === ListPaginationType.PAGINATED;
    const pageCount = Math.max(1, Math.ceil(songs.length / settings.itemsPerPage));
    const pageIndex = Math.min(currentPage, pageCount - 1);
    const handlePageChange = (page: number) => {
        onPageChange(page);
        if (hasMore && !loadingMore && page >= Math.floor(Math.max(0, songs.length - 1) / settings.itemsPerPage)) onLoadMore?.();
    };
    const dataToRender = useMemo(() => isPaginated ? songs.slice(pageIndex * settings.itemsPerPage, (pageIndex + 1) * settings.itemsPerPage) : songs, [pageIndex, isPaginated, settings.itemsPerPage, songs]);
    const rows = useGridRows(LibraryItem.SONG, ItemListKey.YOUTUBE_SONG, settings.grid.size);
    const { enableGridMultiSelect } = useGeneralSettings();
    const { handleColumnReordered } = useItemListColumnReorder({ itemListKey: ItemListKey.YOUTUBE_SONG });
    const { handleColumnResized } = useItemListColumnResize({ itemListKey: ItemListKey.YOUTUBE_SONG });
    const { handleOnScrollEnd, scrollOffset } = useItemListScrollPersist({ enabled: true });

    const columns = useMemo(() => {
        const defaults = YOUTUBE_SONG_TABLE_COLUMNS.map((column) => ({
            align: column.align, autoSize: column.autoSize, id: column.value,
            isEnabled: column.isEnabled, pinned: column.pinned, width: column.width,
        }));
        const existing = new Set(settings.table.columns.map((column) => column.id));
        return [...settings.table.columns, ...defaults.filter((column) => !existing.has(column.id))];
    }, [settings.table.columns]);

    if (settings.display === ListDisplayType.GRID) {
        const grid = (
            <ItemGridList
                data={dataToRender}
                enableMultiSelect={enableGridMultiSelect}
                gap={settings.grid.itemGap}
                initialTop={{ to: scrollOffset ?? 0, type: 'offset' }}
                itemsPerRow={settings.grid.itemsPerRowEnabled ? settings.grid.itemsPerRow : undefined}
                itemType={LibraryItem.PLAYLIST_SONG}
                onScrollEnd={(offset, direction) => {
                    handleOnScrollEnd(offset);
                    if (!isPaginated && direction === 'down') onLoadMore?.();
                }}
                overrideControls={controls}
                rows={rows}
                size={settings.grid.size}
            />
        );
        return isPaginated ? <ItemListWithPagination currentPage={pageIndex} itemsPerPage={settings.itemsPerPage} onChange={handlePageChange} pageCount={pageCount} totalItemCount={songs.length}>{grid}</ItemListWithPagination> : grid;
    }

    const table = (
        <ItemTableList
            activeRowId={activeRowId}
            autoFitColumns={settings.table.autoFitColumns}
            CellComponent={YoutubeTableColumn}
            columns={columns}
            data={dataToRender}
            startRowIndex={isPaginated ? pageIndex * settings.itemsPerPage : undefined}
            enableAlternateRowColors={settings.table.enableAlternateRowColors}
            enableHeader={settings.table.enableHeader}
            enableHorizontalBorders={settings.table.enableHorizontalBorders}
            enableRowHoverHighlight={settings.table.enableRowHoverHighlight}
            enableVerticalBorders={settings.table.enableVerticalBorders}
            getRowId={(item) => (item as YoutubeSong).id}
            initialTop={{ to: scrollOffset ?? 0, type: 'offset' }}
            enableExpansion={false}
            itemType={LibraryItem.PLAYLIST_SONG}
            onColumnReordered={handleColumnReordered}
            onColumnResized={handleColumnResized}
            onScrollEnd={(offset) => {
                handleOnScrollEnd(offset);
                if (!isPaginated) onLoadMore?.();
            }}
            overrideControls={controls}
            size={settings.table.size}
        />
    );
    return isPaginated ? <ItemListWithPagination currentPage={pageIndex} itemsPerPage={settings.itemsPerPage} onChange={handlePageChange} pageCount={pageCount} totalItemCount={songs.length}>{table}</ItemListWithPagination> : table;
};

export const youtubeSongForVideo = (video: YoutubeVideoData, serverId: string): YoutubeSong => {
    const now = new Date().toISOString();
    const publishedAt = video.published_at || null;
    return {
        _itemType: LibraryItem.SONG,
        _serverId: serverId,
        _serverType: 'navidrome' as any,
        id: video.id,
        name: video.title,
        sortName: video.title,
        album: video.channel_title || 'YouTube',
        albumId: `youtube:${video.subscription_id ?? 'channel'}`,
        albumArtistName: video.channel_title || 'YouTube',
        albumArtists: [],
        artistName: video.channel_title || 'YouTube',
        artists: [],
        bitDepth: video.audio_bit_depth ?? video.cache.audio_bit_depth ?? null,
        bitRate: video.audio_bitrate ?? video.cache.audio_bitrate ?? 0,
        blurHash: null,
        bpm: video.bpm ?? video.cache.bpm ?? null,
        channels: video.audio_channels ?? video.cache.audio_channels ?? null,
        codec: video.audio_codec ?? video.cache.audio_codec ?? video.cache.container ?? null,
        comment: video.description || null,
        compilation: false,
        container: video.cache.container || null,
        createdAt: video.date_added || '', 
        date: publishedAt,
        discNumber: 1,
        discSubtitle: null,
        duration: video.duration_seconds != null && video.duration_seconds > 0 ? video.duration_seconds * 1000 : 0,
        explicitStatus: null,
        folderId: null,
        gain: null,
        genres: [],
        imageId: null,
        imageUrl: video.thumbnail || `https://i.ytimg.com/vi/${video.id}/hqdefault.jpg`,
        lastPlayedAt: video.last_played_at || null,
        libraryId: null,
        libraryName: 'YouTube',
        lyrics: null,
        mbzAlbumId: null,
        mbzAlbumType: null,
        mbzRecordingId: null,
        mbzReleaseGroupId: null,
        mbzTrackId: null,
        missing: false,
        originalDate: publishedAt,
        originalYear: publishedAt ? Number(publishedAt.slice(0, 4)) || null : null,
        participants: null,
        path: video.cache.path || null,
        peak: null,
        playCount: video.play_count || 0,
        youtubeViews: video.view_count ?? null,
        releaseDate: publishedAt,
        releaseYear: publishedAt ? Number(publishedAt.slice(0, 4)) || null : null,
        sampleRate: video.sample_rate ?? video.cache.sample_rate ?? null,
        size: video.cache.cached ? video.cache.file_size || 0 : 0,
        tags: { source: ['YouTube'] },
        thumbHash: null,
        trackNumber: 0,
        trackSubtitle: null,
        updatedAt: now,
        userFavorite: !!video.favorite,
        userRating: video.rating ?? null,
        rating: video.rating ?? null,
        year: publishedAt ? Number(publishedAt.slice(0, 4)) || null : null,
        youtubeData: video,
    } as YoutubeSong;
};
