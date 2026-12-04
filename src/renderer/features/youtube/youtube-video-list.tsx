import { useMemo } from 'react';
import type { ComponentProps, ReactNode } from 'react';

import { useItemListColumnReorder } from '/@/renderer/components/item-list/helpers/use-item-list-column-reorder';
import { useItemListColumnResize } from '/@/renderer/components/item-list/helpers/use-item-list-column-resize';
import { useItemListScrollPersist } from '/@/renderer/components/item-list/helpers/use-item-list-scroll-persist';
import { ItemGridList } from '/@/renderer/components/item-list/item-grid-list/item-grid-list';
import { ItemTableList } from '/@/renderer/components/item-list/item-table-list/item-table-list';
import {
    ItemTableListColumn as SharedTableColumn,
    TableColumnTextContainer,
} from '/@/renderer/components/item-list/item-table-list/item-table-list-column';
import { useGridRows } from '/@/renderer/components/item-list/helpers/use-grid-rows';
import { ItemControls } from '/@/renderer/components/item-list/types';
import { useGeneralSettings, useListSettings } from '/@/renderer/store';
import { LibraryItem } from '/@/shared/types/domain-types';
import { ItemListKey, ListDisplayType, TableColumn } from '/@/shared/types/types';
import { useYoutubeTableActions } from '/@/renderer/features/youtube/youtube-table-context';
import { YoutubeSong, YoutubeVideoData } from '/@/renderer/features/youtube/youtube-types';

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
]);

type SharedColumnProps = ComponentProps<typeof SharedTableColumn>;

const YoutubeTableColumn = (props: SharedColumnProps) => {
    const actions = useYoutubeTableActions();
    const column = props.columnType ?? (props.columns[props.columnIndex].id as TableColumn);
    if (!CUSTOM_COLUMNS.has(column) || (props.enableHeader && props.rowIndex === 0)) {
        return <SharedTableColumn {...props} />;
    }

    const row = (props.getRowItem?.(props.rowIndex) ?? props.data[props.rowIndex]) as YoutubeSong | undefined;
    const video = row?.youtubeData;
    if (!row || !video) return <SharedTableColumn {...props} />;

    let content: ReactNode = '—';
    if (column === TableColumn.YOUTUBE_WATCHED) {
        content = (
            <input
                aria-label={`Прослушано: ${video.title}`}
                checked={!!video.watched}
                onChange={(event) => actions?.setWatched(video, event.currentTarget.checked)}
                onClick={(event) => event.stopPropagation()}
                type="checkbox"
            />
        );
    } else if (column === TableColumn.YOUTUBE_RESUME) {
        content = formatDuration(video.resume_seconds);
    } else if (column === TableColumn.YOUTUBE_CACHE) {
        const busy = video.cache.status === 'queued' || video.cache.status === 'downloading';
        content = (
            <button
                disabled={busy}
                onClick={(event) => {
                    event.stopPropagation();
                    if (video.cache.cached) actions?.removeCachedVideo(video);
                    else actions?.cacheVideo(video);
                }}
                style={{ background: 'transparent', border: 0, color: 'inherit', cursor: busy ? 'wait' : 'pointer', padding: '2px 6px' }}
                type="button"
            >
                {video.cache.cached ? 'В кэше' : busy ? 'Загрузка…' : 'В кэш'}
            </button>
        );
    } else if (column === TableColumn.YOUTUBE_VIEWS) {
        content = video.view_count == null ? '—' : new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(video.view_count);
    } else if (column === TableColumn.YOUTUBE_URL) {
        content = (
            <a href={video.url} onClick={(event) => event.stopPropagation()} rel="noreferrer" target="_blank">
                Открыть видео
            </a>
        );
    }

    return (
        <TableColumnTextContainer {...props} controls={props.controls as ItemControls} type={column}>
            {content}
        </TableColumnTextContainer>
    );
};

interface YoutubeVideoListProps {
    controls: Partial<ItemControls>;
    songs: YoutubeSong[];
}

export const YoutubeVideoList = ({ controls, songs }: YoutubeVideoListProps) => {
    const settings = useListSettings(ItemListKey.YOUTUBE_SONG);
    const rows = useGridRows(LibraryItem.SONG, ItemListKey.YOUTUBE_SONG, settings.grid.size);
    const { enableGridMultiSelect } = useGeneralSettings();
    const { handleColumnReordered } = useItemListColumnReorder({ itemListKey: ItemListKey.YOUTUBE_SONG });
    const { handleColumnResized } = useItemListColumnResize({ itemListKey: ItemListKey.YOUTUBE_SONG });
    const { handleOnScrollEnd, scrollOffset } = useItemListScrollPersist({ enabled: true });

    const columns = useMemo(() => settings.table.columns, [settings.table.columns]);

    if (settings.display === ListDisplayType.GRID) {
        return (
            <ItemGridList
                data={songs}
                enableMultiSelect={enableGridMultiSelect}
                gap={settings.grid.itemGap}
                initialTop={{ to: scrollOffset ?? 0, type: 'offset' }}
                itemsPerRow={settings.grid.itemsPerRowEnabled ? settings.grid.itemsPerRow : undefined}
                itemType={LibraryItem.PLAYLIST_SONG}
                onScrollEnd={(offset) => handleOnScrollEnd(offset)}
                overrideControls={controls}
                rows={rows}
                size={settings.grid.size}
            />
        );
    }

    return (
        <ItemTableList
            autoFitColumns={settings.table.autoFitColumns}
            CellComponent={YoutubeTableColumn}
            columns={columns}
            data={songs}
            enableAlternateRowColors={settings.table.enableAlternateRowColors}
            enableHeader={settings.table.enableHeader}
            enableHorizontalBorders={settings.table.enableHorizontalBorders}
            enableRowHoverHighlight={settings.table.enableRowHoverHighlight}
            enableVerticalBorders={settings.table.enableVerticalBorders}
            getRowId={(item) => (item as YoutubeSong).id}
            initialTop={{ to: scrollOffset ?? 0, type: 'offset' }}
            itemType={LibraryItem.PLAYLIST_SONG}
            onColumnReordered={handleColumnReordered}
            onColumnResized={handleColumnResized}
            onScrollEnd={handleOnScrollEnd}
            overrideControls={controls}
            size={settings.table.size}
        />
    );
};

export const youtubeSongForVideo = (video: YoutubeVideoData, serverId: string): YoutubeSong => {
    const now = new Date().toISOString();
    const publishedAt = video.published_at || now;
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
        bitDepth: null,
        bitRate: 0,
        blurHash: null,
        bpm: null,
        channels: null,
        codec: 'opus',
        comment: null,
        compilation: false,
        container: 'webm',
        createdAt: publishedAt,
        date: publishedAt,
        discNumber: 1,
        discSubtitle: null,
        duration: video.duration_seconds || 0,
        explicitStatus: null,
        folderId: null,
        gain: null,
        genres: [],
        imageId: null,
        imageUrl: video.thumbnail || `https://i.ytimg.com/vi/${video.id}/hqdefault.jpg`,
        lastPlayedAt: video.resume_seconds ? new Date(Date.now() - video.resume_seconds * 1000).toISOString() : null,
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
        originalYear: Number(publishedAt.slice(0, 4)) || null,
        participants: null,
        path: video.url,
        peak: null,
        playCount: video.view_count || 0,
        releaseDate: publishedAt,
        releaseYear: Number(publishedAt.slice(0, 4)) || null,
        sampleRate: null,
        size: video.cache.file_size || 0,
        tags: { source: ['YouTube'] },
        thumbHash: null,
        trackNumber: 0,
        trackSubtitle: null,
        updatedAt: now,
        userFavorite: !!video.watched,
        userRating: null,
        year: Number(publishedAt.slice(0, 4)) || null,
        youtubeData: video,
    } as YoutubeSong;
};
