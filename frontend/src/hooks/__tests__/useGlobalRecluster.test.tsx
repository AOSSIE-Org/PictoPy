import React from 'react';
import { renderHook, act } from '@testing-library/react';
import {
  QueryClient,
  QueryClientProvider,
  focusManager,
  onlineManager,
} from '@tanstack/react-query';
import QueryClientProviders from '@/config/QueryClientProvider';
import { useGlobalRecluster } from '@/hooks/useGlobalRecluster';
import {
  startGlobalReclustering,
  getGlobalReclusterStatus,
} from '@/api/api-functions/face_clusters';

jest.mock('@/api/api-functions/face_clusters', () => ({
  startGlobalReclustering: jest.fn(),
  getGlobalReclusterStatus: jest.fn(),
}));

const mockStart = startGlobalReclustering as jest.MockedFunction<
  typeof startGlobalReclustering
>;
const mockStatus = getGlobalReclusterStatus as jest.MockedFunction<
  typeof getGlobalReclusterStatus
>;

const POLL_INTERVAL_MS = 2000;

const startOk = { success: true, message: 'started', data: { task_id: 'abc' } };
const running = {
  success: true,
  data: {
    status: 'running' as const,
    clusters_created: null,
    faces_skipped: null,
  },
};
const complete = {
  success: true,
  message: 'done',
  data: { status: 'complete' as const, clusters_created: 3, faces_skipped: 1 },
};
const errored = {
  success: false,
  message: 'reclustering failed',
  data: {
    status: 'error' as const,
    clusters_created: null,
    faces_skipped: null,
  },
};

function setup() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const utils = renderHook(() => useGlobalRecluster(), { wrapper });
  return { ...utils, invalidateSpy };
}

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

beforeEach(() => {
  jest.useFakeTimers();
  mockStart.mockReset();
  mockStatus.mockReset();
});

afterEach(() => {
  jest.useRealTimers();
});

describe('useGlobalRecluster', () => {
  test('polls until the job completes successfully', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockResolvedValueOnce(running).mockResolvedValueOnce(complete);

    const { result, invalidateSpy } = setup();

    act(() => {
      result.current.trigger();
    });

    await flush(); // start resolves, first poll -> running
    expect(mockStatus).toHaveBeenCalledTimes(1);
    expect(result.current.isPending).toBe(true);

    await flush(POLL_INTERVAL_MS); // scheduled poll -> complete
    expect(result.current.isSuccess).toBe(true);
    expect(result.current.successData).toEqual(complete.data);
    expect(result.current.successMessage).toBe('done');
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['clusters'] });
  });

  test('does not poll a finished run again, even on window focus', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockResolvedValueOnce(complete);

    const { result } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush();
    expect(result.current.isSuccess).toBe(true);

    // Once the backend reaps the result, a refetch would turn this into a 404.
    act(() => {
      window.dispatchEvent(new Event('visibilitychange'));
      window.dispatchEvent(new Event('focus'));
    });
    await flush(POLL_INTERVAL_MS * 3);

    expect(mockStatus).toHaveBeenCalledTimes(1);
    expect(result.current.isSuccess).toBe(true);
  });

  test('keeps polling while the window is in the background', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockResolvedValueOnce(running).mockResolvedValueOnce(complete);
    focusManager.setFocused(false);
    try {
      const { result } = setup();
      act(() => {
        result.current.trigger();
      });
      await flush();
      await flush(POLL_INTERVAL_MS);

      expect(mockStatus).toHaveBeenCalledTimes(2);
      expect(result.current.isSuccess).toBe(true);
    } finally {
      focusManager.setFocused(undefined);
    }
  });

  test('runs and polls offline under the app provider', async () => {
    // The backend is local, so offline must not pause the start or the polls.
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockResolvedValueOnce(running).mockResolvedValueOnce(complete);
    onlineManager.setOnline(false);
    try {
      const { result } = renderHook(() => useGlobalRecluster(), {
        wrapper: QueryClientProviders,
      });
      act(() => {
        result.current.trigger();
      });
      await flush();
      await flush(POLL_INTERVAL_MS);

      expect(mockStart).toHaveBeenCalledTimes(1);
      expect(mockStatus).toHaveBeenCalledTimes(2);
      expect(result.current.isSuccess).toBe(true);
    } finally {
      onlineManager.setOnline(true);
    }
  });

  test('stops polling when a status request fails mid-run', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus
      .mockResolvedValueOnce(running)
      .mockRejectedValue(new Error('network down'));

    const { result } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush(); // running
    await flush(POLL_INTERVAL_MS); // rejects
    expect(result.current.isError).toBe(true);
    expect(mockStatus).toHaveBeenCalledTimes(2);

    await flush(POLL_INTERVAL_MS * 3);
    expect(mockStatus).toHaveBeenCalledTimes(2);
  });

  test('does not refetch a failed first poll on window focus', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockRejectedValue(new Error('network down'));

    const { result } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush();
    expect(result.current.isError).toBe(true);
    expect(mockStatus).toHaveBeenCalledTimes(1);

    // With no data cached the query counts as stale, whatever its staleTime.
    act(() => {
      window.dispatchEvent(new Event('visibilitychange'));
      window.dispatchEvent(new Event('focus'));
    });
    await flush(POLL_INTERVAL_MS);

    expect(mockStatus).toHaveBeenCalledTimes(1);
  });

  test('does not refetch a failed first poll on reconnect', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockRejectedValue(new Error('network down'));

    const { result } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush();
    expect(result.current.isError).toBe(true);
    expect(mockStatus).toHaveBeenCalledTimes(1);

    // Coming back online refetches stale queries, and this one has no data.
    act(() => {
      onlineManager.setOnline(false);
      onlineManager.setOnline(true);
    });
    await flush(POLL_INTERVAL_MS);

    expect(mockStatus).toHaveBeenCalledTimes(1);
    expect(result.current.isError).toBe(true);
    expect(result.current.isPending).toBe(false);
  });

  test('a retry polls the same task again after a failed poll', async () => {
    // The backend hands back the still-running task on the second start.
    mockStart.mockResolvedValue(startOk);
    mockStatus
      .mockResolvedValueOnce(running)
      .mockRejectedValueOnce(new Error('network down'))
      .mockResolvedValueOnce(complete);

    const { result } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush();
    await flush(POLL_INTERVAL_MS);
    expect(result.current.isError).toBe(true);

    act(() => {
      result.current.trigger();
    });
    await flush();

    expect(mockStatus).toHaveBeenCalledTimes(3);
    expect(result.current.isSuccess).toBe(true);
  });

  test('sets an error when the job reports failure', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockResolvedValue(errored);

    const { result, invalidateSpy } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush();

    expect(result.current.isError).toBe(true);
    expect(result.current.errorMessage).toBe('reclustering failed');
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['clusters'] });
  });

  test('sets an error when starting the job fails', async () => {
    mockStart.mockRejectedValue(new Error('network down'));

    const { result } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush();

    expect(result.current.isError).toBe(true);
    expect(mockStatus).not.toHaveBeenCalled();
  });

  test('sets an error when the status request itself rejects (e.g. 404 for an aged-out task)', async () => {
    mockStart.mockResolvedValue(startOk);
    const notFound = {
      isAxiosError: true,
      message: 'Request failed with status code 404',
      code: 'ERR_BAD_REQUEST',
      response: { status: 404, data: {} },
    };
    mockStatus.mockRejectedValue(notFound);

    const { result, invalidateSpy } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush();

    expect(result.current.isError).toBe(true);
    expect(result.current.errorMessage).toBe(
      'ERR_BAD_REQUEST: Request failed with status code 404',
    );
    expect(result.current.error).toBeInstanceOf(Error);
    expect(invalidateSpy).not.toHaveBeenCalled();
  });

  test('stops polling after unmount', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockResolvedValue(running);

    const { result, unmount } = setup();
    act(() => {
      result.current.trigger();
    });
    await flush(); // first poll
    expect(mockStatus).toHaveBeenCalledTimes(1);

    unmount();
    await flush(POLL_INTERVAL_MS * 3);
    // No further polls once unmounted.
    expect(mockStatus).toHaveBeenCalledTimes(1);
  });

  test('a rapid second trigger does not leave a second poll loop running', async () => {
    mockStart.mockResolvedValue(startOk);
    mockStatus.mockResolvedValue(running);

    const { result } = setup();
    // Both triggers fire before startGlobalReclustering resolves.
    act(() => {
      result.current.trigger();
      result.current.trigger();
    });

    await flush(); // both starts resolve; only the latest run may poll
    expect(mockStatus).toHaveBeenCalledTimes(1);

    const callsBefore = mockStatus.mock.calls.length;
    await flush(POLL_INTERVAL_MS); // exactly one loop advances
    expect(mockStatus.mock.calls.length).toBe(callsBefore + 1);
  });
});
