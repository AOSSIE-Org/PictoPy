import { useEffect, useRef } from 'react';
import axios from 'axios';
import { useQueryClient } from '@tanstack/react-query';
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

const hasStatus = (error: unknown, status: number): boolean =>
  axios.isAxiosError(error) && error.response?.status === status;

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
  // Closing has to wait for a session that is only just starting.
  const opening = useRef<Promise<unknown>>(Promise.resolve());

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
        // The backend was restarted, and that ends every session.
        return { success: true, data: { ...last, state: 'stopped' } };
      }
    },
    enabled: (query) => isLive(query.state.data?.data),
    refetchInterval: POLL_INTERVAL_MS,
    // The user is looking at the phone, not at this window.
    refetchIntervalInBackground: true,
    retry: false,
    // A long visit to another page must not forget a transfer.
    gcTime: Infinity,
  });
  const session = current.successData;

  const starting = usePictoMutation({
    mutationFn: async () => show(await openSession()),
    retry: false,
  });
  const answering = usePictoMutation({
    mutationFn: async (send: () => Promise<SessionRes>) => show(await send()),
  });
  const answerWith = (send: (id: string) => Promise<SessionRes>) => () => {
    if (session) answering.mutate(() => send(session.id));
  };

  const start = () => {
    opening.current = starting.mutateAsync(undefined).catch(() => undefined);
  };

  const close = async () => {
    const left = cached();
    if (left?.state === 'receiving') return;
    await show(NO_SESSION);
    if (left && isLive(left)) {
      // If this fails, the session ends by itself after ten minutes.
      await stopReceiveSession(left.id).catch(() => undefined);
    }
  };

  useEffect(() => {
    if (!isOpen) return;
    if (!cached()) start();
    return () => {
      void opening.current.then(close);
    };
  }, [isOpen]);

  const hasNewFiles =
    session !== undefined &&
    !isLive(session) &&
    session.files.some((file) => file.state === 'saved');

  useEffect(() => {
    if (!hasNewFiles) return;
    // Goes on after the dialog is closed, because the gallery is what the user
    // looks at then.
    for (const delay of LIBRARY_DELAYS_MS) {
      setTimeout(() => {
        for (const key of LIBRARY_KEYS) {
          void queryClient.invalidateQueries({ queryKey: [key] });
        }
      }, delay);
    }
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
