import React, { useEffect, useCallback, useState } from 'react';
import {
  Cpu,
  ChevronDown,
  Zap,
  Trash2,
  FolderTree,
  Video,
  HardDrive,
  Sparkles,
  ClockFading,
  Bell,
  ScanFace,
  Users,
} from 'lucide-react';

import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Button } from '@/components/ui/button';

import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { getCurrentWindow } from '@tauri-apps/api/window';
import {
  isPermissionGranted,
  requestPermission,
} from '@tauri-apps/plugin-notification';

import { useUserPreferences } from '@/hooks/useUserPreferences';
import { usePictoQuery } from '@/hooks/useQueryExtension';
import { useDeleteFromComputerPreference } from '@/hooks/useDeleteUserPreference';
import { useDeleteSubfoldersPreference } from '@/hooks/useDeleteSubfoldersPreference';
import { useAITagSubfoldersPreference } from '@/hooks/useAITagSubfoldersPreference';
import type { UpdateUserPreferencesRequest } from '@/api/api-functions/user_preferences';

import {
  getVideoFaceScanStatus,
  purgeVideoFrameCache,
  startVideoFaceScan,
} from '@/api/api-functions';
import SettingsCard from './SettingsCard';
import { cn, formatTierLabel } from '@/lib/utils';
import { BACKEND_URL } from '@/config/Backend';
import {
  getInstalledModelTiers,
  MODEL_TIERS,
  type ModelStatusResponse,
  type ModelTier,
} from '@/types/models';

/**
 * Component for managing user preferences in settings
 */
// Coarse enough to be a meaningful cost tradeoff, fine enough to matter.
const FRAME_INTERVAL_OPTIONS = [2, 5, 10, 30];
// Story pacing: below 3s a photo barely registers, above 10s it drags.
const SLIDE_DURATION_OPTIONS = [3, 5, 7, 10];
const MIN_IMAGE_OPTIONS = [3, 5, 8, 10];
const MAX_IMAGE_OPTIONS = [20, 30, 50, 100];

const UserPreferencesCard: React.FC = () => {
  const {
    preferences,
    memoriesPreferences,
    updateYoloModelSize,
    toggleGpuAcceleration,
    updateVideoFrameInterval,
    toggleVideoFaceDetection,
    updateMemoriesPreferences,
    isUpdating,
    refetch,
  } = useUserPreferences();
  const { deleteFromComputer, setDeleteFromComputer } =
    useDeleteFromComputerPreference();
  const { deleteSubfolders, setDeleteSubfolders } =
    useDeleteSubfoldersPreference();
  const { aiTagSubfolders, setAITagSubfolders } =
    useAITagSubfoldersPreference();
  const [installedTiers, setInstalledTiers] = useState<ModelTier[]>([]);
  const [loadingTiers, setLoadingTiers] = useState(true);
  const [tierFetchError, setTierFetchError] = useState<string | null>(null);
  const [purgeState, setPurgeState] = useState<'idle' | 'purging' | 'done'>(
    'idle',
  );
  const [startingScan, setStartingScan] = useState(false);
  // Collapsed by default: video tagging is a niche setting, so it stays out
  // of the way until a user with videos goes looking for it.
  const [videoSettingsOpen, setVideoSettingsOpen] = useState(false);
  const [memorySettingsOpen, setMemorySettingsOpen] = useState(false);

  const patchMemories = useCallback(
    (update: UpdateUserPreferencesRequest['memories']) => {
      void updateMemoriesPreferences(update).catch(console.warn);
    },
    [updateMemoriesPreferences],
  );

  // macOS and Linux gate notifications behind an OS prompt, and switching this
  // on is the only moment a user expects one. The OS stays the final say: the
  // desktop task re-checks the permission before every notification.
  const toggleMemoryNotifications = useCallback(
    async (checked: boolean) => {
      patchMemories({ notifications_enabled: checked });
      if (!checked) return;
      try {
        if (!(await isPermissionGranted())) {
          await requestPermission();
        }
      } catch (err) {
        console.warn('Could not request notification permission', err);
      }
    },
    [patchMemories],
  );

  const handlePurgeFrameCache = useCallback(async () => {
    setPurgeState('purging');
    try {
      await purgeVideoFrameCache();
      setPurgeState('done');
    } catch (err) {
      console.error('Failed to purge video frame cache', err);
      setPurgeState('idle');
    }
  }, []);

  // Counted in the database rather than reported by the pass itself, so the
  // numbers are still right for a scan a folder sync started.
  const faceScanQuery = usePictoQuery({
    queryKey: ['videos', 'face-scan-status'],
    queryFn: getVideoFaceScanStatus,
    enabled: preferences.Video_Face_Detection,
    refetchInterval: (query) =>
      query.state.data?.data?.running ? 2000 : false,
    refetchIntervalInBackground: true,
  });
  const faceScan = faceScanQuery.successData;
  const pendingScans = faceScan?.pending ?? 0;
  // The backend reports whether its scan is running or died, so a crashed
  // worker ends the polling and re-enables the button instead of hanging.
  const scanning = faceScan?.running ?? false;
  const scanFailed = (faceScan?.failed ?? false) && pendingScans > 0;
  const everythingScanned = pendingScans === 0 && (faceScan?.total ?? 0) > 0;

  const handleScanVideoFaces = useCallback(async () => {
    setStartingScan(true);
    try {
      await startVideoFaceScan();
    } catch (err) {
      console.error('Failed to start the video face scan', err);
    }
    await faceScanQuery.refetch();
    setStartingScan(false);
  }, [faceScanQuery]);

  useEffect(() => {
    const controller = new AbortController();

    const fetchModelStatus = async () => {
      try {
        const res = await fetch(`${BACKEND_URL}/models/status`, {
          signal: controller.signal,
        });

        if (!res.ok) {
          throw new Error(`Failed to load models (${res.status})`);
        }

        const data: ModelStatusResponse = await res.json();

        if (controller.signal.aborted) {
          return;
        }

        if (data.success && data.data) {
          setInstalledTiers(getInstalledModelTiers(data.data));
          setTierFetchError(null);
        } else {
          setTierFetchError('Failed to load models');
        }
      } catch (err) {
        if (controller.signal.aborted) {
          return;
        }

        console.error('Failed to fetch model status', err);
        setTierFetchError(
          err instanceof Error ? err.message : 'Failed to load models',
        );
      } finally {
        if (!controller.signal.aborted) {
          setLoadingTiers(false);
        }
      }
    };

    fetchModelStatus();

    return () => {
      controller.abort();
    };
  }, []);

  // Model Manager emits 'models-updated' on close to refresh installed-tiers and active preference.
  const refreshAfterModelManager = useCallback(async () => {
    try {
      const res = await fetch(`${BACKEND_URL}/models/status`);
      if (res.ok) {
        const data: ModelStatusResponse = await res.json();
        if (data.success && data.data) {
          setInstalledTiers(getInstalledModelTiers(data.data));
        }
      }
    } catch (err) {
      console.error('Failed to refresh model status', err);
    }
    refetch().catch(console.error);
  }, [refetch]);

  useEffect(() => {
    const unlistenModelsPromise = listen(
      'models-updated',
      refreshAfterModelManager,
    );
    const unlistenFocusPromise = getCurrentWindow().onFocusChanged(
      ({ payload: focused }) => {
        if (focused) {
          refreshAfterModelManager();
        }
      },
    );

    return () => {
      unlistenModelsPromise.then((unlisten) => unlisten());
      unlistenFocusPromise.then((unlisten) => unlisten());
    };
  }, [refreshAfterModelManager]);

  return (
    <SettingsCard
      icon={Cpu}
      title="User Preferences"
      description="Configure AI model settings and performance options"
    >
      <div className="space-y-6">
        {/* YOLO Model Size Setting */}
        <div className="flex items-center justify-between">
          <div className="space-y-1">
            <Label
              htmlFor="yolo-model"
              className="text-foreground text-sm font-medium"
            >
              YOLO Model Size
            </Label>
            <p className="text-muted-foreground text-xs">
              Choose the AI model size for object detection (larger models are
              more accurate but slower)
            </p>
          </div>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="outline"
                className="w-32 cursor-pointer justify-between"
              >
                {formatTierLabel(preferences.YOLO_model_size)}
                <ChevronDown className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-32">
              {MODEL_TIERS.map((tier) =>
                installedTiers.includes(tier) ? (
                  <DropdownMenuItem
                    key={tier}
                    className="cursor-pointer"
                    onClick={() =>
                      updateYoloModelSize(tier).catch(console.warn)
                    }
                  >
                    {formatTierLabel(tier)}
                  </DropdownMenuItem>
                ) : null,
              )}
              {loadingTiers && (
                <DropdownMenuItem disabled>Loading models...</DropdownMenuItem>
              )}
              {!loadingTiers && tierFetchError && (
                <DropdownMenuItem disabled>
                  Failed to load models
                </DropdownMenuItem>
              )}
              {!loadingTiers &&
                !tierFetchError &&
                installedTiers.length === 0 && (
                  <DropdownMenuItem disabled>
                    No models installed
                  </DropdownMenuItem>
                )}
              <DropdownMenuSeparator />
              <DropdownMenuItem
                className="hover:text-secondary cursor-pointer font-medium"
                onSelect={() => {
                  invoke('open_model_manager').catch(console.error);
                }}
              >
                Configure...
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>

        {/* GPU Acceleration Setting */}
        <div className="flex items-center justify-between">
          <div className="space-y-1">
            <Label
              htmlFor="gpu-acceleration"
              className="text-foreground text-sm font-medium"
            >
              GPU Acceleration
            </Label>
            <p className="text-muted-foreground text-xs">
              Enable GPU acceleration for faster AI processing (requires
              compatible hardware)
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Zap className="h-4 w-4 text-gray-500" />
            <Switch
              className="cursor-pointer"
              id="gpu-acceleration"
              checked={preferences.GPU_Acceleration}
              onCheckedChange={() =>
                toggleGpuAcceleration().catch(console.warn)
              }
            />
          </div>
        </div>

        {/* Delete From Computer Setting */}
        <div className="flex items-center justify-between">
          <div className="space-y-1">
            <Label
              htmlFor="delete-from-computer"
              className="text-foreground text-sm font-medium"
            >
              Delete From Computer
            </Label>
            <p className="text-muted-foreground text-xs">
              When on, deleting a photo also removes the original file from this
              device by default. You can still override this per photo when
              deleting.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Trash2 className="h-4 w-4 text-gray-500" />
            <Switch
              className="cursor-pointer"
              id="delete-from-computer"
              checked={deleteFromComputer}
              onCheckedChange={setDeleteFromComputer}
            />
          </div>
        </div>

        {/* Delete Subfolders Setting */}
        <div className="flex items-center justify-between">
          <div className="space-y-1">
            <Label
              htmlFor="delete-subfolders"
              className="text-foreground text-sm font-medium"
            >
              Delete Subfolders
            </Label>
            <p className="text-muted-foreground text-xs">
              When on, deleting a folder also removes its subfolders from
              PictoPy by default. When off, subfolders are kept. You can still
              choose each time when deleting.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <FolderTree className="h-4 w-4 text-gray-500" />
            <Switch
              className="cursor-pointer"
              id="delete-subfolders"
              checked={deleteSubfolders}
              onCheckedChange={setDeleteSubfolders}
            />
          </div>
        </div>

        {/* AI Tag Subfolders Setting */}
        <div className="flex items-center justify-between">
          <div className="space-y-1">
            <Label
              htmlFor="ai-tag-subfolders"
              className="text-foreground text-sm font-medium"
            >
              AI Tag Subfolders
            </Label>
            <p className="text-muted-foreground text-xs">
              When on, changing AI tagging for a folder also changes its
              subfolders by default. When off, only the selected folder changes.
              You can still choose each time.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <FolderTree className="h-4 w-4 text-gray-500" />
            <Switch
              className="cursor-pointer"
              id="ai-tag-subfolders"
              checked={aiTagSubfolders}
              onCheckedChange={setAITagSubfolders}
            />
          </div>
        </div>

        {/* Video Tagging: a collapsible group so these niche controls don't
            clutter the panel for users who only have photos. */}
        <div className="border-border rounded-lg border">
          <button
            type="button"
            aria-expanded={videoSettingsOpen}
            aria-controls="video-tagging-settings"
            onClick={() => setVideoSettingsOpen((open) => !open)}
            className="flex w-full cursor-pointer items-center justify-between gap-3 rounded-lg p-4 text-left transition-colors"
          >
            <div className="flex items-start gap-3">
              <Video className="text-muted-foreground mt-0.5 h-5 w-5 shrink-0" />
              <div className="space-y-1">
                <span className="text-foreground text-sm font-medium">
                  Video Tagging
                </span>
                <p className="text-muted-foreground text-xs">
                  Control how videos are sampled for AI tags and manage the
                  frames cached on disk.
                </p>
              </div>
            </div>
            <ChevronDown
              className={cn(
                'text-muted-foreground h-4 w-4 shrink-0 transition-transform',
                videoSettingsOpen && 'rotate-180',
              )}
            />
          </button>

          {videoSettingsOpen && (
            <div
              id="video-tagging-settings"
              className="border-border space-y-6 border-t p-4"
            >
              {/* Video Keyframe Interval Setting */}
              <div className="flex items-center justify-between">
                <div className="space-y-1">
                  <Label
                    htmlFor="video-frame-interval"
                    className="text-foreground text-sm font-medium"
                  >
                    Keyframe Interval
                  </Label>
                  <p className="text-muted-foreground text-xs">
                    How often a frame is sampled from a video for tagging.
                    Shorter intervals catch more detail but take longer to
                    process. Applies to videos tagged from now on.
                  </p>
                </div>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      variant="outline"
                      className="w-32 cursor-pointer justify-between"
                    >
                      {preferences.Video_Frame_Interval}s
                      <ChevronDown className="h-4 w-4" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-32">
                    {FRAME_INTERVAL_OPTIONS.map((seconds) => (
                      <DropdownMenuItem
                        key={seconds}
                        className="cursor-pointer"
                        onClick={() =>
                          updateVideoFrameInterval(seconds).catch(console.warn)
                        }
                      >
                        {seconds} seconds
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>

              {/* Finding people in videos */}
              <div className="flex items-center justify-between">
                <div className="space-y-1">
                  <Label
                    htmlFor="video-face-detection"
                    className="text-foreground text-sm font-medium"
                  >
                    Find People in Videos
                  </Label>
                  <p className="text-muted-foreground text-xs">
                    Look for faces in video keyframes so videos show up under
                    the people in them. Slower to tag.
                  </p>
                </div>
                <Switch
                  className="cursor-pointer"
                  id="video-face-detection"
                  checked={preferences.Video_Face_Detection}
                  onCheckedChange={() =>
                    toggleVideoFaceDetection().catch(console.warn)
                  }
                />
              </div>

              {/* Catching up videos tagged before the setting was turned on.
                  Hidden while it is off, when there is nothing to scan for. */}
              {preferences.Video_Face_Detection && (
                <div className="flex items-center justify-between">
                  <div className="space-y-1">
                    <Label className="text-foreground text-sm font-medium">
                      Existing Videos
                    </Label>
                    <p className="text-muted-foreground text-xs">
                      {scanning
                        ? `Looking for people — ${faceScan?.scanned ?? 0} of ${faceScan?.total ?? 0} done. This takes a while and keeps going in the background.`
                        : everythingScanned
                          ? `All ${faceScan?.total} videos have been searched for people.`
                          : scanFailed
                            ? `The last scan stopped with an error. ${pendingScans} video(s) still to search.`
                            : `${pendingScans} video(s) tagged before this was turned on have not been searched for people yet.`}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Users className="h-4 w-4 text-gray-500" />
                    <Button
                      variant="outline"
                      className="cursor-pointer"
                      disabled={startingScan || scanning || everythingScanned}
                      onClick={handleScanVideoFaces}
                    >
                      <ScanFace className="mr-2 h-4 w-4" />
                      {scanning
                        ? 'Scanning...'
                        : everythingScanned
                          ? 'All scanned'
                          : scanFailed
                            ? 'Retry scan'
                            : 'Scan videos'}
                    </Button>
                  </div>
                </div>
              )}

              {/* Video Frame Cache */}
              <div className="flex items-center justify-between">
                <div className="space-y-1">
                  <Label className="text-foreground text-sm font-medium">
                    Frame Cache
                  </Label>
                  <p className="text-muted-foreground text-xs">
                    Reclaim the disk space used by sampled video frames.
                    Existing tags and video search keep working.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <HardDrive className="h-4 w-4 text-gray-500" />
                  <Button
                    variant="outline"
                    className="cursor-pointer"
                    disabled={purgeState === 'purging'}
                    onClick={handlePurgeFrameCache}
                  >
                    <Trash2 className="mr-2 h-4 w-4" />
                    {purgeState === 'purging'
                      ? 'Clearing...'
                      : purgeState === 'done'
                        ? 'Cleared'
                        : 'Clear cache'}
                  </Button>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Memories: same collapsible treatment as video tagging, so the
            two niche groups read as siblings. */}
        <div className="border-border rounded-lg border">
          <button
            type="button"
            aria-expanded={memorySettingsOpen}
            aria-controls="memories-settings"
            onClick={() => setMemorySettingsOpen((open) => !open)}
            className="flex w-full cursor-pointer items-center justify-between gap-3 rounded-lg p-4 text-left transition-colors"
          >
            <div className="flex items-start gap-3">
              <ClockFading className="text-muted-foreground mt-0.5 h-5 w-5 shrink-0" />
              <div className="space-y-1">
                <span className="text-foreground text-sm font-medium">
                  Memories
                </span>
                <p className="text-muted-foreground text-xs">
                  Control how memories are generated, delivered and paced.
                </p>
              </div>
            </div>
            <ChevronDown
              className={cn(
                'text-muted-foreground h-4 w-4 shrink-0 transition-transform',
                memorySettingsOpen && 'rotate-180',
              )}
            />
          </button>

          {memorySettingsOpen && (
            <div
              id="memories-settings"
              className="border-border space-y-6 border-t p-4"
            >
              {/* Generate Memories Setting */}
              <div className="flex items-center justify-between">
                <div className="space-y-1">
                  <Label
                    htmlFor="memories-enabled"
                    className="text-foreground text-sm font-medium"
                  >
                    Generate Memories
                  </Label>
                  <p className="text-muted-foreground text-xs">
                    Curate highlights from your library automatically.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-gray-500" />
                  <Switch
                    className="cursor-pointer"
                    id="memories-enabled"
                    checked={memoriesPreferences.enabled}
                    disabled={isUpdating}
                    onCheckedChange={(checked) =>
                      patchMemories({ enabled: checked })
                    }
                  />
                </div>
              </div>

              {/* Desktop Notifications Setting */}
              <div className="flex items-center justify-between">
                <div className="space-y-1">
                  <Label
                    htmlFor="memories-notifications"
                    className="text-foreground text-sm font-medium"
                  >
                    Desktop Notifications
                  </Label>
                  <p className="text-muted-foreground text-xs">
                    Get an alert when a new memory is ready.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Bell className="h-4 w-4 text-gray-500" />
                  <Switch
                    className="cursor-pointer"
                    id="memories-notifications"
                    checked={memoriesPreferences.notifications_enabled}
                    disabled={isUpdating || !memoriesPreferences.enabled}
                    onCheckedChange={toggleMemoryNotifications}
                  />
                </div>
              </div>

              {/* Seconds Per Photo Setting */}
              <div className="flex items-center justify-between">
                <div className="space-y-1">
                  <Label
                    htmlFor="memories-duration"
                    className="text-foreground text-sm font-medium"
                  >
                    Seconds Per Photo
                  </Label>
                  <p className="text-muted-foreground text-xs">
                    How long each photo is held before the story advances. A
                    video clip runs for its own length instead.
                  </p>
                </div>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      id="memories-duration"
                      variant="outline"
                      className="w-32 cursor-pointer justify-between"
                      disabled={isUpdating}
                    >
                      {memoriesPreferences.slide_duration_seconds}s
                      <ChevronDown className="h-4 w-4" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-32">
                    {SLIDE_DURATION_OPTIONS.map((seconds) => (
                      <DropdownMenuItem
                        key={seconds}
                        className="cursor-pointer"
                        onClick={() =>
                          patchMemories({ slide_duration_seconds: seconds })
                        }
                      >
                        {seconds} seconds
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>

              {/* Minimum Photos Setting */}
              <div className="flex items-center justify-between">
                <div className="space-y-1">
                  <Label
                    htmlFor="memories-min"
                    className="text-foreground text-sm font-medium"
                  >
                    Minimum Photos
                  </Label>
                  <p className="text-muted-foreground text-xs">
                    Groups with fewer photos than this are skipped rather than
                    turned into a memory.
                  </p>
                </div>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      id="memories-min"
                      variant="outline"
                      className="w-32 cursor-pointer justify-between"
                      disabled={isUpdating}
                    >
                      {memoriesPreferences.min_images} photos
                      <ChevronDown className="h-4 w-4" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-32">
                    {MIN_IMAGE_OPTIONS.map((count) => (
                      <DropdownMenuItem
                        key={count}
                        className="cursor-pointer"
                        onClick={() =>
                          patchMemories({
                            min_images: count,
                            // Keep the pair valid: the backend rejects a
                            // minimum above the maximum, failing the save.
                            max_images: Math.max(
                              count,
                              memoriesPreferences.max_images,
                            ),
                          })
                        }
                      >
                        {count} photos
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>

              {/* Maximum Photos Setting */}
              <div className="flex items-center justify-between">
                <div className="space-y-1">
                  <Label
                    htmlFor="memories-max"
                    className="text-foreground text-sm font-medium"
                  >
                    Maximum Photos
                  </Label>
                  <p className="text-muted-foreground text-xs">
                    No memory shows more photos than this, however many the
                    occasion produced.
                  </p>
                </div>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      id="memories-max"
                      variant="outline"
                      className="w-32 cursor-pointer justify-between"
                      disabled={isUpdating}
                    >
                      {memoriesPreferences.max_images} photos
                      <ChevronDown className="h-4 w-4" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-32">
                    {MAX_IMAGE_OPTIONS.map((count) => (
                      <DropdownMenuItem
                        key={count}
                        className="cursor-pointer"
                        onClick={() =>
                          patchMemories({
                            max_images: count,
                            min_images: Math.min(
                              count,
                              memoriesPreferences.min_images,
                            ),
                          })
                        }
                      >
                        {count} photos
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>
          )}
        </div>
      </div>
    </SettingsCard>
  );
};

export default UserPreferencesCard;
