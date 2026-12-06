import { youtubeSongForVideo } from '/@/renderer/features/youtube/youtube-video-list';
import { fetchAllYoutubeVideos } from '/@/renderer/features/youtube/api/youtube-client';
import { YoutubeChannelListItem, YOUTUBE_BRIDGE_SERVER_ID } from '/@/renderer/features/youtube/youtube-types';

export const isYoutubeChannelItem = (item: unknown): item is YoutubeChannelListItem =>
    Boolean(item && typeof item === 'object' && (item as { _serverId?: string })._serverId === YOUTUBE_BRIDGE_SERVER_ID);

export const fetchYoutubeChannelSongs = async (channel: YoutubeChannelListItem) => {
    const subscriptionId = channel.youtubeSubscription?.id;
    if (!subscriptionId && !channel.youtubeAllVideos) {
        throw new Error('Не удалось определить YouTube-канал для добавления в очередь');
    }

    const videos = await fetchAllYoutubeVideos(subscriptionId ?? null);
    return videos.map((video) => youtubeSongForVideo(video, YOUTUBE_BRIDGE_SERVER_ID));
};
