import React from 'react';
import { renderHook, waitFor, act } from '@testing-library/react';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import {
  QueryClient,
  QueryClientProvider,
  focusManager,
} from '@tanstack/react-query';
import { rootReducer } from '@/app/store';
import { useFolderOperations } from '@/hooks/useFolderOperations';
import * as foldersApi from '@/api/api-functions/folders';

jest.mock('@/api/api-functions/folders', () => ({
  getAllFolders: jest
    .fn()
    .mockResolvedValue({ success: true, data: { folders: [] } }),
  getFoldersTaggingStatus: jest
    .fn()
    .mockResolvedValue({ success: true, data: [] }),
  addFolder: jest.fn(),
  enableAITagging: jest.fn(),
  disableAITagging: jest.fn(),
  deleteFolders: jest.fn(),
}));

const deleteFolders = foldersApi.deleteFolders as jest.Mock;
const getAllFolders = foldersApi.getAllFolders as jest.Mock;

function renderUseFolderOperations() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: Infinity, staleTime: Infinity },
      mutations: { retry: false },
    },
  });
  const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');
  const store = configureStore({ reducer: rootReducer });

  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </Provider>
  );

  const rendered = renderHook(() => useFolderOperations(), { wrapper });
  return { ...rendered, invalidateSpy };
}

const clustersKeyCalls = (spy: jest.SpyInstance) =>
  spy.mock.calls.filter(
    ([arg]) => JSON.stringify(arg?.queryKey) === JSON.stringify(['clusters']),
  );

const memoriesKeyCalls = (spy: jest.SpyInstance) =>
  spy.mock.calls.filter(
    ([arg]) => JSON.stringify(arg?.queryKey) === JSON.stringify(['memories']),
  );

describe('useFolderOperations - delete folder cache invalidation', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it('invalidates the clusters query when folder deletion succeeds', async () => {
    deleteFolders.mockResolvedValueOnce({ success: true, data: {} });
    const { result, invalidateSpy } = renderUseFolderOperations();

    result.current.deleteFolder('folder-1');

    await waitFor(() => {
      expect(clustersKeyCalls(invalidateSpy).length).toBeGreaterThan(0);
    });
  });

  it('invalidates the memories query when folder deletion succeeds', async () => {
    // Deleting invalidates the 5-minute cache, so the UI reflects the backend's
    // synchronous delete straight away.
    deleteFolders.mockResolvedValueOnce({ success: true, data: {} });
    const { result, invalidateSpy } = renderUseFolderOperations();

    result.current.deleteFolder('folder-1');

    await waitFor(() => {
      expect(memoriesKeyCalls(invalidateSpy).length).toBeGreaterThan(0);
    });
  });

  it('does not invalidate the clusters query when folder deletion fails', async () => {
    // usePictoMutation hardcodes retry: 2, so every attempt (not just the
    // first) must reject -- otherwise the retry falls through to the mock's
    // default undefined return, which resolves as a false success.
    deleteFolders.mockRejectedValue(new Error('delete failed'));
    const { result, invalidateSpy } = renderUseFolderOperations();

    result.current.deleteFolder('folder-1');

    // Wait for the ['folders'] invalidation on settle, not a timeout. Two retries
    // at 500ms can take over 1s.
    await waitFor(
      () => {
        expect(
          invalidateSpy.mock.calls.some(
            ([arg]) =>
              JSON.stringify(arg?.queryKey) === JSON.stringify(['folders']),
          ),
        ).toBe(true);
      },
      { timeout: 3000 },
    );

    expect(clustersKeyCalls(invalidateSpy)).toHaveLength(0);
    expect(memoriesKeyCalls(invalidateSpy)).toHaveLength(0);
  });
});

describe('useFolderOperations - delete folder request', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it('keeps subfolders by default, following the saved setting', async () => {
    localStorage.clear();
    deleteFolders.mockResolvedValueOnce({ success: true, data: {} });
    const { result } = renderUseFolderOperations();

    result.current.deleteFolder('folder-1');

    await waitFor(() => {
      expect(deleteFolders).toHaveBeenCalledWith({
        folder_ids: ['folder-1'],
        keep_subfolders: true,
      });
    });
  });

  it('deletes subfolders by default when the setting is on', async () => {
    localStorage.setItem('pictopy:deleteSubfolders', 'true');
    deleteFolders.mockResolvedValueOnce({ success: true, data: {} });
    const { result } = renderUseFolderOperations();

    result.current.deleteFolder('folder-1');

    await waitFor(() => {
      expect(deleteFolders).toHaveBeenCalledWith({
        folder_ids: ['folder-1'],
        keep_subfolders: false,
      });
    });
    localStorage.clear();
  });

  it('asks the backend to keep subfolders when told to', async () => {
    deleteFolders.mockResolvedValueOnce({ success: true, data: {} });
    const { result } = renderUseFolderOperations();

    result.current.deleteFolder('folder-1', true);

    await waitFor(() => {
      expect(deleteFolders).toHaveBeenCalledWith({
        folder_ids: ['folder-1'],
        keep_subfolders: true,
      });
    });
  });
});

describe('useFolderOperations - error-state recovery poll', () => {
  const pendingFolder = {
    folder_id: 'f1',
    folder_path: '/f1',
    last_modified_time: 0,
    AI_Tagging: true,
    indexing_status: 'in_progress' as const,
  };

  // React Query delivers results on a zero-delay timer, which fake timers run
  // 1ms later when another timer set it. Step a few ms so each result lands.
  const flush = async (ms = 0) => {
    await act(async () => {
      await jest.advanceTimersByTimeAsync(ms);
      for (let i = 0; i < 5; i++) {
        await jest.advanceTimersByTimeAsync(1);
      }
    });
  };

  // One failed poll burns through usePictoQuery's hardcoded retry: 2 (500ms
  // apart) before the query settles into 'error'. Advance past the interval
  // and both retries in one go so a cycle costs a single `act` flush.
  const flushFailedPoll = async (intervalMs: number) => {
    await flush(intervalMs + 1000);
  };

  beforeEach(() => {
    jest.useFakeTimers();
    getAllFolders.mockReset();
  });

  afterEach(() => {
    jest.useRealTimers();
    focusManager.setFocused(undefined);
  });

  it('backs off to a 10s interval, while focused, once a pending-folder poll errors', async () => {
    focusManager.setFocused(true);
    getAllFolders
      .mockResolvedValueOnce({
        success: true,
        data: { folders: [pendingFolder] },
      })
      .mockRejectedValue(new Error('backend down'));

    const { result } = renderUseFolderOperations();
    await flush(); // initial fetch succeeds; the pending folder starts 1s polling

    const afterMount = getAllFolders.mock.calls.length;
    await flushFailedPoll(1000); // first poll fails -> error state
    expect(result.current.isError).toBe(true);
    const afterFirstError = getAllFolders.mock.calls.length;
    expect(afterFirstError).toBeGreaterThan(afterMount);

    // Still focused and below no cap exists: the error-state poll keeps
    // running on its slower 10s backoff.
    await flushFailedPoll(10000);
    expect(getAllFolders.mock.calls.length).toBeGreaterThan(afterFirstError);
  });

  it('stops the error-state poll while the window is unfocused (refetchIntervalInBackground equivalent)', async () => {
    getAllFolders
      .mockResolvedValueOnce({
        success: true,
        data: { folders: [pendingFolder] },
      })
      .mockRejectedValue(new Error('backend down'));

    const { result } = renderUseFolderOperations();
    await flush();
    await flushFailedPoll(1000); // error state; interval would be 10s if focused
    expect(result.current.isError).toBe(true);
    const afterFirstError = getAllFolders.mock.calls.length;

    // Move to the background: refetchIntervalInBackground only takes a
    // static value, so the error branch checks focus itself instead.
    focusManager.setFocused(false);
    await flush(10000);
    await flush(10000);
    expect(getAllFolders.mock.calls.length).toBe(afterFirstError);

    // Coming back to the foreground resumes the 10s error-state poll.
    focusManager.setFocused(true);
    await flushFailedPoll(10000);
    expect(getAllFolders.mock.calls.length).toBeGreaterThan(afterFirstError);
  });

  it('restarts the 1s poll once the retry button succeeds', async () => {
    focusManager.setFocused(true);
    getAllFolders
      .mockResolvedValueOnce({
        success: true,
        data: { folders: [pendingFolder] },
      })
      .mockRejectedValue(new Error('backend down'));

    const { result } = renderUseFolderOperations();
    await flush();
    await flushFailedPoll(1000); // error state, now polling every 10s
    expect(result.current.isError).toBe(true);

    // The retry button calls refetch(); a successful fetch flips the query
    // back to 'success', so the next interval check polls at 1s again.
    getAllFolders.mockResolvedValue({
      success: true,
      data: { folders: [pendingFolder] },
    });
    await act(async () => {
      await result.current.refetchFolders();
    });
    await flush();
    expect(result.current.isError).toBe(false);
    const afterRetry = getAllFolders.mock.calls.length;

    await flush(1000);
    expect(getAllFolders.mock.calls.length).toBeGreaterThan(afterRetry);
  });
});
