import React from 'react';
import { act, renderHook } from '@testing-library/react';
import {
  QueryClient,
  QueryClientProvider,
  focusManager,
} from '@tanstack/react-query';
import {
  acceptReceiveSession,
  createReceiveSession,
  declineReceiveSession,
  getReceiveSession,
  stopReceiveSession,
} from '@/api/api-functions';
import { useReceiveSession } from '@/hooks/useReceiveSession';
import { ReceiveFile, ReceiveSession, ReceiveState } from '@/types/Receive';

jest.mock('@/api/api-functions', () => ({
  acceptReceiveSession: jest.fn(),
  createReceiveSession: jest.fn(),
  declineReceiveSession: jest.fn(),
  getReceiveSession: jest.fn(),
  stopReceiveSession: jest.fn(),
}));

const mockCreate = jest.mocked(createReceiveSession);
const mockGet = jest.mocked(getReceiveSession);
const mockAccept = jest.mocked(acceptReceiveSession);
const mockDecline = jest.mocked(declineReceiveSession);
const mockStop = jest.mocked(stopReceiveSession);

const POLL_INTERVAL_MS = 1000;

const photo: ReceiveFile = {
  name: 'IMG_1.jpg',
  size: 100,
  received: 100,
  state: 'saved',
  reason: null,
};

const answer = (
  state: ReceiveState,
  id = 's1',
  files: ReceiveFile[] = [],
  saving_sessions = files.some((file) => file.state === 'saving') ? [id] : [],
): { success: true; data: ReceiveSession } => ({
  success: true,
  data: {
    id,
    state,
    is_paused: false,
    code: null,
    urls: [],
    device_name: null,
    file_count: null,
    total_bytes: null,
    bits_per_second: 0,
    files,
    saving_sessions,
  },
});

const failure = (status: number) => ({
  isAxiosError: true,
  message: 'Request failed',
  response: { status, data: {} },
});
const noAnswer = { isAxiosError: true, message: 'Network Error' };

function setup(isOpen = true) {
  const queryClient = new QueryClient();
  const invalidate = jest.spyOn(queryClient, 'invalidateQueries');
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const render = (startsOpen: boolean) =>
    renderHook(({ open }) => useReceiveSession(open), {
      wrapper,
      initialProps: { open: startsOpen },
    });
  return { ...render(isOpen), invalidate, renderAgain: render };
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

/** An answer that arrives only when the test says so. */
const later = <T,>() => {
  let arrive: (value: T) => void = () => undefined;
  const promise = new Promise<T>((resolve) => {
    arrive = resolve;
  });
  return { promise, arrive };
};

beforeEach(() => {
  jest.useFakeTimers();
  for (const mock of [mockCreate, mockGet, mockAccept, mockDecline, mockStop]) {
    mock.mockReset();
  }
  mockCreate.mockResolvedValue(answer('waiting_for_phone'));
  mockStop.mockResolvedValue(answer('stopped'));
});

afterEach(() => {
  jest.useRealTimers();
});

describe('useReceiveSession', () => {
  test('follows a session from start to finish, then stops asking', async () => {
    const { result } = setup();
    expect(result.current.session).toBeUndefined();

    await flush();
    expect(result.current.session?.state).toBe('waiting_for_phone');

    for (const state of [
      'phone_connected',
      'awaiting_accept',
      'receiving',
      'completed',
    ] as const) {
      mockGet.mockResolvedValue(answer(state));
      await flush(POLL_INTERVAL_MS);
      expect(result.current.session?.state).toBe(state);
    }

    mockGet.mockClear();
    await flush(POLL_INTERVAL_MS * 5);
    expect(mockGet).not.toHaveBeenCalled();
    expect(mockCreate).toHaveBeenCalledTimes(1);
  });

  test('asks nothing while the dialog is closed', async () => {
    setup(false);
    await flush(POLL_INTERVAL_MS * 3);
    expect(mockCreate).not.toHaveBeenCalled();
    expect(mockGet).not.toHaveBeenCalled();
  });

  test('keeps asking while the window is in the background', async () => {
    mockGet.mockResolvedValue(answer('receiving'));
    focusManager.setFocused(false);
    try {
      const { result } = setup();
      await flush(POLL_INTERVAL_MS);
      expect(result.current.session?.state).toBe('receiving');
    } finally {
      focusManager.setFocused(undefined);
    }
  });

  test('follows the phone that is connected already', async () => {
    mockCreate.mockRejectedValue(failure(409));
    mockGet.mockResolvedValue(answer('receiving'));

    const { result } = setup();
    await flush();

    expect(result.current.session?.state).toBe('receiving');
    expect(result.current.startError).toBeUndefined();
  });

  test('says why it could not start, and can try again', async () => {
    mockCreate.mockRejectedValueOnce({
      ...failure(500),
      response: { data: { detail: { message: 'The folder is read-only' } } },
    });
    const { result } = setup();
    await flush();
    expect(result.current.startError).toBe('The folder is read-only');
    expect(result.current.session).toBeUndefined();

    act(() => result.current.start());
    await flush();
    expect(result.current.startError).toBeUndefined();
    expect(result.current.session?.state).toBe('waiting_for_phone');
  });

  test('says so if the backend could not be reached at the start', async () => {
    mockCreate.mockRejectedValueOnce(noAnswer);
    const { result } = setup();
    await flush();
    expect(result.current.startError).toMatch(/Network Error/);
  });

  describe('answering', () => {
    test.each([
      ['accept', mockAccept, 'receiving'],
      ['decline', mockDecline, 'declined'],
      ['stop', mockStop, 'stopped'],
    ] as const)('%s takes effect at once', async (action, mock, state) => {
      mockCreate.mockResolvedValue(answer('awaiting_accept'));
      mock.mockResolvedValue(answer(state));
      const { result } = setup();
      await flush();

      act(() => result.current[action]());
      await flush();

      expect(mock).toHaveBeenCalledWith('s1');
      expect(result.current.session?.state).toBe(state);
    });

    test('a file that was still being saved gets its result', async () => {
      const saving: ReceiveFile = { ...photo, state: 'saving' };
      mockCreate.mockResolvedValue(answer('receiving', 's1', [saving]));
      mockStop.mockResolvedValue(answer('stopped', 's1', [saving]));
      const { result, invalidate } = setup();
      await flush();

      act(() => result.current.stop());
      await flush();
      expect(invalidate).not.toHaveBeenCalled();

      mockGet.mockResolvedValue(answer('stopped', 's1', [photo]));
      await flush(POLL_INTERVAL_MS);
      expect(result.current.session?.files).toEqual([photo]);
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ['images'] });

      mockGet.mockClear();
      await flush(POLL_INTERVAL_MS * 3);
      expect(mockGet).not.toHaveBeenCalled();
    });

    test('an answer from before the click changes nothing', async () => {
      mockCreate.mockResolvedValue(answer('awaiting_accept'));
      mockAccept.mockResolvedValue(answer('receiving'));
      const slow = later<ReturnType<typeof answer>>();
      mockGet.mockReturnValueOnce(slow.promise);
      const { result } = setup();
      await flush(POLL_INTERVAL_MS);

      act(() => result.current.accept());
      await flush();
      slow.arrive(answer('awaiting_accept'));
      await flush();

      expect(result.current.session?.state).toBe('receiving');
    });
  });

  describe('closing the dialog', () => {
    test.each([
      'waiting_for_phone',
      'phone_connected',
      'awaiting_accept',
    ] as const)('ends a session that is %s', async (state) => {
      mockCreate.mockResolvedValue(answer(state));
      const { result, rerender } = setup();
      await flush();

      rerender({ open: false });
      await flush();
      expect(mockStop).toHaveBeenCalledWith('s1');
      expect(result.current.session).toBeUndefined();

      mockGet.mockClear();
      await flush(POLL_INTERVAL_MS * 3);
      expect(mockGet).not.toHaveBeenCalled();
    });

    test('ends a session that had only just started', async () => {
      const slow = later<ReturnType<typeof answer>>();
      mockCreate.mockReturnValueOnce(slow.promise);
      const { result, rerender } = setup();
      await flush();

      rerender({ open: false });
      await flush();
      expect(mockStop).not.toHaveBeenCalled();

      slow.arrive(answer('waiting_for_phone'));
      await flush();
      expect(mockStop).toHaveBeenCalledWith('s1');
      expect(result.current.session).toBeUndefined();
    });

    test('opening it again right away ends up with the new session', async () => {
      const slow = later<ReturnType<typeof answer>>();
      mockCreate
        .mockReturnValueOnce(slow.promise)
        .mockResolvedValue(answer('waiting_for_phone', 's2'));
      const { result, rerender } = setup();
      await flush();
      rerender({ open: false });
      rerender({ open: true });
      await flush();

      slow.arrive(answer('waiting_for_phone', 's1'));
      await flush();
      expect(mockStop.mock.calls).toEqual([['s1']]);
      expect(result.current.session?.id).toBe('s2');
    });

    test('right after Accept lets the transfer go on', async () => {
      mockCreate.mockResolvedValue(answer('awaiting_accept'));
      const slow = later<ReturnType<typeof answer>>();
      mockAccept.mockReturnValueOnce(slow.promise);
      const { result, rerender } = setup();
      await flush();

      act(() => result.current.accept());
      rerender({ open: false });
      await flush();
      slow.arrive(answer('receiving'));
      await flush();
      expect(mockStop).not.toHaveBeenCalled();
      expect(result.current.session?.state).toBe('receiving');
    });

    test('lets a transfer go on, and shows it again later', async () => {
      mockCreate.mockResolvedValue(answer('receiving'));
      mockGet.mockResolvedValue(answer('receiving'));
      const { result, rerender } = setup();
      await flush();

      rerender({ open: false });
      await flush(POLL_INTERVAL_MS * 2);
      expect(mockStop).not.toHaveBeenCalled();

      mockGet.mockResolvedValue(answer('completed', 's1', [photo]));
      await flush(POLL_INTERVAL_MS);
      rerender({ open: true });
      await flush();
      expect(result.current.session?.state).toBe('completed');
      expect(mockCreate).toHaveBeenCalledTimes(1);
    });

    test('a transfer is still there after a visit to another page', async () => {
      mockCreate.mockResolvedValue(answer('receiving'));
      const { unmount, renderAgain } = setup();
      await flush();
      unmount();
      await flush(60 * 60 * 1000);
      expect(mockStop).not.toHaveBeenCalled();

      mockGet.mockResolvedValue(answer('completed'));
      const { result } = renderAgain(true);
      await flush();
      expect(result.current.session?.state).toBe('completed');
      expect(mockCreate).toHaveBeenCalledTimes(1);
    });

    test('forgets a result once it was seen', async () => {
      mockCreate.mockResolvedValueOnce(answer('completed'));
      const { result, rerender } = setup();
      await flush();

      rerender({ open: false });
      await flush();
      expect(mockStop).not.toHaveBeenCalled();

      mockCreate.mockResolvedValue(answer('waiting_for_phone', 's2'));
      rerender({ open: true });
      await flush();
      expect(result.current.session?.id).toBe('s2');
    });

    test('right after Stop shows what has arrived', async () => {
      const unfinished: ReceiveFile = { ...photo, state: 'uploading' };
      const stopped = answer('stopped', 's1', [photo, unfinished]);
      mockCreate.mockResolvedValue(stopped);
      mockGet.mockResolvedValue(stopped);
      const { rerender, invalidate } = setup();
      await flush();
      expect(invalidate).not.toHaveBeenCalled();

      rerender({ open: false });
      await flush();
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ['images'] });

      mockGet.mockClear();
      await flush(POLL_INTERVAL_MS * 3);
      expect(mockGet).not.toHaveBeenCalled();
    });

    describe('while its last file is still being saved', () => {
      const saving = answer('stopped', 's1', [{ ...photo, state: 'saving' }]);

      beforeEach(() => {
        mockCreate.mockResolvedValueOnce(saving);
        mockGet.mockResolvedValue(saving);
      });

      test('the gallery shows the others at once, and that one later', async () => {
        const { rerender, invalidate } = setup();
        await flush();
        expect(invalidate).not.toHaveBeenCalled();
        rerender({ open: false });
        await flush();
        expect(invalidate).toHaveBeenCalledWith({ queryKey: ['images'] });

        // An answer that gets lost now and then does not matter.
        mockGet.mockRejectedValueOnce(noAnswer);
        await flush(5 * 60 * 1000);
        invalidate.mockClear();
        mockGet.mockResolvedValue(answer('stopped', 's1', [photo]));
        await flush(POLL_INTERVAL_MS);
        expect(invalidate).toHaveBeenCalledWith({ queryKey: ['images'] });
        expect(invalidate).toHaveBeenCalledWith({ queryKey: ['videos'] });

        mockGet.mockClear();
        await flush(POLL_INTERVAL_MS * 3);
        expect(mockGet).not.toHaveBeenCalled();
      });

      test.each(['opening the dialog again', 'Start again'])(
        'it still shows up if %s starts a new session',
        async (way) => {
          const { result, rerender, invalidate } = setup();
          await flush();

          const next = answer('waiting_for_phone', 's2', [], ['s1']);
          const slow = later<typeof next>();
          mockCreate.mockReturnValueOnce(slow.promise);
          mockGet.mockResolvedValue(next);
          if (way === 'Start again') {
            act(() => result.current.start());
          } else {
            rerender({ open: false });
            rerender({ open: true });
          }
          // A poll can find the new session before this is answered.
          await flush(POLL_INTERVAL_MS);
          slow.arrive(next);
          await flush();
          expect(result.current.session?.id).toBe('s2');
          expect(invalidate).toHaveBeenCalledWith({ queryKey: ['images'] });

          await flush(5 * 60 * 1000);
          invalidate.mockClear();
          await flush(POLL_INTERVAL_MS * 3);
          expect(invalidate).not.toHaveBeenCalled();

          mockGet.mockResolvedValue(answer('waiting_for_phone', 's2'));
          await flush(POLL_INTERVAL_MS);
          expect(invalidate).toHaveBeenCalledWith({ queryKey: ['images'] });
          expect(invalidate).toHaveBeenCalledWith({ queryKey: ['videos'] });
        },
      );

      test('nobody waits for it after a restart of the backend', async () => {
        const { rerender } = setup();
        await flush();
        rerender({ open: false });
        await flush();

        mockGet.mockRejectedValue(failure(404));
        await flush(POLL_INTERVAL_MS);
        mockGet.mockClear();
        await flush(POLL_INTERVAL_MS * 3);
        expect(mockGet).not.toHaveBeenCalled();
      });
    });
  });

  describe('a backend that stops answering', () => {
    test('is reported, and forgotten once it is back', async () => {
      mockCreate.mockResolvedValue(answer('receiving'));
      mockGet.mockRejectedValue(noAnswer);
      const { result } = setup();
      await flush();
      expect(result.current.isLost).toBe(false);

      await flush(POLL_INTERVAL_MS);
      expect(result.current.isLost).toBe(true);
      expect(result.current.session?.state).toBe('receiving');

      mockGet.mockResolvedValue(answer('receiving'));
      await flush(POLL_INTERVAL_MS);
      expect(result.current.isLost).toBe(false);
    });

    test('has ended the session if it was restarted', async () => {
      const unfinished: ReceiveFile = { ...photo, state: 'uploading' };
      mockCreate.mockResolvedValue(
        answer('receiving', 's1', [photo, unfinished]),
      );
      mockGet.mockRejectedValue(failure(404));
      const { result } = setup();
      await flush(POLL_INTERVAL_MS);

      expect(result.current.isLost).toBe(false);
      expect(result.current.session?.state).toBe('stopped');
      expect(result.current.session?.files).toEqual([
        photo,
        { ...unfinished, state: 'failed', reason: 'interrupted' },
      ]);

      mockGet.mockClear();
      await flush(POLL_INTERVAL_MS * 3);
      expect(mockGet).not.toHaveBeenCalled();
    });
  });

  describe('the library', () => {
    test('is refreshed until the new files have had time to show up', async () => {
      mockCreate.mockResolvedValue(answer('receiving', 's1', [photo]));
      const { invalidate, rerender } = setup();
      await flush();
      expect(invalidate).not.toHaveBeenCalled();

      const other: ReceiveFile = { ...photo, state: 'failed' };
      mockGet.mockResolvedValue(answer('completed', 's1', [photo, other]));
      await flush(POLL_INTERVAL_MS);
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ['images'] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ['videos'] });

      rerender({ open: false });
      invalidate.mockClear();
      await flush(100_000);
      expect(invalidate).toHaveBeenCalledTimes(6);
    });

    test('is left alone if nothing new arrived', async () => {
      mockCreate.mockResolvedValue(
        answer('completed', 's1', [{ ...photo, state: 'duplicate' }]),
      );
      const { invalidate } = setup();
      await flush(100_000);
      expect(invalidate).not.toHaveBeenCalled();
    });
  });
});
