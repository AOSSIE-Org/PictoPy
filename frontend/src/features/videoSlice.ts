import { createSlice, PayloadAction } from '@reduxjs/toolkit';
import { Video } from '@/types/Media';

interface VideoState {
  videos: Video[];
  currentViewIndex: number;
  viewRevision: number;
}

const initialState: VideoState = {
  videos: [],
  currentViewIndex: -1,
  viewRevision: 0,
};

const videoSlice = createSlice({
  name: 'videos',
  initialState,
  reducers: {
    setVideos(state, action: PayloadAction<Video[]>) {
      state.videos = action.payload;
    },

    setCurrentViewIndex(state, action: PayloadAction<number>) {
      const videoList = state.videos;
      const index = action.payload;
      if (index >= -1 && index < videoList.length) {
        state.currentViewIndex = index;
        state.viewRevision += 1;
      } else {
        console.warn(
          `Invalid video index: ${index}. Valid range: -1 to ${
            videoList.length - 1
          }`,
        );
      }
    },
    closeVideoView(state) {
      state.currentViewIndex = -1;
      state.viewRevision += 1;
    },

    updateVideoFavoriteStatus(state, action: PayloadAction<string>) {
      const videoId = action.payload;
      const video = state.videos.find((vid) => vid.id === videoId);
      if (video) {
        video.isFavourite = !video.isFavourite;
      }
    },

    removeVideos(
      state,
      action: PayloadAction<{
        ids: string[];
        remainingVisibleCount: number;
        viewRevision: number;
      }>,
    ) {
      const { ids, remainingVisibleCount, viewRevision } = action.payload;
      const removed = new Set(ids);
      const { currentViewIndex } = state;
      let removedBeforeSelection = 0;
      state.videos = state.videos.filter((video, index) => {
        const isRemoved = removed.has(video.id);
        if (isRemoved && index < currentViewIndex) removedBeforeSelection += 1;
        return !isRemoved;
      });
      if (!state.videos.length) {
        state.currentViewIndex = -1;
      } else if (viewRevision === state.viewRevision) {
        // The original viewer may show only a subset of the library.
        state.currentViewIndex = Math.min(
          state.currentViewIndex,
          remainingVisibleCount - 1,
          state.videos.length - 1,
        );
      } else {
        state.currentViewIndex = Math.min(
          Math.max(-1, currentViewIndex - removedBeforeSelection),
          state.videos.length - 1,
        );
      }
    },

    clearVideos(state) {
      state.videos = [];
      state.currentViewIndex = -1;
      state.viewRevision += 1;
    },
  },
});

export const {
  setVideos,
  setCurrentViewIndex,
  closeVideoView,
  updateVideoFavoriteStatus,
  removeVideos,
  clearVideos,
} = videoSlice.actions;

export default videoSlice.reducer;
