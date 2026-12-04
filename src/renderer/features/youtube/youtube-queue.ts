import { youtubeSongForVideo } from '/@/renderer/features/youtube/youtube-video-list';
import { YoutubeChannelListItem, YoutubeVideoData, YOUTUBE_BRIDGE_SERVER_ID } from '/@/renderer/features/youtube/youtube-types';

const API = 'http://127.0.0.1:8765/public/youtube';

export const isYoutubeChannelItem = (item: unknown): item is YoutubeChannelListItem =>
    Boolean(item && typeof item === 'object' && (item as { _serverId?: string })._serverId === YOUTUBE_BRIDGE_SERVER_ID);

export const fetchYoutubeChannelSongs = async (channel: YoutubeChannelListItem) => {
    const subscriptionId = channel.youtubeSubscription?.id;
    if (!subscriptionId && !channel.youtubeAllVideos) {
        throw new Error('Не удалось определить YouTube-канал для добавления в очередь');
    }

    const params = new URLSearchParams({ limit: '2000' });
    if (subscriptionId) params.set('subscription_id', String(subscriptionId));

    const response = await fetch(`${API}/videos?${params.toString()}`);
    const result = await response.json().catch(() => ({})) as { items?: YoutubeVideoData[]; detail?: string };
    if (!response.ok) {
        throw new Error(result.detail || `Не удалось загрузить видео канала (HTTP ${response.status})`);
    }

    return (result.items || []).map((video) => youtubeSongForVideo(video, YOUTUBE_BRIDGE_SERVER_ID));
};
