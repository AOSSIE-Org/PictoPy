import React from 'react';
import { renderHook, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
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

    result.current.deleteFolders(['folder-1']);

    await waitFor(() => {
      expect(clustersKeyCalls(invalidateSpy).length).toBeGreaterThan(0);
    });
  });

  it('invalidates the memories query when folder deletion succeeds', async () => {
    // Deleting invalidates the 5-minute cache, so the UI reflects the backend's
    // synchronous delete straight away.
    deleteFolders.mockResolvedValueOnce({ success: true, data: {} });
    const { result, invalidateSpy } = renderUseFolderOperations();

    result.current.deleteFolders(['folder-1']);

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

    result.current.deleteFolders(['folder-1']);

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

  it('sends every selected folder in a single delete request', async () => {
    deleteFolders.mockResolvedValueOnce({ success: true, data: {} });
    const { result } = renderUseFolderOperations();

    result.current.deleteFolders(['folder-1', 'folder-2']);

    await waitFor(() =>
      expect(deleteFolders).toHaveBeenCalledWith({
        folder_ids: ['folder-1', 'folder-2'],
        keep_subfolders: true,
      }),
    );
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
