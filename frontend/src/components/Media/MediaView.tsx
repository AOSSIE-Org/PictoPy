import { useState, useCallback, useMemo, useRef, useEffect } from 'react';
import axios from 'axios';
import { useSelector, useDispatch } from 'react-redux';
import { revealItemInDir } from '@tauri-apps/plugin-opener';
import { MediaViewProps } from '@/types/Media';
import { selectCurrentViewIndex } from '@/features/imageSelectors';
import { setCurrentViewIndex, closeImageView } from '@/features/imageSlice';

// Modular components
import { MediaViewControls } from './MediaViewControls';
import { ZoomControls } from './ZoomControls';
import { MediaThumbnails } from './MediaThumbnails';
import { MediaInfoPanel } from './MediaInfoPanel';
import { ImageViewer } from './ImageViewer';
import { NavigationButtons } from './NavigationButtons';
import { ConfirmDialog } from '@/components/Dialog/ConfirmDialog';
import { OCRLensOverlay } from './OCRLensOverlay';
import { OCRLensToolbar } from './OCRLensToolbar';
import type { ImageViewerRef } from './ImageViewer';
import type { OverlayRenderProps } from './ZoomableImage';
import { extractImageOCR, fetchOCRStatus } from '@/api/api-functions/ocr';
import { OCRExtractData } from '@/types/ocr';

// Custom hooks
import { useImageViewControls } from '@/hooks/useImageViewControls';
import { useSlideshow } from '@/hooks/useSlideshow';
import { useKeyboardNavigation } from '@/hooks/useKeyboardNavigation';
import { useToggleFav } from '../../hooks/useToggleFav';
import { useDeleteImages } from '@/hooks/useDeleteImagesAndVideos';
import {
  getDeleteFromComputerPreference,
  setDeleteFromComputerPreference,
  getSkipDeleteConfirmationPreference,
  setSkipDeleteConfirmationPreference,
} from '@/hooks/useDeleteUserPreference';
import { useLocation } from 'react-router';
import { ROUTES } from '@/constants/routes';

function isAbortError(err: unknown): boolean {
  if (typeof axios.isCancel === 'function' && axios.isCancel(err)) return true;
  if (err && typeof err === 'object') {
    const obj = err as { name?: unknown; code?: unknown; __CANCEL__?: unknown };
    if (obj.__CANCEL__ === true || obj.code === 'ERR_CANCELED') return true;
    return obj.name === 'AbortError' || obj.name === 'CanceledError';
  }
  return false;
}

function getOCRErrorMessage(err: unknown): string {
  const isAxios =
    (typeof axios.isAxiosError === 'function' && axios.isAxiosError(err)) ||
    Boolean(
      err &&
        typeof err === 'object' &&
        (err as { isAxiosError?: unknown }).isAxiosError,
    );
  if (isAxios && err && typeof err === 'object') {
    const response = (err as { response?: { data?: unknown } }).response;
    const data = response?.data as
      | { detail?: { message?: string }; message?: string }
      | undefined;
    const msg = data?.detail?.message || data?.message;
    if (typeof msg === 'string' && msg.trim()) {
      return msg;
    }
  }
  return 'Failed to extract text';
}

export function MediaView({
  onClose,
  type = 'image',
  images = [],
  onToggleFavorite,
}: MediaViewProps) {
  const dispatch = useDispatch();

  // Redux selectors
  const currentViewIndex = useSelector(selectCurrentViewIndex);
  const totalImages = images.length;
  // guard: images default to empty array in the signature so `images.length` is safe

  const currentImage = useMemo(() => {
    if (currentViewIndex >= 0 && currentViewIndex < images.length) {
      return images[currentViewIndex];
    }
    return null;
  }, [images, currentViewIndex]);

  const imageViewerRef = useRef<ImageViewerRef>(null);

  // Local UI state
  const [showInfo, setShowInfo] = useState(false);
  const [showThumbnails, setShowThumbnails] = useState(false);
  const [resetSignal, setResetSignal] = useState(0);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const isDeleteDialogOpen = pendingDeleteId !== null;
  const [deleteFromDevice, setDeleteFromDevice] = useState(false);
  const [dontShowAgain, setDontShowAgain] = useState(false);
  const [isLensActive, setIsLensActive] = useState(false);
  const [isLensLoading, setIsLensLoading] = useState(false);
  const [lensData, setLensData] = useState<OCRExtractData | null>(null);
  const [lensError, setLensError] = useState<string | null>(null);
  const [isOCRAvailable, setIsOCRAvailable] = useState(true);
  const activeImageIdRef = useRef<string | null>(null);
  const requestIdRef = useRef(0);
  const ocrAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (type !== 'image') return;
    let cancelled = false;
    Promise.resolve(fetchOCRStatus())
      .then((resp) => {
        if (!cancelled && resp?.data && resp.data.available === false) {
          setIsOCRAvailable(false);
        }
      })
      .catch(() => {
        // Keep Lens enabled if status check fails transiently
      });
    return () => {
      cancelled = true;
    };
  }, [type]);

  useEffect(() => {
    return () => {
      ocrAbortRef.current?.abort();
      ocrAbortRef.current = null;
    };
  }, []);

  // Turn off lens and clear OCR state
  const turnOffLens = useCallback(() => {
    ocrAbortRef.current?.abort();
    ocrAbortRef.current = null;
    setIsLensActive(false);
    setLensData(null);
    setLensError(null);
    setIsLensLoading(false);
    activeImageIdRef.current = null;
    requestIdRef.current++;
  }, []);

  const fetchLensOCR = useCallback(async (imgId?: string, imgPath?: string) => {
    if (!imgId && !imgPath) return;
    ocrAbortRef.current?.abort();
    const controller = new AbortController();
    ocrAbortRef.current = controller;

    const fetchTargetKey = imgId || imgPath || '';
    activeImageIdRef.current = fetchTargetKey;
    const currentRequestId = ++requestIdRef.current;
    setLensData(null);
    setLensError(null);
    setIsLensLoading(true);
    try {
      const resp = await extractImageOCR(
        {
          image_id: imgId,
          image_path: imgPath,
        },
        { signal: controller.signal },
      );
      // Guard against race conditions: only update if this is still the active image and request
      if (
        activeImageIdRef.current === fetchTargetKey &&
        requestIdRef.current === currentRequestId
      ) {
        if (resp.success && resp.data) {
          setLensData(resp.data);
        } else {
          setLensError(resp.message || 'Failed to extract text');
        }
      }
    } catch (err) {
      if (isAbortError(err)) {
        return;
      }
      console.error('Failed to extract text for Lens:', err);
      if (
        activeImageIdRef.current === fetchTargetKey &&
        requestIdRef.current === currentRequestId
      ) {
        setLensError(getOCRErrorMessage(err));
      }
    } finally {
      if (
        activeImageIdRef.current === fetchTargetKey &&
        requestIdRef.current === currentRequestId
      ) {
        setIsLensLoading(false);
      }
    }
  }, []);

  const handleRetryLens = useCallback(() => {
    if (currentImage) {
      fetchLensOCR(currentImage.id, currentImage.path);
    }
  }, [currentImage, fetchLensOCR]);

  const handleToggleLens = useCallback(() => {
    if (isLensActive) {
      turnOffLens();
    } else if (isOCRAvailable) {
      setIsLensActive(true);
      if (currentImage) {
        fetchLensOCR(currentImage.id, currentImage.path);
      }
    }
  }, [isLensActive, isOCRAvailable, currentImage, fetchLensOCR, turnOffLens]);

  const handleOpenLens = useCallback(() => {
    if (!isLensActive && isOCRAvailable) {
      setIsLensActive(true);
      if (currentImage) {
        fetchLensOCR(currentImage.id, currentImage.path);
      }
    }
  }, [isLensActive, isOCRAvailable, currentImage, fetchLensOCR]);

  // Track active image key to deactivate lens when switching images
  const currentImageKey = currentImage
    ? currentImage.id || currentImage.path
    : null;
  const prevImageKeyRef = useRef<string | null>(currentImageKey);

  // Reset lens when navigating away from an image (e.g. to a video or next image)
  useEffect(() => {
    if (prevImageKeyRef.current !== currentImageKey) {
      prevImageKeyRef.current = currentImageKey;
      if (isLensActive) {
        turnOffLens();
      }
    }
  }, [currentImageKey, isLensActive, turnOffLens]);

  useEffect(() => {
    if (type !== 'image' && isLensActive) {
      turnOffLens();
    }
  }, [type, isLensActive, turnOffLens]);

  // Custom hooks
  const { viewState, handlers } = useImageViewControls();
  const resetViewerState = useCallback(() => {
    handlers.resetZoom();
    setResetSignal((s) => s + 1);
  }, [handlers]);

  // Navigation handlers
  const handleNextImage = useCallback(() => {
    if (currentViewIndex < images.length - 1) {
      if (isLensActive) turnOffLens();
      dispatch(setCurrentViewIndex(currentViewIndex + 1));
      resetViewerState();
    }
  }, [
    dispatch,
    resetViewerState,
    currentViewIndex,
    images.length,
    isLensActive,
    turnOffLens,
  ]);

  const handlePreviousImage = useCallback(() => {
    if (currentViewIndex > 0) {
      if (isLensActive) turnOffLens();
      dispatch(setCurrentViewIndex(currentViewIndex - 1));
      resetViewerState();
    }
  }, [dispatch, resetViewerState, currentViewIndex, isLensActive, turnOffLens]);

  const handleClose = useCallback(() => {
    if (isLensActive) turnOffLens();
    dispatch(closeImageView());
    onClose && onClose();
  }, [dispatch, onClose, isLensActive, turnOffLens]);

  const handleThumbnailClick = useCallback(
    (index: number) => {
      if (isLensActive) turnOffLens();
      dispatch(setCurrentViewIndex(index));
      resetViewerState();
    },
    [dispatch, resetViewerState, isLensActive, turnOffLens],
  );

  const location = useLocation();
  const { toggleFavourite } = useToggleFav();
  const { deleteImages } = useDeleteImages();

  // May delete straight away: "Don't show again" skips the dialog entirely.
  const handleOpenDeleteDialog = useCallback(() => {
    if (!currentImage?.id) return;
    if (getSkipDeleteConfirmationPreference()) {
      deleteImages({
        imageIds: [currentImage.id],
        deleteFromDevice: getDeleteFromComputerPreference(),
      });
      return;
    }
    setDeleteFromDevice(getDeleteFromComputerPreference());
    setDontShowAgain(false);
    setPendingDeleteId(currentImage.id);
  }, [currentImage, deleteImages]);

  const handleConfirmDelete = useCallback(() => {
    if (!pendingDeleteId) return;
    // Whatever was chosen in the dialog becomes the new default for next
    // time, independent of whether "don't show again" was also checked.
    setDeleteFromComputerPreference(deleteFromDevice);
    if (dontShowAgain) {
      setSkipDeleteConfirmationPreference(true);
    }
    deleteImages({ imageIds: [pendingDeleteId], deleteFromDevice });
  }, [pendingDeleteId, deleteImages, deleteFromDevice, dontShowAgain]);

  const handleDeleteDialogOpenChange = useCallback((open: boolean) => {
    if (!open) setPendingDeleteId(null);
  }, []);

  // Loop to first image handler for slideshow
  const handleLoopToStart = useCallback(() => {
    if (isLensActive) turnOffLens();
    dispatch(setCurrentViewIndex(0));
    resetViewerState();
  }, [dispatch, resetViewerState, isLensActive, turnOffLens]);

  // Slideshow functionality
  const { isSlideshowActive, toggleSlideshow } = useSlideshow(
    totalImages,
    handleNextImage,
    handleLoopToStart,
    currentViewIndex,
    isDeleteDialogOpen,
  );

  /** Opens the system file explorer at the current image's location. */
  const handleOpenFolder = async () => {
    if (!currentImage?.path) return;
    try {
      await revealItemInDir(currentImage.path);
    } catch (err) {
      console.error('Failed to open folder:', err);
    }
  };

  // Toggle functions
  const toggleInfo = useCallback(() => {
    setShowInfo((prev) => !prev);
  }, []);

  // Declared before the early return below, since hooks cannot be conditional.
  const handleToggleFavourite = useCallback(() => {
    if (currentImage) {
      if (currentImage?.id) {
        // Use custom handler if provided, otherwise use default
        if (onToggleFavorite) {
          onToggleFavorite(currentImage.id);
        } else {
          toggleFavourite(currentImage.id);
        }
      }
      if (location.pathname === ROUTES.FAVOURITES) handleClose();
    }
  }, [
    currentImage,
    toggleFavourite,
    onToggleFavorite,
    location.pathname,
    handleClose,
  ]);

  const handleZoomIn = useCallback(() => {
    imageViewerRef.current?.zoomIn();
  }, []);

  const handleZoomOut = useCallback(() => {
    imageViewerRef.current?.zoomOut();
  }, []);

  const handleResetZoom = useCallback(() => {
    imageViewerRef.current?.reset();
    resetViewerState();
  }, [resetViewerState]);

  // Keyboard navigation
  useKeyboardNavigation(
    {
      onClose: handleClose,
      onNext: handleNextImage,
      onPrevious: handlePreviousImage,
      onZoomIn: handleZoomIn,
      onZoomOut: handleZoomOut,
      onRotate: handlers.handleRotate,
      onToggleInfo: toggleInfo,
    },
    isDeleteDialogOpen,
  );

  // Early return if no images or invalid index
  if (!images?.length || currentViewIndex === -1 || !currentImage) {
    return null;
  }

  // Safe variables
  const currentImagePath = currentImage.path;
  const currentImageAlt = `image-${currentViewIndex}`;
  return (
    <div className="fixed inset-0 z-50 mt-0 flex flex-col bg-linear-to-b from-white/95 to-white/98 backdrop-blur-lg dark:from-black/95 dark:to-black/98">
      {/* Controls */}
      <MediaViewControls
        showInfo={showInfo}
        onToggleInfo={toggleInfo}
        onToggleFavourite={handleToggleFavourite}
        isFavourite={currentImage.isFavourite || false}
        onOpenFolder={handleOpenFolder}
        onDelete={type === 'image' ? handleOpenDeleteDialog : undefined}
        isSlideshowActive={isSlideshowActive}
        onToggleSlideshow={toggleSlideshow}
        onClose={handleClose}
        type={type}
        onOpenOCR={type === 'image' ? handleToggleLens : undefined}
        isLensActive={isLensActive}
        isOCRDisabled={!isOCRAvailable}
        ocrUnavailableReason="OCR engine is unavailable on this system"
      />

      <ConfirmDialog
        open={isDeleteDialogOpen}
        onOpenChange={handleDeleteDialogOpenChange}
        title="Delete photo"
        description="Remove this Photo from PictoPy"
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

      {/* Main viewer area */}
      <div
        className="relative flex h-full w-full items-center justify-center overflow-visible"
        onClick={(e) => {
          if (e.target === e.currentTarget) handleClose();
        }}
      >
        {type === 'image' && (
          <ImageViewer
            key={currentImageKey}
            ref={imageViewerRef}
            imagePath={currentImagePath}
            alt={currentImageAlt}
            rotation={viewState.rotation}
            resetSignal={resetSignal}
            renderOverlay={({
              rawDimensions,
              imageOffset,
              rotation,
            }: OverlayRenderProps) =>
              isLensActive ? (
                <div
                  style={{
                    position: 'absolute',
                    left: `${imageOffset.left}px`,
                    top: `${imageOffset.top}px`,
                    width: `${rawDimensions.width}px`,
                    height: `${rawDimensions.height}px`,
                    transform: `rotate(${rotation}deg)`,
                    transformOrigin: 'center center',
                    pointerEvents: 'auto',
                    userSelect: 'text',
                  }}
                >
                  <OCRLensOverlay
                    lines={lensData?.lines || []}
                    imageDimensions={rawDimensions}
                    isActive={isLensActive}
                  />
                </div>
              ) : null
            }
          />
        )}

        {/* Floating Lens Toolbar */}
        {type === 'image' && isLensActive && (
          <OCRLensToolbar
            isLoading={isLensLoading}
            lineCount={lensData?.lines?.length || 0}
            fullText={lensData?.text || ''}
            error={lensError}
            onRetry={handleRetryLens}
            onCloseLens={turnOffLens}
            showThumbnails={showThumbnails}
          />
        )}

        {/* Navigation buttons */}
        <NavigationButtons
          onPrevious={handlePreviousImage}
          onNext={handleNextImage}
          disablePrevious={currentViewIndex <= 0}
          disableNext={currentViewIndex >= images.length - 1}
        />
      </div>

      {/* Zoom controls */}
      {type === 'image' && (
        <ZoomControls
          onZoomIn={handleZoomIn}
          onZoomOut={handleZoomOut}
          onRotate={handlers.handleRotate}
          onReset={handleResetZoom}
          showThumbnails={showThumbnails}
        />
      )}

      {/* Thumbnails */}
      <div
        onMouseEnter={() => setShowThumbnails(true)}
        onMouseLeave={() => setShowThumbnails(false)}
      >
        <MediaThumbnails
          images={images}
          currentIndex={currentViewIndex}
          showThumbnails={showThumbnails}
          onThumbnailClick={handleThumbnailClick}
          type={type}
        />
      </div>

      {/* Info panel */}
      <MediaInfoPanel
        show={showInfo}
        onClose={toggleInfo}
        currentImage={currentImage}
        currentIndex={currentViewIndex}
        totalImages={totalImages}
        onOpenOCR={type === 'image' ? handleOpenLens : undefined}
        isOCRDisabled={!isOCRAvailable}
        ocrUnavailableReason="OCR engine is unavailable on this system"
      />
    </div>
  );
}
