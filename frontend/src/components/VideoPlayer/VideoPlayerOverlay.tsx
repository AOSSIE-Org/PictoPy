import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { flushSync } from 'react-dom';
import { useDispatch, useSelector } from 'react-redux';
import { revealItemInDir } from '@tauri-apps/plugin-opener';
import { invoke } from '@tauri-apps/api/core';
import { Video } from '@/types/Media';
import NetflixStylePlayer from './NetflixStylePlayer';
import { VideoViewerControls } from './VideoViewerControls';
import { VideoInfoPanel } from './VideoInfoPanel';
import { NavigationButtons } from '@/components/Media/NavigationButtons';
import { ConfirmDialog } from '@/components/Dialog/ConfirmDialog';
import {
  selectCurrentVideoIndex,
  selectVideoViewRevision,
} from '@/features/videoSelectors';
import { setCurrentViewIndex, closeVideoView } from '@/features/videoSlice';
import { useToggleVideoFav } from '@/hooks/useToggleVideoFav';
import { useDeleteVideos } from '@/hooks/useDeleteVideos';
import {
  getDeleteFromComputerPreference,
  getSkipDeleteConfirmationPreference,
  setDeleteFromComputerPreference,
  setSkipDeleteConfirmationPreference,
} from '@/hooks/useDeleteUserPreference';

interface VideoPlayerOverlayProps {
  videos: Video[];
}

export function VideoPlayerOverlay({ videos }: VideoPlayerOverlayProps) {
  const dispatch = useDispatch();
  const requestedIndex = useSelector(selectCurrentVideoIndex);
  const viewRevision = useSelector(selectVideoViewRevision);
  const { toggleFavourite } = useToggleVideoFav();
  const latestVideos = useRef(videos);
  const { deleteVideos, deleteVideosPending } = useDeleteVideos(
    () => latestVideos.current,
  );
  const [selection, setSelection] = useState(() => ({
    videos,
    requestedIndex,
    viewRevision,
    index: requestedIndex,
  }));
  const playerRef = useRef<HTMLDivElement>(null);
  const [showInfo, setShowInfo] = useState(false);
  // Off by default every time the viewer opens — never auto-advance unasked.
  const [autoPlayNext, setAutoPlayNext] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const [deleteFromDevice, setDeleteFromDevice] = useState(false);
  const [dontShowAgain, setDontShowAgain] = useState(false);
  const [playbackSuspended, setPlaybackSuspended] = useState(false);
  const deleteInProgress = deleteVideosPending || playbackSuspended;

  if (
    selection.videos !== videos ||
    selection.requestedIndex !== requestedIndex ||
    selection.viewRevision !== viewRevision
  ) {
    let index = requestedIndex;
    // Resolve list changes before committing so a retained video keeps its player.
    if (
      requestedIndex >= 0 &&
      selection.requestedIndex === requestedIndex &&
      selection.viewRevision === viewRevision
    ) {
      const previousId = selection.videos[selection.index]?.id;
      const retainedIndex = videos.findIndex(
        (video) => video.id === previousId,
      );
      index =
        retainedIndex >= 0
          ? retainedIndex
          : Math.min(requestedIndex, videos.length - 1);
    }
    setSelection({ videos, requestedIndex, viewRevision, index });
  }

  const currentIndex = selection.index;
  const currentVideo = videos[currentIndex];

  useLayoutEffect(() => {
    latestVideos.current = videos;
    if (currentIndex !== requestedIndex) {
      dispatch(setCurrentViewIndex(currentIndex));
    }
  }, [currentIndex, dispatch, requestedIndex, videos]);

  const handleClose = useCallback(() => {
    dispatch(closeVideoView());
  }, [dispatch]);

  const handleNext = useCallback(() => {
    if (currentIndex < videos.length - 1) {
      dispatch(setCurrentViewIndex(currentIndex + 1));
    }
  }, [dispatch, currentIndex, videos.length]);

  const handlePrevious = useCallback(() => {
    if (currentIndex > 0) {
      dispatch(setCurrentViewIndex(currentIndex - 1));
    }
  }, [dispatch, currentIndex]);

  const handleEnded = useCallback(() => {
    if (
      autoPlayNext &&
      !deleteTarget &&
      !deleteInProgress &&
      currentIndex < videos.length - 1
    ) {
      dispatch(setCurrentViewIndex(currentIndex + 1));
    }
  }, [
    autoPlayNext,
    currentIndex,
    deleteInProgress,
    deleteTarget,
    videos.length,
    dispatch,
  ]);

  const handleOpenFolder = useCallback(async () => {
    if (!currentVideo?.path) return;
    try {
      await revealItemInDir(currentVideo.path);
    } catch (err) {
      console.error('Failed to open folder:', err);
    }
  }, [currentVideo]);

  const handleOpenOriginal = useCallback(async () => {
    if (!currentVideo?.path) return;
    try {
      await invoke<void>('open_image_file', { path: currentVideo.path });
    } catch (err) {
      console.error('Failed to open file:', err);
    }
  }, [currentVideo]);

  const handleToggleFavourite = useCallback(() => {
    if (currentVideo?.id) {
      toggleFavourite(currentVideo.id);
    }
  }, [currentVideo, toggleFavourite]);

  const executeDelete = async (videoId: string, fromDevice: boolean) => {
    const releasePlayer = fromDevice && currentVideo?.id === videoId;
    if (releasePlayer) {
      // Release playback and the seek preview before attempting to unlink.
      playerRef.current?.querySelectorAll('video').forEach((element) => {
        element.pause();
        element.removeAttribute('src');
        element.load();
      });
      flushSync(() => setPlaybackSuspended(true));
    }

    try {
      await deleteVideos({
        videoId,
        deleteFromDevice: fromDevice,
        viewRevision,
      });
    } catch {
      // The mutation hook displays the request error.
    } finally {
      if (releasePlayer) setPlaybackSuspended(false);
    }
  };

  const handleOpenDeleteDialog = () => {
    if (!currentVideo?.id || deleteInProgress) return;
    const fromDevice = getDeleteFromComputerPreference();
    if (getSkipDeleteConfirmationPreference('video')) {
      void executeDelete(currentVideo.id, fromDevice);
      return;
    }
    setDeleteFromDevice(fromDevice);
    setDontShowAgain(false);
    setDeleteTarget(currentVideo.id);
  };

  const handleConfirmDelete = () => {
    if (!deleteTarget || deleteInProgress) return;
    if (setDeleteFromComputerPreference(deleteFromDevice) && dontShowAgain) {
      setSkipDeleteConfirmationPreference(true, 'video');
    }
    void executeDelete(deleteTarget, deleteFromDevice);
  };

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !deleteTarget) {
        handleClose();
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [deleteTarget, handleClose]);

  if (!currentVideo) return null;

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-white/95 backdrop-blur-lg dark:bg-black/95">
      <VideoViewerControls
        showInfo={showInfo}
        onToggleInfo={() => setShowInfo((prev) => !prev)}
        onOpenFolder={handleOpenFolder}
        onToggleFavourite={handleToggleFavourite}
        onDelete={handleOpenDeleteDialog}
        deleteDisabled={deleteInProgress}
        isFavourite={currentVideo.isFavourite || false}
        autoPlayNext={autoPlayNext}
        onToggleAutoPlayNext={() => setAutoPlayNext((prev) => !prev)}
        onClose={handleClose}
      />

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title="Delete video"
        description="Remove this video from PictoPy"
        confirmLabel="Delete"
        onConfirm={handleConfirmDelete}
        checkboxLabel="Delete from Computer"
        checkboxChecked={deleteFromDevice}
        onCheckboxChange={setDeleteFromDevice}
        checkboxHint={
          deleteFromDevice
            ? 'The file will be permanently deleted from its folder. This cannot be undone.'
            : 'Removed from your PictoPy gallery. The file stays in its folder.'
        }
        checkboxHintDestructive={deleteFromDevice}
        dontShowAgainChecked={dontShowAgain}
        onDontShowAgainChange={setDontShowAgain}
      />

      <VideoInfoPanel
        show={showInfo}
        onClose={() => setShowInfo(false)}
        video={currentVideo}
        currentIndex={currentIndex}
        totalVideos={videos.length}
        onOpenOriginal={handleOpenOriginal}
      />

      <div className="relative flex flex-1 items-center justify-center overflow-hidden px-6 pt-20 pb-6">
        <div ref={playerRef} className="w-full max-w-6xl">
          {/* key forces a clean remount so player state resets per video */}
          {!playbackSuspended && (
            <NetflixStylePlayer
              key={currentVideo.id}
              videoSrc={currentVideo.path}
              title={currentVideo.metadata?.name ?? ''}
              description=""
              autoPlay
              onEnded={handleEnded}
            />
          )}
        </div>
        {videos.length > 1 && (
          <NavigationButtons
            onPrevious={handlePrevious}
            onNext={handleNext}
            previousLabel="Previous video"
            nextLabel="Next video"
            disablePrevious={deleteInProgress || currentIndex <= 0}
            disableNext={deleteInProgress || currentIndex >= videos.length - 1}
          />
        )}
      </div>
    </div>
  );
}
