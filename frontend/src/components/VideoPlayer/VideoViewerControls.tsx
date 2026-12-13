import React from 'react';
import { Info, Heart, X, Folder, ListVideo, Trash2 } from 'lucide-react';

interface VideoViewerControlsProps {
  showInfo: boolean;
  onToggleInfo: () => void;
  onOpenFolder: () => void | Promise<void>;
  onToggleFavourite: () => void;
  onDelete: () => void;
  deleteDisabled: boolean;
  isFavourite: boolean;
  autoPlayNext: boolean;
  onToggleAutoPlayNext: () => void;
  onClose: () => void;
}

/** Control buttons for the full-screen video viewer. */
export const VideoViewerControls: React.FC<VideoViewerControlsProps> = ({
  showInfo,
  onToggleInfo,
  onOpenFolder,
  onToggleFavourite,
  onDelete,
  deleteDisabled,
  isFavourite,
  autoPlayNext,
  onToggleAutoPlayNext,
  onClose,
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
        aria-pressed={showInfo}
        aria-label={showInfo ? 'Hide Info' : 'Show Info'}
        title={showInfo ? 'Hide Info' : 'Show Info'}
      >
        <Info className="h-5 w-5" />
      </button>

      <button
        onClick={onDelete}
        disabled={deleteDisabled}
        className="cursor-pointer rounded-full bg-white/80 p-2.5 text-gray-700 shadow-md transition-all duration-200 hover:bg-rose-500/80 hover:text-white hover:shadow-lg disabled:cursor-not-allowed disabled:opacity-50 dark:bg-black/50 dark:text-white/90 dark:shadow-none dark:hover:bg-rose-500/80 dark:hover:text-white"
        aria-label="Delete video"
        title="Delete video"
      >
        <Trash2 className="h-5 w-5" />
      </button>

      <button
        onClick={onOpenFolder}
        className="cursor-pointer rounded-full bg-white/80 p-2.5 text-gray-700 shadow-md transition-all duration-200 hover:bg-white hover:text-black hover:shadow-lg dark:bg-black/50 dark:text-white/90 dark:shadow-none dark:hover:bg-black/20 dark:hover:text-white"
        aria-label="Open Folder"
        title="Open Folder"
      >
        <Folder className="h-5 w-5" />
      </button>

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

      <button
        onClick={onToggleAutoPlayNext}
        aria-pressed={autoPlayNext}
        className={`flex cursor-pointer items-center gap-2 rounded-full px-4 py-2 transition-all duration-200 hover:shadow-lg ${
          autoPlayNext
            ? 'bg-indigo-500/70 text-white hover:bg-indigo-600/80'
            : 'bg-white/80 text-gray-700 shadow-md hover:bg-white hover:text-black dark:bg-black/50 dark:text-white dark:shadow-none dark:hover:bg-black/20 dark:hover:text-white'
        }`}
        aria-label="Toggle auto-play next"
        title="Auto-play next"
      >
        <ListVideo className="h-4 w-4" />
        <span className="text-sm font-medium">
          {autoPlayNext ? 'Auto-play On' : 'Auto-play'}
        </span>
      </button>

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
