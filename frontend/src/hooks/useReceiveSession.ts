import { useEffect, useRef } from 'react';
import axios from 'axios';
import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import {
  acceptReceiveSession,
  createReceiveSession,
  declineReceiveSession,
  getReceiveSession,
  stopReceiveSession,
} from '@/api/api-functions';
import {
  usePictoMutation,
  usePictoQuery,
  type BackendRes,
} from '@/hooks/useQueryExtension';
import { ReceiveSession, ReceiveState } from '@/types/Receive';

type SessionRes = BackendRes<ReceiveSession>;

const SESSION_KEY = ['receive-session'];
const NO_SESSION: SessionRes = { success: true };
const POLL_INTERVAL_MS = 1000;

// PictoPy adds new files to the library in the background, about five a second.
const LIBRARY_KEYS = ['images', 'videos'];
const LIBRARY_DELAYS_MS = [0, 10_000, 30_000, 90_000];

const LIVE_STATES: readonly ReceiveState[] = [
  'waiting_for_phone',
  'phone_connected',
  'awaiting_accept',
  'receiving',
];

const isLive = (session: ReceiveSession | undefined): boolean =>
  session !== undefined && LIVE_STATES.includes(session.state);

/** Files that were on their way at the end still get their result. */
const isSettled = (session: ReceiveSession): boolean =>
  !isLive(session) &&
  !session.files.some(
    ({ state }) => state === 'uploading' || state === 'saving',
  );

/** The backend was restarted, and that ends every session. */
const asInterrupted = (session: ReceiveSession): ReceiveSession => ({
  ...session,
  state: isLive(session) ? 'stopped' : session.state,
  files: session.files.map((file) =>
    file.state === 'uploading' || file.state === 'saving'
      ? { ...file, state: 'failed', reason: 'interrupted' }
      : file,
  ),
});

const hasStatus = (error: unknown, status: number): boolean =>
  axios.isAxiosError(error) && error.response?.status === status;

/** Goes on once the dialog is closed, because then the gallery is in view. */
const refreshLibrary = (queryClient: QueryClient) => {
  for (const delay of LIBRARY_DELAYS_MS) {
    setTimeout(() => {
      for (const key of LIBRARY_KEYS) {
        void queryClient.invalidateQueries({ queryKey: [key] });
      }
    }, delay);
  }
};

/** Copying a long video to another drive can take minutes. */
const untilSaved = async (id: string): Promise<void> => {
  const isStillSaving = async () => {
    try {
      // A new session may have started, but the answer also names this one.
      const { data } = await getReceiveSession();
      return data?.saving_sessions.includes(id);
    } catch (error) {
      // Only a restarted backend has forgotten it. Anything else may pass.
      return !hasStatus(error, 404);
    }
  };
  while (await isStillSaving()) {
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
  }
};

/** What a session still saves once it is out of view has to show up as well. */
const finishOutOfView = async (
  queryClient: QueryClient,
  session: ReceiveSession | undefined,
): Promise<void> => {
  if (!session || isLive(session) || isSettled(session)) return;
  // The gallery can show its other files already.
  refreshLibrary(queryClient);
  await untilSaved(session.id);
  refreshLibrary(queryClient);
};

/** A new session, or the one of the phone that is connected already. */
const openSession = async (): Promise<SessionRes> => {
  try {
    return await createReceiveSession();
  } catch (error) {
    if (!hasStatus(error, 409)) throw error;
    return getReceiveSession();
  }
};

export interface UseReceiveSessionResult {
  /** Undefined until one has started. */
  session: ReceiveSession | undefined;
  isStarting: boolean;
  /** Why no session could be started. */
  startError: string | undefined;
  /** The backend does not answer, so the session may be out of date. */
  isLost: boolean;
  /** The user's last click is still on its way. */
  isBusy: boolean;
  start: () => void;
  accept: () => void;
  decline: () => void;
  stop: () => void;
}

/**
 * Follows one receive session while its dialog is open.
 *
 * Closing the dialog ends the session, unless files are arriving. Those keep
 * coming, and opening the dialog again shows how far they are or how it ended.
 */
export function useReceiveSession(isOpen: boolean): UseReceiveSessionResult {
  const queryClient = useQueryClient();
  // Starting, answering and closing happen one after the other. Otherwise a
  // late reply could bring back an old session or end the wrong one.
  const steps = useRef<Promise<unknown>>(Promise.resolve());
  const then = (step: () => Promise<unknown>) => {
    steps.current = steps.current.then(step).catch(() => undefined);
  };

  const cached = () => queryClient.getQueryData<SessionRes>(SESSION_KEY)?.data;

  const show = async (response: SessionRes): Promise<SessionRes> => {
    // A poll that is still under way would bring back the state from before.
    await queryClient.cancelQueries({ queryKey: SESSION_KEY });
    queryClient.setQueryData(SESSION_KEY, response);
    return response;
  };

  const current = usePictoQuery<SessionRes, unknown, ReceiveSession>({
    queryKey: SESSION_KEY,
    queryFn: async () => {
      try {
        return await getReceiveSession();
      } catch (error) {
        const last = cached();
        if (!last || !hasStatus(error, 404)) throw error;
        return { success: true, data: asInterrupted(last) };
      }
    },
    enabled: (query) => {
      const last = query.state.data?.data;
      return last !== undefined && !isSettled(last);
    },
    refetchInterval: POLL_INTERVAL_MS,
    // The user is looking at the phone, not at this window.
    refetchIntervalInBackground: true,
    retry: false,
    // A long visit to another page must not forget a transfer.
    gcTime: Infinity,
  });
  const session = current.successData;

  const starting = usePictoMutation({
    mutationFn: async () => {
      // Before asking, because a poll may find the new session first.
      void finishOutOfView(queryClient, cached());
      return show(await openSession());
    },
    retry: false,
  });
  const answering = usePictoMutation({
    mutationFn: async (send: () => Promise<SessionRes>) => show(await send()),
  });
  const answerWith = (send: (id: string) => Promise<SessionRes>) => () => {
    if (!session) return;
    const answer = answering
      .mutateAsync(() => send(session.id))
      .catch(() => undefined);
    then(() => answer);
  };

  const start = () => then(() => starting.mutateAsync(undefined));

  const close = async () => {
    const left = cached();
    if (left?.state === 'receiving') return;
    void finishOutOfView(queryClient, left);
    await show(NO_SESSION);
    if (left && isLive(left)) {
      // If this fails, the session ends by itself after a while.
      await stopReceiveSession(left.id).catch(() => undefined);
    }
  };

  useEffect(() => {
    if (!isOpen) return;
    then(async () => {
      if (!cached()) await starting.mutateAsync(undefined);
    });
    return () => then(close);
  }, [isOpen]);

  const hasNewFiles =
    session !== undefined &&
    isSettled(session) &&
    session.files.some((file) => file.state === 'saved');

  useEffect(() => {
    if (hasNewFiles) refreshLibrary(queryClient);
  }, [hasNewFiles, queryClient]);

  return {
    session,
    isStarting: starting.isPending,
    startError: starting.errorMessage,
    isLost: current.isError,
    isBusy: answering.isPending,
    start,
    accept: answerWith(acceptReceiveSession),
    decline: answerWith(declineReceiveSession),
    stop: answerWith(stopReceiveSession),
  };
}
