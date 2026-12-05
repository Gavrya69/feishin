import { useMemo } from 'react';
import type { ComponentProps } from 'react';
import { Link } from 'react-router';

import { useItemListColumnReorder } from '/@/renderer/components/item-list/helpers/use-item-list-column-reorder';
import { useItemListColumnResize } from '/@/renderer/components/item-list/helpers/use-item-list-column-resize';
import { useItemListScrollPersist } from '/@/renderer/components/item-list/helpers/use-item-list-scroll-persist';
import { useGridRows } from '/@/renderer/components/item-list/helpers/use-grid-rows';
import { ItemGridList } from '/@/renderer/components/item-list/item-grid-list/item-grid-list';
import {
    ItemTableListColumn as SharedTableColumn,
    TableColumnTextContainer,
} from '/@/renderer/components/item-list/item-table-list/item-table-list-column';
import { ItemTableList } from '/@/renderer/components/item-list/item-table-list/item-table-list';
import { ItemControls } from '/@/renderer/components/item-list/types';
import { useGeneralSettings, useListSettings } from '/@/renderer/store';
import { Text } from '/@/shared/components/text/text';
import { LibraryItem } from '/@/shared/types/domain-types';
import { ItemListKey, ListDisplayType, TableColumn } from '/@/shared/types/types';
import { YOUTUBE_CHANNEL_TABLE_COLUMNS } from '/@/renderer/components/item-list/item-table-list/default-columns';
import { YoutubeChannelListItem } from '/@/renderer/features/youtube/youtube-types';

const SharedColumn = SharedTableColumn;
type SharedColumnProps = ComponentProps<typeof SharedColumn>;

const YoutubeChannelTableColumn = (props: SharedColumnProps) => {
    const column = props.columnType ?? (props.columns[props.columnIndex].id as TableColumn);
    const row = (props.getRowItem?.(props.rowIndex) ?? props.data[props.rowIndex]) as
        | YoutubeChannelListItem
        | undefined;

    if (props.enableHeader && props.rowIndex === 0) {
        if (column === TableColumn.SONG_COUNT) return <TableColumnTextContainer {...props} type={column}>VIDEO</TableColumnTextContainer>;
        return <SharedTableColumn {...props} />;
    }
    if (!row) return <SharedTableColumn {...props} />;

    if (column === TableColumn.SONG_COUNT) {
        const value = row.youtubeAllVideos ? row.songCount : row.youtubeSubscription?.public_video_count;
        return <TableColumnTextContainer {...props} type={column}>{value == null ? '—' : new Intl.NumberFormat(undefined).format(value)}</TableColumnTextContainer>;
    }

    if (column === TableColumn.YOUTUBE_SUBSCRIBERS || column === TableColumn.YOUTUBE_CHANNEL_VIEWS) {
        const value = column === TableColumn.YOUTUBE_SUBSCRIBERS
            ? row.youtubeSubscription?.subscriber_count
            : row.youtubeSubscription?.channel_view_count;
        return <TableColumnTextContainer {...props} type={column}>{value == null ? '—' : new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(value)}</TableColumnTextContainer>;
    }

    if (column === TableColumn.YOUTUBE_CHANNEL_CREATED || column === TableColumn.YOUTUBE_LAST_VIDEO) {
        const value = column === TableColumn.YOUTUBE_CHANNEL_CREATED
            ? row.youtubeSubscription?.channel_created_at
            : row.youtubeSubscription?.last_video_published_at;
        return <TableColumnTextContainer {...props} type={column}>{value ? new Date(value).toLocaleDateString() : '—'}</TableColumnTextContainer>;
    }

    if (column === TableColumn.DURATION) {
        const seconds = row.youtubeSubscription?.known_duration_seconds;
        const value = seconds == null ? null : Math.floor(seconds);
        const formatted = value == null ? '—' : `${Math.floor(value / 3600) ? `${Math.floor(value / 3600)}:` : ''}${String(Math.floor((value % 3600) / 60)).padStart(2, '0')}:${String(value % 60).padStart(2, '0')}`;
        return <TableColumnTextContainer {...props} type={column}>{formatted}</TableColumnTextContainer>;
    }

    if (column !== TableColumn.TITLE) return <SharedTableColumn {...props} />;

    return (
        <TableColumnTextContainer {...props} type={TableColumn.TITLE}>
            <Text
                component={Link}
                isLink
                to={`/youtube/${row.youtubeAllVideos ? 'all' : row.youtubeSubscription?.id ?? row.id.replace(/^youtube:/, '')}`}
                state={{ item: row }}
                draggable={false}
                onDragStart={(event) => event.preventDefault()}
                style={{ display: 'inline-block', width: 'fit-content', maxWidth: '100%', textOverflow: 'ellipsis', verticalAlign: 'middle' }}
            >
                {row.name}
            </Text>
        </TableColumnTextContainer>
    );
};

export interface YoutubeChannelListProps {
    controls: Partial<ItemControls>;
    items: YoutubeChannelListItem[];
}

export const YoutubeChannelList = ({ controls, items }: YoutubeChannelListProps) => {
    const settings = useListSettings(ItemListKey.YOUTUBE_CHANNEL);
    const rows = useGridRows(LibraryItem.PLAYLIST, ItemListKey.YOUTUBE_CHANNEL, settings.grid.size);
    const { enableGridMultiSelect } = useGeneralSettings();
    const { handleColumnReordered } = useItemListColumnReorder({
        itemListKey: ItemListKey.YOUTUBE_CHANNEL,
    });
    const { handleColumnResized } = useItemListColumnResize({
        itemListKey: ItemListKey.YOUTUBE_CHANNEL,
    });
    const { handleOnScrollEnd, scrollOffset } = useItemListScrollPersist({ enabled: true });

    const columns = useMemo(() => {
        const defaults = YOUTUBE_CHANNEL_TABLE_COLUMNS.map((column) => ({
            align: column.align, autoSize: column.autoSize, id: column.value,
            isEnabled: column.isEnabled, pinned: column.pinned, width: column.width,
        }));
        const saved = settings.table.columns.filter((column) => column.id !== TableColumn.OWNER);
        const existing = new Set(saved.map((column) => column.id));
        return [...saved, ...defaults.filter((column) => !existing.has(column.id))];
    }, [settings.table.columns]);

    if (settings.display === ListDisplayType.GRID) {
        return (
            <ItemGridList
                data={items}
                enableMultiSelect={enableGridMultiSelect}
                gap={settings.grid.itemGap}
                initialTop={{ to: scrollOffset ?? 0, type: 'offset' }}
                itemsPerRow={settings.grid.itemsPerRowEnabled ? settings.grid.itemsPerRow : undefined}
                itemType={LibraryItem.PLAYLIST}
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
            CellComponent={YoutubeChannelTableColumn}
            columns={columns.length ? columns : YOUTUBE_CHANNEL_TABLE_COLUMNS.map((column) => ({
                align: column.align,
                autoSize: column.autoSize,
                id: column.value,
                isEnabled: column.isEnabled,
                pinned: column.pinned,
                width: column.width,
            }))}
            data={items}
            enableAlternateRowColors={settings.table.enableAlternateRowColors}
            enableHeader={settings.table.enableHeader}
            enableHorizontalBorders={settings.table.enableHorizontalBorders}
            enableRowHoverHighlight={settings.table.enableRowHoverHighlight}
            enableVerticalBorders={settings.table.enableVerticalBorders}
            getRowId={(item) => (item as YoutubeChannelListItem).id}
            initialTop={{ to: scrollOffset ?? 0, type: 'offset' }}
            itemType={LibraryItem.PLAYLIST}
            onColumnReordered={handleColumnReordered}
            onColumnResized={handleColumnResized}
            onScrollEnd={handleOnScrollEnd}
            overrideControls={controls}
            size={settings.table.size}
        />
    );
};
