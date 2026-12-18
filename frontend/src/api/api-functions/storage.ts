import { storageEndpoints } from '../apiEndpoints';
import { apiClient } from '../axiosConfig';
import { APIResponse } from '@/types/API';

/** A size plus how many files make it up. */
export interface MediaSize {
  bytes: number;
  count: number;
}

export interface StorageStats {
  /** The user's own photos and videos. Read-only; never deleted from here. */
  library: {
    photos: MediaSize;
    videos: MediaSize;
  };
  /** Regenerable helper files PictoPy created. Safe to clear. */
  cache: {
    thumbnails: MediaSize;
    video_frames: MediaSize;
    total_bytes: number;
  };
  database_bytes: number;
  models_bytes: number;
}

export interface StorageStatsResponse extends APIResponse {
  data: StorageStats;
}

export interface ClearCacheResponse extends APIResponse {
  data: { reclaimed_bytes: number; regenerating?: boolean };
}

export const getStorageStats = async (): Promise<StorageStatsResponse> => {
  const response = await apiClient.get<StorageStatsResponse>(
    storageEndpoints.stats,
  );
  return response.data;
};

export const clearAppCache = async (): Promise<ClearCacheResponse> => {
  const response = await apiClient.post<ClearCacheResponse>(
    storageEndpoints.clearCache,
  );
  return response.data;
};
