import { createContext, useContext } from 'react';

import { YoutubeVideoData } from '/@/renderer/features/youtube/youtube-types';

export type YoutubeTableActions = {
    cacheVideo: (video: YoutubeVideoData) => void;
    removeCachedVideo: (video: YoutubeVideoData) => void;
    setWatched: (video: YoutubeVideoData, watched: boolean) => void;
    setFavorite: (video: YoutubeVideoData, favorite: boolean) => void;
    setRating: (video: YoutubeVideoData, rating: number) => void;
};

const YoutubeTableActionsContext = createContext<YoutubeTableActions | null>(null);

export const YoutubeTableActionsProvider = YoutubeTableActionsContext.Provider;

export const useYoutubeTableActions = () => useContext(YoutubeTableActionsContext);
