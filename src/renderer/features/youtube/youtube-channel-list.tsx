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

    if (
        column !== TableColumn.TITLE ||
        (props.enableHeader && props.rowIndex === 0) ||
        !row
    ) {
        return <SharedTableColumn {...props} />;
    }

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

    const columns = useMemo(() => settings.table.columns, [settings.table.columns]);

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
