import { LibraryItem, Playlist, ServerType, Song } from '/@/shared/types/domain-types';

export const YOUTUBE_BRIDGE_SERVER_ID = 'youtube-bridge';

export type YoutubeCacheState = {
    status: string;
    cached?: boolean;
    file_size?: number;
    error?: string | null;
};

export type YoutubeVideoData = {
    id: string;
    title: string;
    subscription_id: number | null;
    published_at?: string | null;
    first_seen_at?: string | null;
    thumbnail?: string | null;
    duration_seconds?: number | null;
    channel_title?: string;
    description?: string;
    view_count?: number | null;
    watched?: boolean;
    resume_seconds?: number;
    url: string;
    cache: YoutubeCacheState;
};

export type YoutubeSong = Song & { youtubeData: YoutubeVideoData };

export type YoutubeSubscription = {
    id: number;
    external_id: string;
    title: string;
    avatar_url?: string | null;
    custom_avatar_url?: string | null;
    subscriber_count?: number | null;
    last_checked_at?: string | null;
    item_count?: number;
    added_at?: string | null;
};

export type YoutubeChannelListItem = Playlist & {
    youtubeSubscription?: YoutubeSubscription;
    youtubeAllVideos?: boolean;
    youtubeLastCheckedAt?: string | null;
};

export const youtubeChannelToListItem = (
    subscription?: YoutubeSubscription,
    totalVideoCount = 0,
): YoutubeChannelListItem => {
    const allVideos = !subscription;
    const channelUrl = subscription
        ? subscription.external_id.startsWith('UC')
            ? `https://www.youtube.com/channel/${subscription.external_id}`
            : `https://www.youtube.com/${subscription.external_id.replace(/^\//, '')}`
        : 'https://www.youtube.com/feed/subscriptions';

    return {
        _itemType: LibraryItem.PLAYLIST,
        _serverId: 'youtube-bridge',
        _serverType: ServerType.NAVIDROME,
        blurHash: null,
        description: channelUrl,
        dominantColor: null,
        duration: null,
        evaluatedAt: subscription?.last_checked_at ?? null,
        genres: [],
        id: subscription ? `youtube:${subscription.id}` : 'youtube:all',
        imageId: null,
        imageUrl: subscription?.custom_avatar_url || subscription?.avatar_url || null,
        name: subscription?.title || 'Все видео',
        owner: 'YouTube',
        ownerId: null,
        public: null,
        size: null,
        songCount: allVideos ? totalVideoCount : subscription?.item_count ?? 0,
        thumbHash: null,
        youtubeAllVideos: allVideos,
        youtubeLastCheckedAt: subscription?.last_checked_at ?? null,
        youtubeSubscription: subscription,
    };
};
