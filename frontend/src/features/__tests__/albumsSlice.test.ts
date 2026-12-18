import reducer, {
  addImageToAlbum,
  clearAlbums,
  removeAlbum,
  removeImageFromAlbumState,
  setAlbumImages,
  setAlbums,
  setSelectedAlbum,
  updateAlbumInList,
} from '../albumsSlice';
import { Album } from '@/types/Album';
import { Image } from '@/types/Media';

const initialState = reducer(undefined, { type: '@@INIT' });

function makeAlbum(id: string, overrides: Partial<Album> = {}): Album {
  return {
    id,
    name: `Album ${id}`,
    description: '',
    is_locked: false,
    image_count: 0,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

function makeImage(id: string): Image {
  return {
    id,
    path: `/photos/${id}.jpg`,
    thumbnailPath: `/thumbs/${id}.jpg`,
    folder_id: 'folder-1',
    isTagged: false,
  };
}

describe('albumsSlice', () => {
  describe('initial state', () => {
    it('starts with no albums, no selection and no images', () => {
      expect(initialState).toEqual({
        albums: [],
        selectedAlbum: null,
        albumImages: [],
      });
    });
  });

  describe('updateAlbumInList', () => {
    it('updates the matching entry in the list', () => {
      const state = reducer(
        { ...initialState, albums: [makeAlbum('a'), makeAlbum('b')] },
        updateAlbumInList(makeAlbum('b', { name: 'Renamed' })),
      );

      expect(state.albums[1].name).toBe('Renamed');
      expect(state.albums[0].name).toBe('Album a');
    });

    it('also updates the open album when it is the one edited', () => {
      const state = reducer(
        {
          ...initialState,
          albums: [makeAlbum('a')],
          selectedAlbum: makeAlbum('a'),
        },
        updateAlbumInList(
          makeAlbum('a', { name: 'Renamed', cover_image_path: '/cover.jpg' }),
        ),
      );

      expect(state.selectedAlbum?.name).toBe('Renamed');
      expect(state.selectedAlbum?.cover_image_path).toBe('/cover.jpg');
    });

    it('leaves the open album alone when a different album is edited', () => {
      const state = reducer(
        {
          ...initialState,
          albums: [makeAlbum('a'), makeAlbum('b')],
          selectedAlbum: makeAlbum('a'),
        },
        updateAlbumInList(makeAlbum('b', { name: 'Renamed' })),
      );

      expect(state.selectedAlbum?.id).toBe('a');
      expect(state.selectedAlbum?.name).toBe('Album a');
    });

    it('does nothing when the album is not in the list', () => {
      const state = reducer(
        { ...initialState, albums: [makeAlbum('a')] },
        updateAlbumInList(makeAlbum('zzz', { name: 'Ghost' })),
      );

      expect(state.albums).toHaveLength(1);
      expect(state.albums[0].name).toBe('Album a');
    });
  });

  describe('setSelectedAlbum', () => {
    it('drops the previous album photos when switching albums', () => {
      let state = reducer(initialState, setSelectedAlbum(makeAlbum('a')));
      state = reducer(state, setAlbumImages([makeImage('1'), makeImage('2')]));
      state = reducer(state, setSelectedAlbum(makeAlbum('b')));

      expect(state.selectedAlbum?.id).toBe('b');
      expect(state.albumImages).toEqual([]);
    });

    it('keeps the photos when the same album is set again', () => {
      let state = reducer(initialState, setSelectedAlbum(makeAlbum('a')));
      state = reducer(state, setAlbumImages([makeImage('1')]));
      state = reducer(
        state,
        setSelectedAlbum(makeAlbum('a', { image_count: 1 })),
      );

      expect(state.albumImages).toHaveLength(1);
      expect(state.selectedAlbum?.image_count).toBe(1);
    });

    it('syncs the refetched count into the list entry', () => {
      // After removing a photo, AlbumDetail refetches the album and dispatches
      // setSelectedAlbum with the new count. The list entry is a separate
      // object built from the albums request, so it has to be updated too.
      let state = reducer(
        initialState,
        setAlbums([makeAlbum('a', { image_count: 2 })]),
      );
      state = reducer(
        state,
        setSelectedAlbum(makeAlbum('a', { image_count: 2 })),
      );
      state = reducer(
        state,
        setSelectedAlbum(makeAlbum('a', { image_count: 1 })),
      );

      expect(state.selectedAlbum?.image_count).toBe(1);
      expect(state.albums[0].image_count).toBe(1);
    });

    it('leaves other albums in the list untouched', () => {
      let state = reducer(
        initialState,
        setAlbums([
          makeAlbum('a', { image_count: 2 }),
          makeAlbum('b', { image_count: 5 }),
        ]),
      );
      state = reducer(
        state,
        setSelectedAlbum(makeAlbum('a', { image_count: 1 })),
      );

      expect(state.albums[0].image_count).toBe(1);
      expect(state.albums[1].image_count).toBe(5);
    });

    it('clears the photos when the selection is cleared', () => {
      let state = reducer(initialState, setSelectedAlbum(makeAlbum('a')));
      state = reducer(state, setAlbumImages([makeImage('1')]));
      state = reducer(state, setSelectedAlbum(null));

      expect(state.selectedAlbum).toBeNull();
      expect(state.albumImages).toEqual([]);
    });
  });

  describe('addImageToAlbum', () => {
    it('adds the photo and raises the count on both the album and the list', () => {
      // The list entry and the open album are separate objects in the app:
      // the list comes from the albums request, the open album is rebuilt in
      // AlbumDetail. Sharing one object here would let Immer update both
      // through a single draft and hide a missing sync.
      let state = reducer(
        {
          ...initialState,
          albums: [makeAlbum('a', { image_count: 0 })],
          selectedAlbum: makeAlbum('a', { image_count: 0 }),
        },
        addImageToAlbum(makeImage('1')),
      );

      expect(state.albumImages).toHaveLength(1);
      expect(state.selectedAlbum?.image_count).toBe(1);
      expect(state.albums[0].image_count).toBe(1);

      state = reducer(state, addImageToAlbum(makeImage('2')));

      expect(state.selectedAlbum?.image_count).toBe(2);
      expect(state.albums[0].image_count).toBe(2);
    });

    it('ignores a photo that is already in the album', () => {
      let state = reducer(
        {
          ...initialState,
          albums: [makeAlbum('a', { image_count: 0 })],
          selectedAlbum: makeAlbum('a', { image_count: 0 }),
        },
        addImageToAlbum(makeImage('1')),
      );
      state = reducer(state, addImageToAlbum(makeImage('1')));

      expect(state.albumImages).toHaveLength(1);
      expect(state.selectedAlbum?.image_count).toBe(1);
      expect(state.albums[0].image_count).toBe(1);
    });
  });

  describe('removeImageFromAlbumState', () => {
    it('removes the photo and lowers the count on both the album and the list', () => {
      const state = reducer(
        {
          albums: [makeAlbum('a', { image_count: 2 })],
          selectedAlbum: makeAlbum('a', { image_count: 2 }),
          albumImages: [makeImage('1'), makeImage('2')],
        },
        removeImageFromAlbumState('1'),
      );

      expect(state.albumImages.map((image) => image.id)).toEqual(['2']);
      expect(state.selectedAlbum?.image_count).toBe(1);
      expect(state.albums[0].image_count).toBe(1);
    });

    it('leaves the count alone for a photo that is not in the album', () => {
      const state = reducer(
        {
          albums: [makeAlbum('a', { image_count: 1 })],
          selectedAlbum: makeAlbum('a', { image_count: 1 }),
          albumImages: [makeImage('1')],
        },
        removeImageFromAlbumState('does-not-exist'),
      );

      expect(state.albumImages).toHaveLength(1);
      expect(state.selectedAlbum?.image_count).toBe(1);
      expect(state.albums[0].image_count).toBe(1);
    });

    it('does not take the count below zero', () => {
      const state = reducer(
        {
          albums: [makeAlbum('a', { image_count: 0 })],
          selectedAlbum: makeAlbum('a', { image_count: 0 }),
          albumImages: [makeImage('1')],
        },
        removeImageFromAlbumState('1'),
      );

      expect(state.albumImages).toEqual([]);
      expect(state.selectedAlbum?.image_count).toBe(0);
    });
  });

  describe('removeAlbum', () => {
    it('clears the selection and photos when the open album is deleted', () => {
      const state = reducer(
        {
          albums: [makeAlbum('a'), makeAlbum('b')],
          selectedAlbum: makeAlbum('a'),
          albumImages: [makeImage('1')],
        },
        removeAlbum('a'),
      );

      expect(state.albums.map((album) => album.id)).toEqual(['b']);
      expect(state.selectedAlbum).toBeNull();
      expect(state.albumImages).toEqual([]);
    });
  });

  describe('clearAlbums', () => {
    it('resets everything', () => {
      let state = reducer(initialState, setAlbums([makeAlbum('a')]));
      state = reducer(state, setSelectedAlbum(makeAlbum('a')));
      state = reducer(state, setAlbumImages([makeImage('1')]));
      state = reducer(state, clearAlbums());

      expect(state).toEqual(initialState);
    });
  });
});
