import { useCallback, useEffect, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  startGlobalReclustering,
  getGlobalReclusterStatus,
  GlobalReclusterStatusData,
} from '@/api/api-functions/face_clusters';
import {
  usePictoMutation,
  usePictoQuery,
  type BackendRes,
} from '@/hooks/useQueryExtension';
import { getErrorMessage } from '@/lib/utils';

const POLL_INTERVAL_MS = 2000;

interface ReclusterState {
  isPending: boolean;
  isSuccess: boolean;
  isError: boolean;
  error: Error | undefined;
  successData: GlobalReclusterStatusData | undefined;
  successMessage: string | undefined;
  errorMessage: string | undefined;
}

const idleState: ReclusterState = {
  isPending: false,
  isSuccess: false,
  isError: false,
  error: undefined,
  successData: undefined,
  successMessage: undefined,
  errorMessage: undefined,
};

export type UseGlobalReclusterResult = ReclusterState & { trigger: () => void };

// Rejections can be plain objects, not Errors, but state promises an Error.
const toError = (err: unknown): Error =>
  err instanceof Error ? err : new Error(getErrorMessage(err));

const startRecluster = async () => {
  const res = await startGlobalReclustering();
  if (!res.data?.task_id) {
    throw new Error('Backend did not return a task_id for reclustering.');
  }
  return res;
};

// Starts the backend's recluster job and polls it until it completes or fails.
export function useGlobalRecluster(): UseGlobalReclusterResult {
  const queryClient = useQueryClient();
  const [taskId, setTaskId] = useState<string | null>(null);

  // A retry would only delay a failure the user should see right away.
  const start = usePictoMutation({
    mutationFn: startRecluster,
    retry: false,
  });

  const status = usePictoQuery<
    BackendRes<GlobalReclusterStatusData>,
    unknown,
    GlobalReclusterStatusData
  >({
    queryKey: ['global-recluster', taskId],
    queryFn: () => getGlobalReclusterStatus(taskId as string),
    enabled: taskId !== null,
    retry: false,
    // A settled result never changes, and refetching it after the backend
    // reaps it would turn a finished run into a 404.
    staleTime: Infinity,
    // With no data, a failed first poll is stale and focus or reconnect would refetch it.
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    // A failed poll keeps the last 'running' data, so stop on the error itself.
    refetchInterval: (query) =>
      query.state.status !== 'error' &&
      query.state.data?.data?.status === 'running'
        ? POLL_INTERVAL_MS
        : false,
    // A minimized window must keep polling, or the result can be reaped first.
    refetchIntervalInBackground: true,
  });

  const { mutate } = start;
  const trigger = useCallback(() => {
    setTaskId(null);
    // Per-call onSuccess fires only for the latest mutate, so a rapid second
    // trigger can't leave the first run's task being polled.
    mutate(undefined, {
      onSuccess: (res) => {
        const id = res.data?.task_id ?? null;
        // A retry can get the same still-running task back; drop its cached failure.
        queryClient.removeQueries({
          queryKey: ['global-recluster', id],
          exact: true,
        });
        setTaskId(id);
      },
    });
  }, [mutate, queryClient]);

  const result = taskId !== null ? status.data : undefined;
  const isSettled = result !== undefined && result.data?.status !== 'running';

  useEffect(() => {
    if (isSettled) {
      void queryClient.invalidateQueries({ queryKey: ['clusters'] });
    }
  }, [isSettled, taskId, queryClient]);

  // Memoized so `error` keeps its identity; feedback effects depend on it.
  const state = useMemo<ReclusterState>(() => {
    if (start.isError) {
      return {
        ...idleState,
        isError: true,
        error: toError(start.error),
        errorMessage: getErrorMessage(start.error),
      };
    }
    if (taskId !== null && status.isError) {
      return {
        ...idleState,
        isError: true,
        error: toError(status.error),
        errorMessage: getErrorMessage(status.error),
      };
    }
    if (result !== undefined && isSettled) {
      if (!result.success || result.data?.status === 'error') {
        return {
          ...idleState,
          isError: true,
          error: new Error(result.message || 'Global reclustering failed.'),
          errorMessage: result.message,
        };
      }
      return {
        ...idleState,
        isSuccess: true,
        successData: result.data,
        successMessage: result.message,
      };
    }
    return { ...idleState, isPending: start.isPending || taskId !== null };
  }, [
    start.isError,
    start.error,
    start.isPending,
    taskId,
    status.isError,
    status.error,
    result,
    isSettled,
  ]);

  return { trigger, ...state };
}
