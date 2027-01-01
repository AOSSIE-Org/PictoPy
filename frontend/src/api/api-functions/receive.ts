import { receiveEndpoints } from '../apiEndpoints';
import { apiClient } from '../axiosConfig';
import type { BackendRes } from '@/hooks/useQueryExtension';
import { ReceiveSession } from '@/types/Receive';

/**
 * Start waiting for a phone. Refused with a 409 while one is connected
 */
export const createReceiveSession = async (): Promise<
  BackendRes<ReceiveSession>
> => {
  const response = await apiClient.post(receiveEndpoints.createSession);
  return response.data;
};

/**
 * The latest session, including how it ended
 */
export const getReceiveSession = async (): Promise<
  BackendRes<ReceiveSession>
> => {
  const response = await apiClient.get(receiveEndpoints.getCurrentSession);
  return response.data;
};

/**
 * Let the connected phone send the files it asked about
 * @param sessionId - Receive session ID
 */
export const acceptReceiveSession = async (
  sessionId: string,
): Promise<BackendRes<ReceiveSession>> => {
  const response = await apiClient.post(
    receiveEndpoints.acceptSession(sessionId),
  );
  return response.data;
};

/**
 * Turn the connected phone away. Nothing is saved
 * @param sessionId - Receive session ID
 */
export const declineReceiveSession = async (
  sessionId: string,
): Promise<BackendRes<ReceiveSession>> => {
  const response = await apiClient.post(
    receiveEndpoints.declineSession(sessionId),
  );
  return response.data;
};

/**
 * End the session. Files that are already saved stay
 * @param sessionId - Receive session ID
 */
export const stopReceiveSession = async (
  sessionId: string,
): Promise<BackendRes<ReceiveSession>> => {
  const response = await apiClient.delete(
    receiveEndpoints.stopSession(sessionId),
  );
  return response.data;
};
