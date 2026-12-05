import {
  render,
  screen,
  fireEvent,
  act,
  waitFor,
  within,
} from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Provider, useSelector } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { rootReducer } from '@/app/store';
import { apiClient } from '@/api/axiosConfig';
import { setVideos, setCurrentViewIndex } from '@/features/videoSlice';
import { selectVideos } from '@/features/videoSelectors';
import {
  setDeleteFromComputerPreference,
  setSkipDeleteConfirmationPreference,
} from '@/hooks/useDeleteUserPreference';
import { VideoPlayerOverlay } from '../VideoPlayerOverlay';
import { Video } from '@/types/Media';

const mockToggleFavourite = jest.fn();
jest.mock('@/hooks/useToggleVideoFav', () => ({
  useToggleVideoFav: () => ({
    toggleFavourite: mockToggleFavourite,
    toggleFavouritePending: false,
  }),
}));

const mockRevealItemInDir = jest.fn().mockResolvedValue(undefined);
jest.mock('@tauri-apps/plugin-opener', () => ({
  revealItemInDir: (path: string) => mockRevealItemInDir(path),
}));

jest.mock('@tauri-apps/api/core', () => ({
  convertFileSrc: (path: string) => `tauri-converted://${path}`,
}));

// Mock the player so we can drive onEnded and read the active title without
// dealing with real <video>/timers.
jest.mock('../NetflixStylePlayer', () => ({
  __esModule: true,
  default: ({ title, onEnded }: { title: string; onEnded?: () => void }) => (
    <div>
      <div data-testid="player-title">{title}</div>
      <button data-testid="fire-ended" onClick={() => onEnded?.()}>
        ended
      </button>
    </div>
  ),
}));

const makeVideo = (id: string): Video => ({
  id,
  path: `C:\\videos\\${id}.mp4`,
  thumbnailPath: null,
  folder_id: 'folder-1',
  metadata: {
    name: `${id}.mp4`,
    date_created: '2026-01-01T00:00:00',
    width: 1920,
    height: 1080,
    duration: 60,
    fps: 30,
    file_location: `C:\\videos\\${id}.mp4`,
    file_size: 1024,
    item_type: 'video/mp4',
  },
  isFavourite: false,
});

const videos = [makeVideo('a'), makeVideo('b'), makeVideo('c')];
const mockDeleteRequest = jest.mocked(apiClient.delete);

const mockDeleteResponse = (
  deletedIds: string[],
  failedPaths: string[] = [],
) => {
  mockDeleteRequest.mockResolvedValueOnce({
    data: {
      success: true,
      data: { deleted_ids: deletedIds, failed_paths: failedPaths },
    },
  });
};

const ConnectedOverlay = ({ visibleIds }: { visibleIds?: string[] }) => {
  const libraryVideos = useSelector(selectVideos);
  const visibleVideos = visibleIds
    ? libraryVideos.filter(({ id }) => visibleIds.includes(id))
    : libraryVideos;
  return <VideoPlayerOverlay videos={visibleVideos} />;
};

const renderOverlay = (
  startIndex = 0,
  libraryVideos = videos,
  visibleIds?: string[],
) => {
  const store = configureStore({ reducer: rootReducer });
  const queryClient = new QueryClient();
  store.dispatch(setVideos(libraryVideos));
  store.dispatch(setCurrentViewIndex(startIndex));
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <Provider store={store}>
        <ConnectedOverlay visibleIds={visibleIds} />
      </Provider>
    </QueryClientProvider>,
  );
  return { store, queryClient, ...utils };
};

const openDeleteDialog = () => {
  fireEvent.click(screen.getByRole('button', { name: 'Delete video' }));
  return within(screen.getByRole('dialog', { name: 'Delete video' }));
};

describe('VideoPlayerOverlay', () => {
  beforeEach(() => {
    mockToggleFavourite.mockClear();
    mockRevealItemInDir.mockClear();
    mockDeleteRequest.mockReset();
    localStorage.clear();
  });

  test('shows the currently selected video', () => {
    renderOverlay(0);
    expect(screen.getByTestId('player-title')).toHaveTextContent('a.mp4');
  });

  test.each([
    { change: 'removal', refreshedVideos: videos.slice(1) },
    { change: 'reordering', refreshedVideos: [...videos.slice(1), videos[0]] },
  ])(
    'keeps the current player mounted after a scan reports a $change',
    ({ refreshedVideos }) => {
      const { store } = renderOverlay(2);
      const playerTitle = screen.getByTestId('player-title');
      expect(playerTitle).toHaveTextContent('c.mp4');

      act(() => {
        store.dispatch(setVideos(refreshedVideos));
      });

      expect(screen.getByTestId('player-title')).toBe(playerTitle);
      expect(store.getState().videos.currentViewIndex).toBe(1);

      fireEvent.click(screen.getByRole('button', { name: 'Previous video' }));
      expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
      expect(screen.getByTestId('player-title')).not.toBe(playerTitle);
    },
  );

  test('places Delete video between Info and Open Folder', () => {
    renderOverlay(0);

    const labels = screen
      .getAllByRole('button')
      .map((button) => button.getAttribute('aria-label'));
    const deleteIndex = labels.indexOf('Delete video');

    expect(labels[deleteIndex - 1]).toBe('Show Info');
    expect(labels[deleteIndex + 1]).toBe('Open Folder');
  });

  test('arrows navigate to previous/next video', () => {
    renderOverlay(0);
    fireEvent.click(screen.getByRole('button', { name: 'Next video' }));
    expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
    fireEvent.click(screen.getByRole('button', { name: 'Previous video' }));
    expect(screen.getByTestId('player-title')).toHaveTextContent('a.mp4');
  });

  test('does not advance on end when auto-play is off (default)', () => {
    renderOverlay(0);
    fireEvent.click(screen.getByTestId('fire-ended'));
    expect(screen.getByTestId('player-title')).toHaveTextContent('a.mp4');
  });

  test('auto-play advances to the next video when a video ends', () => {
    renderOverlay(0);
    // Default label is off
    const toggle = screen.getByRole('button', {
      name: 'Toggle auto-play next',
    });
    expect(toggle).toHaveTextContent('Auto-play');
    expect(toggle).not.toHaveTextContent('Auto-play On');

    fireEvent.click(toggle);
    expect(
      screen.getByRole('button', { name: 'Toggle auto-play next' }),
    ).toHaveTextContent('Auto-play On');

    fireEvent.click(screen.getByTestId('fire-ended'));
    expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
  });

  test('auto-play does not wrap past the last video', () => {
    renderOverlay(2);
    fireEvent.click(
      screen.getByRole('button', { name: 'Toggle auto-play next' }),
    );
    fireEvent.click(screen.getByTestId('fire-ended'));
    expect(screen.getByTestId('player-title')).toHaveTextContent('c.mp4');
  });

  test('favourite button toggles the current video', () => {
    renderOverlay(0);
    fireEvent.click(screen.getByRole('button', { name: 'Add to favourites' }));
    expect(mockToggleFavourite).toHaveBeenCalledWith('a');
  });

  test('open folder reveals the current video path', () => {
    renderOverlay(0);
    fireEvent.click(screen.getByRole('button', { name: 'Open Folder' }));
    expect(mockRevealItemInDir).toHaveBeenCalledWith('C:\\videos\\a.mp4');
  });

  test('info toggle opens the details panel', () => {
    renderOverlay(0);
    expect(screen.queryByText('Video Details')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show Info' }));
    expect(screen.getByText('Video Details')).toBeInTheDocument();
  });

  test('escape closes the viewer', () => {
    const { store } = renderOverlay(0);
    act(() => {
      fireEvent.keyDown(document, { key: 'Escape' });
    });
    expect(store.getState().videos.currentViewIndex).toBe(-1);
  });

  test('removes the current video from PictoPy and advances to the next one', async () => {
    mockDeleteResponse(['b']);
    const { store, queryClient } = renderOverlay(1);
    queryClient.setQueryData(['videos'], { success: true, data: videos });

    const dialog = openDeleteDialog();
    expect(
      dialog.getByRole('checkbox', { name: 'Delete from Computer' }),
    ).not.toBeChecked();
    expect(dialog.getByText(/file stays in its folder/i)).toBeInTheDocument();
    fireEvent.click(dialog.getByRole('button', { name: 'Delete' }));

    await waitFor(() => {
      expect(screen.getByTestId('player-title')).toHaveTextContent('c.mp4');
      expect(queryClient.getQueryState(['videos'])?.isInvalidated).toBe(true);
    });
    expect(mockDeleteRequest).toHaveBeenCalledWith('/videos/delete-videos', {
      data: { video_ids: ['b'], delete_from_device: false },
    });
    expect(store.getState().videos.videos.map(({ id }) => id)).toEqual([
      'a',
      'c',
    ]);
  });

  test('can permanently delete a video and step back from the end of the list', async () => {
    mockDeleteResponse(['c']);
    renderOverlay(2);

    const dialog = openDeleteDialog();
    fireEvent.click(
      dialog.getByRole('checkbox', { name: 'Delete from Computer' }),
    );
    expect(dialog.getByText(/permanently deleted/i)).toBeInTheDocument();
    fireEvent.click(dialog.getByRole('button', { name: 'Delete' }));
    expect(screen.queryByTestId('player-title')).not.toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
    });
    expect(mockDeleteRequest).toHaveBeenCalledWith('/videos/delete-videos', {
      data: { video_ids: ['c'], delete_from_device: true },
    });
  });

  test('closes the viewer after deleting its only video', async () => {
    mockDeleteResponse(['a']);
    const { store } = renderOverlay(0, [videos[0]]);

    fireEvent.click(openDeleteDialog().getByRole('button', { name: 'Delete' }));

    await waitFor(() => {
      expect(store.getState().videos).toMatchObject({
        videos: [],
        currentViewIndex: -1,
      });
    });
    expect(screen.queryByTestId('player-title')).not.toBeInTheDocument();
  });

  test('keeps a newly scanned video open when deletion finishes', async () => {
    let finishDelete = () => {};
    mockDeleteRequest.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishDelete = () =>
            resolve({
              data: {
                success: true,
                data: { deleted_ids: ['a'], failed_paths: [] },
              },
            });
        }),
    );
    const [first, second] = videos;
    const { store } = renderOverlay(0, [first]);

    fireEvent.click(openDeleteDialog().getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(mockDeleteRequest).toHaveBeenCalledTimes(1));

    act(() => {
      store.dispatch(setVideos([first, second]));
    });
    expect(screen.getByTestId('player-title')).toHaveTextContent('a.mp4');

    await act(async () => finishDelete());
    await waitFor(() => {
      expect(store.getState().videos.videos).toEqual([second]);
      expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
    });
  });

  test('clears the viewer if a background scan already removed the video', async () => {
    mockDeleteResponse([]);
    const { store } = renderOverlay(0, videos, ['c']);

    fireEvent.click(
      openDeleteDialog().getByRole('checkbox', {
        name: 'Delete from Computer',
      }),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));

    await waitFor(() => {
      expect(store.getState().videos).toMatchObject({
        videos: videos.slice(0, 2),
        currentViewIndex: -1,
      });
    });
  });

  test('keeps the remaining video open if a scan removes the target during confirmation', async () => {
    mockDeleteResponse([]);
    const [first, second] = videos;
    const { store, queryClient } = renderOverlay(0, [first, second]);
    queryClient.setQueryData(['videos'], {
      success: true,
      data: [first, second],
    });
    const dialog = openDeleteDialog();

    act(() => {
      store.dispatch(setVideos([second]));
    });
    expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
    fireEvent.click(dialog.getByRole('button', { name: 'Delete' }));

    await waitFor(() => {
      expect(queryClient.getQueryState(['videos'])?.isInvalidated).toBe(true);
      expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
    });
    expect(mockDeleteRequest).toHaveBeenCalledWith('/videos/delete-videos', {
      data: { video_ids: ['a'], delete_from_device: false },
    });
  });

  test.each([
    { visibleIds: ['b', 'c'], startIndex: 1, nextIndex: 0 },
    { visibleIds: ['c'], startIndex: 0, nextIndex: -1 },
  ])(
    'keeps the viewer index valid when deleting from a filtered list ($visibleIds)',
    async ({ visibleIds, startIndex, nextIndex }) => {
      mockDeleteResponse(['c']);
      const { store } = renderOverlay(startIndex, videos, visibleIds);

      fireEvent.click(
        openDeleteDialog().getByRole('button', { name: 'Delete' }),
      );

      await waitFor(() => {
        expect(store.getState().videos).toMatchObject({
          videos: videos.slice(0, 2),
          currentViewIndex: nextIndex,
        });
      });
    },
  );

  test('keeps the new video open when an earlier delete finishes', async () => {
    let finishDelete = () => {};
    mockDeleteRequest.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishDelete = () =>
            resolve({
              data: {
                success: true,
                data: { deleted_ids: ['a'], failed_paths: [] },
              },
            });
        }),
    );
    const { store, queryClient, rerender } = renderOverlay(0, videos, ['a']);
    fireEvent.click(openDeleteDialog().getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(mockDeleteRequest).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    rerender(
      <QueryClientProvider client={queryClient}>
        <Provider store={store}>
          <ConnectedOverlay />
        </Provider>
      </QueryClientProvider>,
    );
    act(() => {
      store.dispatch(setCurrentViewIndex(1));
    });
    expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');

    await act(async () => finishDelete());
    await waitFor(() => {
      expect(store.getState().videos.videos).toEqual(videos.slice(1));
      expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
    });
  });

  test.each(['Cancel', 'Escape'])(
    '%s dismisses the confirmation and keeps the video open',
    (action) => {
      renderOverlay(1);
      const dialog = openDeleteDialog();

      if (action === 'Cancel') {
        fireEvent.click(dialog.getByRole('button', { name: 'Cancel' }));
      } else {
        fireEvent.keyDown(document, { key: 'Escape' });
      }

      expect(
        screen.queryByRole('dialog', { name: 'Delete video' }),
      ).not.toBeInTheDocument();
      expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
      expect(mockDeleteRequest).not.toHaveBeenCalled();
    },
  );

  test('keeps the current video and reports a failed disk deletion', async () => {
    mockDeleteResponse([], [videos[1].path]);
    const { store } = renderOverlay(1);

    const dialog = openDeleteDialog();
    fireEvent.click(
      dialog.getByRole('checkbox', { name: 'Delete from Computer' }),
    );
    fireEvent.click(dialog.getByRole('button', { name: 'Delete' }));

    await waitFor(() => {
      expect(store.getState().infoDialog).toMatchObject({
        isOpen: true,
        variant: 'error',
        message: expect.stringContaining('b.mp4'),
      });
      expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
    });
    expect(store.getState().videos.videos).toEqual(videos);
  });

  test('keeps the video visible when the deletion request fails', async () => {
    mockDeleteRequest.mockRejectedValueOnce(new Error('Request failed'));
    const { store } = renderOverlay();

    fireEvent.click(openDeleteDialog().getByRole('button', { name: 'Delete' }));

    await waitFor(() => {
      expect(store.getState().infoDialog).toMatchObject({
        isOpen: true,
        title: 'Delete Failed',
      });
    });
    expect(screen.getByTestId('player-title')).toHaveTextContent('a.mp4');
    expect(store.getState().videos.videos).toEqual(videos);
  });

  test('uses the disk preference but still confirms after opting out for photos', () => {
    setDeleteFromComputerPreference(true);
    setSkipDeleteConfirmationPreference(true);
    renderOverlay();

    const dialog = openDeleteDialog();

    expect(
      dialog.getByRole('checkbox', { name: 'Delete from Computer' }),
    ).toBeChecked();
    expect(mockDeleteRequest).not.toHaveBeenCalled();
  });

  test('skips confirmation for videos until the disk default changes', async () => {
    mockDeleteResponse(['a']);
    mockDeleteResponse(['b']);
    renderOverlay();

    const dialog = openDeleteDialog();
    fireEvent.click(dialog.getByRole('checkbox', { name: "Don't show again" }));
    fireEvent.click(dialog.getByRole('button', { name: 'Delete' }));
    await waitFor(() => {
      expect(screen.getByTestId('player-title')).toHaveTextContent('b.mp4');
      expect(
        screen.getByRole('button', { name: 'Delete video' }),
      ).toBeEnabled();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Delete video' }));
    expect(screen.queryByRole('dialog', { name: 'Delete video' })).toBeNull();
    await waitFor(() => {
      expect(screen.getByTestId('player-title')).toHaveTextContent('c.mp4');
      expect(
        screen.getByRole('button', { name: 'Delete video' }),
      ).toBeEnabled();
    });

    setDeleteFromComputerPreference(true);
    expect(
      openDeleteDialog().getByRole('checkbox', {
        name: 'Delete from Computer',
      }),
    ).toBeChecked();
    expect(mockDeleteRequest).toHaveBeenCalledTimes(2);
  });
});
