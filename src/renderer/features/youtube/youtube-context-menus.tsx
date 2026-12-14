import { createCallable } from 'react-call';
import { useEffect, useRef } from 'react';

import { ContextMenu } from '/@/shared/components/context-menu/context-menu';
import { Play } from '/@/shared/types/types';
import {
    YoutubeChannelListItem,
    YoutubeSong,
    YoutubeVideoData,
} from '/@/renderer/features/youtube/youtube-types';
import { YoutubeCategory } from '/@/renderer/features/youtube/hooks/use-youtube-categories';

export type YoutubeVideoAction = 'play' | 'next' | 'last' | 'shuffle' | 'cache' | 'download' | 'open' | 'info';
export type YoutubeChannelAction =
    | 'play'
    | 'next'
    | 'last'
    | 'shuffle'
    | 'refresh'
    | 'refresh-all'
    | 'remove'
    | 'open'
    | 'open-videos'
    | 'info';

type VideoMenuProps = {
    event: React.MouseEvent<unknown>;
    song: YoutubeSong;
    video: YoutubeVideoData;
    onAction: (action: YoutubeVideoAction, video: YoutubeVideoData, playType?: Play) => void;
};

type ChannelMenuProps = {
    event: React.MouseEvent<unknown>;
    item: YoutubeChannelListItem;
    onAction: (action: YoutubeChannelAction, item: YoutubeChannelListItem) => void;
    categories?: YoutubeCategory[];
    onAssignCategory?: (item: YoutubeChannelListItem, categoryId: number | null) => void;
};

function useOpenAtPointer(event: React.MouseEvent<unknown>, call: unknown) {
    const triggerRef = useRef<HTMLDivElement>(null);
    const executedRef = useRef(false);

    useEffect(() => {
        if (executedRef.current || !triggerRef.current) return;
        event.preventDefault();
        triggerRef.current.dispatchEvent(new MouseEvent('contextmenu', {
            bubbles: true,
            clientX: event.clientX,
            clientY: event.clientY,
        }));
        executedRef.current = true;
    }, [call, event, event.clientX, event.clientY]);

    return triggerRef;
}

export const YoutubeVideoContextMenu = createCallable<VideoMenuProps, void>(
    ({ call, event, song, video, onAction }) => {
        const triggerRef = useOpenAtPointer(event, call);
        const run = (action: YoutubeVideoAction, playType?: Play) =>
            onAction(action, video, playType);

        return (
            <ContextMenu>
                <ContextMenu.Target>
                    <div ref={triggerRef} style={{ height: 0, left: 0, pointerEvents: 'none', position: 'absolute', top: 0, width: 0 }} />
                </ContextMenu.Target>
                <ContextMenu.Content bottomStickyContent={<div style={{ padding: '8px 12px', maxWidth: 280 }}><strong>{song.name}</strong><div style={{ opacity: 0.7, fontSize: 12 }}>{song.album || 'YouTube'}</div></div>}>
                    <ContextMenu.Submenu>
                        <ContextMenu.SubmenuTarget>
                            <ContextMenu.Item leftIcon="mediaPlay" rightIcon="arrowRightS">Воспроизвести</ContextMenu.Item>
                        </ContextMenu.SubmenuTarget>
                        <ContextMenu.SubmenuContent>
                            <ContextMenu.Item leftIcon="mediaPlay" onSelect={() => run('play', Play.NOW)}>Сейчас</ContextMenu.Item>
                            <ContextMenu.Item leftIcon="mediaPlayNext" onSelect={() => run('next', Play.NEXT)}>Следующим</ContextMenu.Item>
                            <ContextMenu.Item leftIcon="mediaPlayLast" onSelect={() => run('last', Play.LAST)}>В конец очереди</ContextMenu.Item>
                            <ContextMenu.Item leftIcon="mediaShuffle" onSelect={() => run('shuffle', Play.SHUFFLE)}>Перемешать</ContextMenu.Item>
                        </ContextMenu.SubmenuContent>
                    </ContextMenu.Submenu>
                    <ContextMenu.Divider />
                    <ContextMenu.Item leftIcon={video.cache.cached ? 'delete' : 'download'} onSelect={() => run('cache')}>
                        {video.cache.cached ? 'Удалить из кэша' : video.cache.status === 'queued' || video.cache.status === 'downloading' ? 'Загрузка в кэш…' : 'Загрузить в кэш'}
                    </ContextMenu.Item>
                    <ContextMenu.Item disabled={!video.cache.cached} leftIcon="download" onSelect={() => run('download')}>Скачать MP3</ContextMenu.Item>
                    <ContextMenu.Divider />
                    <ContextMenu.Item leftIcon="info" onSelect={() => run('info')}>Информация</ContextMenu.Item>
                    <ContextMenu.Item leftIcon="externalLink" onSelect={() => run('open')}>Открыть на YouTube</ContextMenu.Item>
                </ContextMenu.Content>
            </ContextMenu>
        );
    },
);

export type YoutubeChannelContextMenuContentProps = Omit<ChannelMenuProps, 'event'>;

export const YoutubeChannelContextMenuContent = ({
    item,
    onAction,
    categories = [],
    onAssignCategory,
}: YoutubeChannelContextMenuContentProps) => {
    const allVideos = Boolean(item.youtubeAllVideos);
    const run = (action: YoutubeChannelAction) => onAction(action, item);

    return (
        <ContextMenu.Content bottomStickyContent={<div style={{ padding: '8px 12px', maxWidth: 280 }}><strong>{item.name}</strong><div style={{ opacity: 0.7, fontSize: 12 }}>{item.songCount ?? 0} видео</div></div>}>
            <ContextMenu.Item leftIcon="folder" onSelect={() => run('open-videos')}>Открыть список видео</ContextMenu.Item>
            <ContextMenu.Submenu>
                <ContextMenu.SubmenuTarget>
                    <ContextMenu.Item leftIcon="mediaPlay" rightIcon="arrowRightS">Добавить в очередь</ContextMenu.Item>
                </ContextMenu.SubmenuTarget>
                <ContextMenu.SubmenuContent>
                    <ContextMenu.Item leftIcon="mediaPlay" onSelect={() => run('play')}>Воспроизвести сейчас</ContextMenu.Item>
                    <ContextMenu.Item leftIcon="mediaPlayNext" onSelect={() => run('next')}>Следующим</ContextMenu.Item>
                    <ContextMenu.Item leftIcon="mediaPlayLast" onSelect={() => run('last')}>В конец очереди</ContextMenu.Item>
                    <ContextMenu.Item leftIcon="mediaShuffle" onSelect={() => run('shuffle')}>Перемешать</ContextMenu.Item>
                </ContextMenu.SubmenuContent>
            </ContextMenu.Submenu>
            <ContextMenu.Item leftIcon="refresh" onSelect={() => run(allVideos ? 'refresh-all' : 'refresh')}>
                {allVideos ? 'Проверить все каналы' : 'Быстро обновить публикации'}
            </ContextMenu.Item>
            {!allVideos && onAssignCategory && (
                <ContextMenu.Submenu>
                    <ContextMenu.SubmenuTarget>
                        <ContextMenu.Item leftIcon="folder" rightIcon="arrowRightS">Категория</ContextMenu.Item>
                    </ContextMenu.SubmenuTarget>
                    <ContextMenu.SubmenuContent>
                        <ContextMenu.Item leftIcon="folder" onSelect={() => onAssignCategory(item, null)}>Без категории</ContextMenu.Item>
                        {categories.map((category) => (
                            <ContextMenu.Item key={category.id} leftIcon={item.youtubeSubscription?.category_id === category.id ? 'check' : 'folder'} onSelect={() => onAssignCategory(item, category.id)}>
                                {category.name}
                            </ContextMenu.Item>
                        ))}
                    </ContextMenu.SubmenuContent>
                </ContextMenu.Submenu>
            )}
            <ContextMenu.Item leftIcon="info" onSelect={() => run('info')}>Информация</ContextMenu.Item>
            {!allVideos && <ContextMenu.Item leftIcon="externalLink" onSelect={() => run('open')}>Открыть канал на YouTube</ContextMenu.Item>}
            {!allVideos && <ContextMenu.Divider />}
            {!allVideos && <ContextMenu.Item leftIcon="delete" onSelect={() => run('remove')}>Отключить канал</ContextMenu.Item>}
        </ContextMenu.Content>
    );
};

export const YoutubeChannelContextMenu = createCallable<ChannelMenuProps, void>(
    ({ call, event, item, onAction, categories, onAssignCategory }) => {
        const triggerRef = useOpenAtPointer(event, call);
        return (
            <ContextMenu>
                <ContextMenu.Target>
                    <div ref={triggerRef} style={{ height: 0, left: 0, pointerEvents: 'none', position: 'absolute', top: 0, width: 0 }} />
                </ContextMenu.Target>
                <YoutubeChannelContextMenuContent
                    categories={categories}
                    item={item}
                    onAction={onAction}
                    onAssignCategory={onAssignCategory}
                />
            </ContextMenu>
        );
    },
);
