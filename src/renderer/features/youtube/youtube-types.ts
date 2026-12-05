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
    tags?: string[];
    categories?: string[];
    language?: string | null;
    view_count?: number | null;
    watched?: boolean;
    resume_seconds?: number;
    favorite?: boolean;
    rating?: number | null;
    play_count?: number;
    last_played_at?: string | null;
    date_added?: string | null;
    audio_codec?: string | null;
    audio_bitrate?: number | null;
    audio_bit_depth?: number | null;
    sample_rate?: number | null;
    audio_channels?: number | null;
    bpm?: number | null;
    url: string;
    cache: YoutubeCacheState & { path?: string | null; container?: string | null; audio_codec?: string | null; audio_bitrate?: number | null; audio_bit_depth?: number | null; sample_rate?: number | null; audio_channels?: number | null; bpm?: number | null };
};

export type YoutubeSong = Song & { youtubeData: YoutubeVideoData; youtubeViews?: number | null; youtubeWatched?: boolean; youtubeResume?: number; youtubeCache?: number; youtubeUrl?: string };

export type YoutubeSubscription = {
    id: number;
    external_id: string;
    title: string;
    avatar_url?: string | null;
    custom_avatar_url?: string | null;
    subscriber_count?: number | null;
    public_video_count?: number | null;
    channel_view_count?: number | null;
    channel_created_at?: string | null;
    channel_description?: string | null;
    channel_custom_url?: string | null;
    channel_country?: string | null;
    last_video_published_at?: string | null;
    known_duration_seconds?: number | null;
    last_checked_at?: string | null;
    item_count?: number;
    added_at?: string | null;
};

export type YoutubeChannelListItem = Playlist & {
    youtubeSubscription?: YoutubeSubscription;
    youtubeAllVideos?: boolean;
    youtubeLastCheckedAt?: string | null;
    youtubeSubscriberCount?: number | null;
    youtubeChannelViews?: number | null;
    youtubeChannelCreatedAt?: string | null;
    youtubeLastVideoPublishedAt?: string | null;
};

export const youtubeChannelToListItem = (
    subscription?: YoutubeSubscription,
    totalVideoCount = 0,
    allVideosImageUrl?: string | null,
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
        duration: subscription?.known_duration_seconds != null ? subscription.known_duration_seconds * 1000 : null,
        evaluatedAt: subscription?.last_checked_at ?? null,
        genres: [],
        id: subscription ? `youtube:${subscription.id}` : 'youtube:all',
        imageId: null,
        imageUrl: subscription ? subscription.custom_avatar_url || subscription.avatar_url || null : allVideosImageUrl || null,
        name: subscription?.title || 'Все видео',
        owner: 'YouTube',
        ownerId: null,
        public: null,
        size: null,
        songCount: allVideos ? totalVideoCount : subscription?.public_video_count ?? subscription?.item_count ?? 0,
        thumbHash: null,
        youtubeAllVideos: allVideos,
        youtubeLastCheckedAt: subscription?.last_checked_at ?? null,
        youtubeSubscriberCount: subscription?.subscriber_count ?? null,
        youtubeChannelViews: subscription?.channel_view_count ?? null,
        youtubeChannelCreatedAt: subscription?.channel_created_at ?? null,
        youtubeLastVideoPublishedAt: subscription?.last_video_published_at ?? null,
        youtubeSubscription: subscription,
    };
};
