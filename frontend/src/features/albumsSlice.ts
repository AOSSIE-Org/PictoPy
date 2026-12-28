import { createSlice, PayloadAction } from '@reduxjs/toolkit';
import { Album } from '@/types/Album';
import { Image } from '@/types/Media';

interface AlbumsState {
  albums: Album[];
  selectedAlbum: Album | null;
  albumImages: Image[];
}

const initialState: AlbumsState = {
  albums: [],
  selectedAlbum: null,
  albumImages: [],
};

/**
 * Copies the open album's image count onto its entry in `albums`.
 *
 * Several reducers adjust `selectedAlbum.image_count` on its own, which leaves
 * the list showing a different count for the same album.
 */
function syncSelectedAlbumCountIntoList(state: AlbumsState) {
  const selected = state.selectedAlbum;
  if (!selected) {
    return;
  }
  const index = state.albums.findIndex((album) => album.id === selected.id);
  if (index !== -1) {
    state.albums[index].image_count = selected.image_count;
  }
}

const albumsSlice = createSlice({
  name: 'albums',
  initialState,
  reducers: {
    setAlbums(state, action: PayloadAction<Album[]>) {
      state.albums = action.payload;
    },

    addAlbum(state, action: PayloadAction<Album>) {
      state.albums.push(action.payload);
    },

    updateAlbumInList(state, action: PayloadAction<Album>) {
      const index = state.albums.findIndex(
        (album) => album.id === action.payload.id,
      );
      if (index !== -1) {
        state.albums[index] = action.payload;
      }
      if (state.selectedAlbum?.id === action.payload.id) {
        state.selectedAlbum = action.payload;
      }
    },

    removeAlbum(state, action: PayloadAction<string>) {
      state.albums = state.albums.filter(
        (album) => album.id !== action.payload,
      );
      if (state.selectedAlbum?.id === action.payload) {
        state.selectedAlbum = null;
        state.albumImages = [];
      }
    },

    setSelectedAlbum(state, action: PayloadAction<Album | null>) {
      const nextId = action.payload ? action.payload.id : null;
      const currentId = state.selectedAlbum ? state.selectedAlbum.id : null;
      // Photos belong to the album that was open. Keeping them while a
      // different album loads shows the previous album's photos under the new
      // album's name. Re-setting the same album (a refetch) keeps them so the
      // grid does not blank out.
      if (nextId !== currentId) {
        state.albumImages = [];
      }
      state.selectedAlbum = action.payload;
      // A refetch after adding or removing photos reports a fresh
      // image_count. The list entry has to follow it, or the album card and
      // the detail header disagree until the list page remounts.
      syncSelectedAlbumCountIntoList(state);
    },

    setAlbumImages(state, action: PayloadAction<Image[]>) {
      state.albumImages = action.payload;
    },

    addImageToAlbum(state, action: PayloadAction<Image>) {
      const alreadyPresent = state.albumImages.some(
        (image) => image.id === action.payload.id,
      );
      if (alreadyPresent) {
        return;
      }
      state.albumImages.push(action.payload);
      if (state.selectedAlbum) {
        state.selectedAlbum.image_count += 1;
        syncSelectedAlbumCountIntoList(state);
      }
    },

    removeImageFromAlbumState(state, action: PayloadAction<string>) {
      const wasPresent = state.albumImages.some(
        (image) => image.id === action.payload,
      );
      if (!wasPresent) {
        return;
      }
      state.albumImages = state.albumImages.filter(
        (image) => image.id !== action.payload,
      );
      if (state.selectedAlbum && state.selectedAlbum.image_count > 0) {
        state.selectedAlbum.image_count -= 1;
        syncSelectedAlbumCountIntoList(state);
      }
    },

    clearAlbumImages(state) {
      state.albumImages = [];
    },

    clearAlbums(state) {
      state.albums = [];
      state.selectedAlbum = null;
      state.albumImages = [];
    },
  },
});

export const {
  setAlbums,
  addAlbum,
  updateAlbumInList,
  removeAlbum,
  setSelectedAlbum,
  setAlbumImages,
  addImageToAlbum,
  removeImageFromAlbumState,
  clearAlbumImages,
  clearAlbums,
} = albumsSlice.actions;

export default albumsSlice.reducer;
