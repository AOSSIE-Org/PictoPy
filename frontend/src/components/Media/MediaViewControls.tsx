import React from 'react';
import {
  Info,
  Heart,
  Play,
  Pause,
  X,
  Folder,
  Trash2,
  ScanText,
} from 'lucide-react';

interface MediaViewControlsProps {
  showInfo: boolean;
  onToggleInfo: () => void;
  onToggleFavourite: () => void;
  onOpenFolder: () => Promise<void>;
  /** Omit to hide the delete button, for media that cannot be deleted yet. */
  onDelete?: () => void;
  isFavourite: boolean;
  isSlideshowActive: boolean;
  onToggleSlideshow: () => void;
  onClose: () => void;
  type?: string;
  onOpenOCR?: () => void;
  isLensActive?: boolean;
  isOCRDisabled?: boolean;
  ocrUnavailableReason?: string;
}

/** Control buttons for the full-screen media viewer. */
export const MediaViewControls: React.FC<MediaViewControlsProps> = ({
  showInfo,
  onToggleInfo,
  onToggleFavourite,
  onOpenFolder,
  onDelete,
  isFavourite,
  isSlideshowActive,
  onToggleSlideshow,
  onClose,
  type = 'image',
  onOpenOCR,
  isLensActive = false,
  isOCRDisabled = false,
  ocrUnavailableReason,
}) => {
  return (
    <div className="absolute top-4 right-4 z-50 flex items-center gap-3">
      <button
        onClick={onToggleInfo}
        className={`cursor-pointer rounded-full ${
          showInfo
            ? 'bg-indigo-500/70 text-white hover:bg-indigo-600/80'
            : 'bg-white/80 text-gray-700 shadow-md hover:bg-white hover:text-black dark:bg-black/50 dark:text-white/90 dark:shadow-none dark:hover:bg-black/20 dark:hover:text-white'
        } p-2.5 transition-all duration-200 hover:shadow-lg`}
        aria-label="Show Info"
        title="Show Info"
      >
        <Info className="h-5 w-5" />
      </button>

      {onDelete && (
        <button
          onClick={onDelete}
          className="cursor-pointer rounded-full bg-white/80 p-2.5 text-gray-700 shadow-md transition-all duration-200 hover:bg-rose-500/80 hover:text-white hover:shadow-lg dark:bg-black/50 dark:text-white/90 dark:shadow-none dark:hover:bg-rose-500/80 dark:hover:text-white"
          aria-label="Delete"
          title="Delete"
        >
          <Trash2 className="h-5 w-5" />
        </button>
      )}

      <button
        onClick={onOpenFolder}
        className="cursor-pointer rounded-full bg-white/80 p-2.5 text-gray-700 shadow-md transition-all duration-200 hover:bg-white hover:text-black hover:shadow-lg dark:bg-black/50 dark:text-white/90 dark:shadow-none dark:hover:bg-black/20 dark:hover:text-white"
        aria-label="Open Folder"
        title="Open Folder"
      >
        <Folder className="h-5 w-5" />
      </button>

      {type === 'image' && onOpenOCR && (
        <button
          onClick={onOpenOCR}
          disabled={isOCRDisabled}
          className={`rounded-full p-2.5 transition-all duration-200 ${
            isOCRDisabled
              ? 'cursor-not-allowed bg-white/40 text-gray-400 opacity-60 dark:bg-black/30 dark:text-white/40'
              : isLensActive
                ? 'cursor-pointer bg-sky-500 text-white shadow-lg ring-2 ring-sky-400 hover:bg-sky-600'
                : 'cursor-pointer bg-white/80 text-gray-700 shadow-md hover:bg-white hover:text-black dark:bg-black/50 dark:text-white/90 dark:shadow-none dark:hover:bg-black/20 dark:hover:text-white'
          }`}
          aria-label={isLensActive ? 'Close Lens' : 'Lens Text Selection'}
          title={
            isOCRDisabled
              ? ocrUnavailableReason || 'OCR is unavailable'
              : isLensActive
                ? 'Close Lens'
                : 'Lens Text Selection'
          }
        >
          <ScanText className="h-5 w-5" />
        </button>
      )}

      <button
        onClick={onToggleFavourite}
        className={`cursor-pointer rounded-full p-2.5 transition-all duration-300 ${
          isFavourite
            ? 'bg-rose-500/80 text-white hover:bg-rose-600 hover:shadow-lg'
            : 'bg-white/80 text-gray-700 shadow-md hover:bg-white hover:text-black hover:shadow-lg dark:bg-black/50 dark:text-white dark:shadow-none dark:hover:bg-black/20 dark:hover:text-white'
        }`}
        aria-label={
          isFavourite ? 'Remove from favourites' : 'Add to favourites'
        }
        title="Favourites"
      >
        <Heart className={`h-5 w-5 ${isFavourite ? 'fill-current' : ''}`} />
      </button>

      {type === 'image' && (
        <button
          onClick={onToggleSlideshow}
          className="flex cursor-pointer items-center gap-2 rounded-full bg-indigo-500/70 px-4 py-2 text-white transition-all duration-200 hover:bg-indigo-600/80 hover:shadow-lg"
          aria-label="Toggle Slideshow"
          title="SlideShow"
        >
          {isSlideshowActive ? (
            <Pause className="h-4 w-4" />
          ) : (
            <Play className="h-4 w-4" />
          )}
          <span className="text-sm font-medium">
            {isSlideshowActive ? 'Pause' : 'Slideshow'}
          </span>
        </button>
      )}

      <button
        onClick={onClose}
        className="ml-2 cursor-pointer rounded-full bg-white/80 p-2.5 text-gray-700 shadow-md transition-all duration-200 hover:bg-white hover:text-black hover:shadow-lg dark:bg-black/50 dark:text-white/90 dark:shadow-none dark:hover:bg-black/20 dark:hover:text-white"
        aria-label="Close"
        title="Close"
      >
        <X className="h-5 w-5" />
      </button>
    </div>
  );
};
