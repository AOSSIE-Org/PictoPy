import React, { useCallback, useState } from 'react';
import {
  HardDrive,
  Trash2,
  ShieldCheck,
  Info,
  Image,
  Film,
} from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { usePictoQuery, usePictoMutation } from '@/hooks/useQueryExtension';
import {
  getStorageStats,
  clearAppCache,
  type StorageStats,
} from '@/api/api-functions';
import SettingsCard from './SettingsCard';
import axios from 'axios';
import type { APIResponse } from '@/types/API';

/**
 * Pull a user-facing message out of a failed clear. On a 409 the backend
 * refuses the clear (an indexed original lives inside the cache) and its
 * message tells the user how to fix it, so surface that verbatim. Any other
 * failure gets the generic partial-purge message. Narrows the error type
 * instead of casting, per the coding guidelines.
 */
const clearErrorMessage = (err: unknown): string => {
  const generic =
    'Could not clear the cache. Some files may not have been removed.';
  if (axios.isAxiosError(err) && err.response?.status === 409) {
    const body = err.response.data as APIResponse | undefined;
    return body?.message ?? generic;
  }
  return generic;
};

/** Human-readable size, e.g. 24117248 -> "23.0 MB". */
export const formatBytes = (bytes: number): string => {
  if (!bytes || bytes < 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.min(
    Math.floor(Math.log(bytes) / Math.log(1024)),
    units.length - 1,
  );
  const value = bytes / Math.pow(1024, i);
  return `${value.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
};

const StatTile: React.FC<{
  label: string;
  size: number;
  count: number;
  dotClass: string;
}> = ({ label, size, count, dotClass }) => (
  <div className="border-border bg-muted/40 rounded-lg border p-4">
    <div className="text-muted-foreground flex items-center gap-2 text-sm font-medium">
      <span className={`h-2 w-2 rounded-full ${dotClass}`} />
      {label}
    </div>
    <div className="mt-2 text-xl font-bold tracking-tight">
      {formatBytes(size)}
    </div>
    <div className="text-muted-foreground mt-1 text-xs">
      {count.toLocaleString()} {count === 1 ? 'file' : 'files'}
    </div>
  </div>
);

/**
 * Storage overview: shows where disk space goes and lets the user clear the
 * regenerable app cache. The user's own photos/videos are shown read-only;
 * only PictoPy's thumbnail and video-frame caches can be cleared here.
 */
const StorageCard: React.FC = () => {
  const [clearing, setClearing] = useState(false);
  const [lastReclaimed, setLastReclaimed] = useState<number | null>(null);
  const [clearError, setClearError] = useState<string | null>(null);

  const statsQuery = usePictoQuery({
    queryKey: ['storage', 'stats'],
    queryFn: getStorageStats,
  });
  const stats: StorageStats | undefined = statsQuery.successData;

  const clearMutation = usePictoMutation({
    mutationFn: clearAppCache,
    mutationKey: ['storage', 'clear-cache'],
    // No auto-retry: a retry after a partial purge would re-report only the
    // remaining bytes and lose what the first attempt already reclaimed. Let
    // the user retry explicitly instead.
    retry: false,
  });

  const handleClear = useCallback(async () => {
    setClearing(true);
    setClearError(null);
    setLastReclaimed(null);
    try {
      const res = await clearMutation.mutateAsync(undefined);
      setLastReclaimed(res?.data?.reclaimed_bytes ?? 0);
    } catch (err) {
      console.error('Failed to clear app cache', err);
      setClearError(clearErrorMessage(err));
    }
    await statsQuery.refetch();
    setClearing(false);
  }, [clearMutation, statsQuery]);

  const photos = stats?.library.photos ?? { bytes: 0, count: 0 };
  const videos = stats?.library.videos ?? { bytes: 0, count: 0 };
  const libraryTotal = photos.bytes + videos.bytes;
  const photoPct = libraryTotal > 0 ? (photos.bytes / libraryTotal) * 100 : 0;
  const videoPct = libraryTotal > 0 ? (videos.bytes / libraryTotal) * 100 : 0;

  const thumbnails = stats?.cache.thumbnails ?? { bytes: 0, count: 0 };
  const frames = stats?.cache.video_frames ?? { bytes: 0, count: 0 };
  const cacheTotal = stats?.cache.total_bytes ?? 0;

  const loading = statsQuery.isLoading;
  const statsError = statsQuery.isError;

  if (statsError) {
    return (
      <SettingsCard
        icon={HardDrive}
        title="Storage"
        description="See where your disk space goes and clear PictoPy's cache"
      >
        <div className="flex flex-col items-start gap-3">
          <p className="text-destructive text-sm">
            Couldn't load storage stats
            {statsQuery.errorMessage ? `: ${statsQuery.errorMessage}` : '.'}
          </p>
          <Button
            variant="outline"
            className="cursor-pointer"
            onClick={() => statsQuery.refetch()}
          >
            Retry
          </Button>
        </div>
      </SettingsCard>
    );
  }

  return (
    <SettingsCard
      icon={HardDrive}
      title="Storage"
      description="See where your disk space goes and clear PictoPy's cache"
    >
      <div className="space-y-6">
        {/* Library Media Size -- read-only */}
        <section>
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-foreground text-sm font-semibold">
              Library Media Size
            </h3>
            <span className="border-border text-muted-foreground rounded-full border px-2.5 py-0.5 text-xs">
              Read-Only
            </span>
          </div>

          <div className="mb-2 flex items-baseline justify-between">
            <span className="text-2xl font-bold tracking-tight">
              {loading ? '—' : formatBytes(libraryTotal)}
            </span>
            <span className="text-muted-foreground text-xs">
              {(photos.count + videos.count).toLocaleString()} files
            </span>
          </div>

          <div className="bg-muted mb-4 flex h-2.5 overflow-hidden rounded-full">
            <div className="bg-primary" style={{ width: `${photoPct}%` }} />
            <div className="bg-purple-400" style={{ width: `${videoPct}%` }} />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <StatTile
              label="Photos"
              size={photos.bytes}
              count={photos.count}
              dotClass="bg-primary"
            />
            <StatTile
              label="Videos"
              size={videos.bytes}
              count={videos.count}
              dotClass="bg-purple-400"
            />
          </div>

          <div className="text-muted-foreground mt-4 flex items-start gap-2 text-xs">
            <ShieldCheck className="mt-0.5 h-4 w-4 flex-shrink-0 text-green-600 dark:text-green-500" />
            <span>
              PictoPy only reads these files from your indexed folders. Your
              original files are never altered or deleted.
            </span>
          </div>
        </section>

        <div className="border-border border-t" />

        {/* PictoPy App Cache -- clearable */}
        <section>
          <h3 className="text-foreground mb-3 text-sm font-semibold">
            PictoPy App Cache
          </h3>

          <div className="divide-border divide-y">
            <div className="flex items-center gap-3 py-3">
              <Image className="text-muted-foreground h-4 w-4 flex-shrink-0" />
              <div className="flex-1">
                <div className="flex items-center gap-2 text-sm font-medium">
                  Thumbnail Previews
                  <span className="rounded-full border border-green-600/30 px-2 py-0.5 text-[10px] font-semibold text-green-600 dark:text-green-500">
                    Rebuilt on next sync
                  </span>
                </div>
                <div className="text-muted-foreground text-xs">
                  {thumbnails.count.toLocaleString()} cached files
                </div>
              </div>
              <span className="text-sm font-bold">
                {formatBytes(thumbnails.bytes)}
              </span>
            </div>

            <div className="flex items-center gap-3 py-3">
              <Film className="text-muted-foreground h-4 w-4 flex-shrink-0" />
              <div className="flex-1">
                <div className="flex items-center gap-2 text-sm font-medium">
                  Saved Video Frames
                  <span className="rounded-full border border-green-600/30 px-2 py-0.5 text-[10px] font-semibold text-green-600 dark:text-green-500">
                    Rebuilt when reprocessed
                  </span>
                </div>
                <div className="text-muted-foreground text-xs">
                  Extracted frames used for video face tagging
                </div>
              </div>
              <span className="text-sm font-bold">
                {formatBytes(frames.bytes)}
              </span>
            </div>
          </div>

          <div className="border-border mt-3 flex items-center justify-between border-t pt-3">
            <span className="text-muted-foreground text-sm font-medium">
              Total Cache
            </span>
            <span className="text-lg font-bold">{formatBytes(cacheTotal)}</span>
          </div>

          <div className="mt-4 flex items-end justify-between gap-4">
            <p className="text-muted-foreground max-w-[60%] text-xs">
              Clearing the cache frees disk space safely. AI tags, face
              clusters, and database records remain untouched.
              {lastReclaimed !== null && (
                <span className="mt-1 block text-green-600 dark:text-green-500">
                  Freed {formatBytes(lastReclaimed)}.
                </span>
              )}
              {clearError && (
                <span className="text-destructive mt-1 block">
                  {clearError}
                </span>
              )}
            </p>

            <Dialog>
              <DialogTrigger asChild>
                <Button
                  variant="outline"
                  className="text-destructive border-destructive/40 hover:bg-destructive/10 hover:text-destructive cursor-pointer"
                  disabled={clearing || loading || cacheTotal === 0}
                >
                  <Trash2 className="mr-2 h-4 w-4" />
                  {clearing ? 'Clearing…' : 'Clear App Cache'}
                </Button>
              </DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Clear app cache?</DialogTitle>
                  <DialogDescription>
                    This removes {formatBytes(cacheTotal)} of regenerable
                    thumbnails and video frames. Thumbnails are rebuilt on the
                    next folder sync, and video frames when those videos are
                    next reprocessed; until then the gallery falls back to your
                    original files. Your AI tags, face clusters, albums, and
                    original files are not affected.
                  </DialogDescription>
                </DialogHeader>
                <DialogFooter>
                  <DialogClose asChild>
                    <Button variant="outline" className="cursor-pointer">
                      Cancel
                    </Button>
                  </DialogClose>
                  <DialogClose asChild>
                    <Button
                      className="bg-destructive hover:bg-destructive/90 cursor-pointer text-white"
                      onClick={handleClear}
                    >
                      Clear cache
                    </Button>
                  </DialogClose>
                </DialogFooter>
              </DialogContent>
            </Dialog>
          </div>

          <div className="text-muted-foreground mt-4 flex items-start gap-2 text-xs">
            <Info className="text-primary mt-0.5 h-4 w-4 flex-shrink-0" />
            <span>
              Database {formatBytes(stats?.database_bytes ?? 0)} · AI models{' '}
              {formatBytes(stats?.models_bytes ?? 0)}. Both are managed
              separately and not cleared here.
            </span>
          </div>
        </section>
      </div>
    </SettingsCard>
  );
};

export default StorageCard;
