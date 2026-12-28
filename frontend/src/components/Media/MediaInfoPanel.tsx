import React from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { open } from '@tauri-apps/plugin-shell';
import { invoke } from '@tauri-apps/api/core';
import {
  X,
  ImageIcon as ImageLucide,
  Calendar,
  MapPin,
  Tag,
  Info,
  SquareArrowOutUpRight,
  Plus,
  Minus,
  ScanText,
} from 'lucide-react';
import { Image } from '@/types/Media';

interface MediaInfoPanelProps {
  show: boolean;
  onClose: () => void;
  currentImage: Image | null;
  currentIndex: number;
  totalImages: number;
  onOpenOCR?: () => void;
  isOCRDisabled?: boolean;
  ocrUnavailableReason?: string;
}

export const MediaInfoPanel: React.FC<MediaInfoPanelProps> = ({
  show,
  onClose,
  currentImage,
  currentIndex,
  totalImages,
  onOpenOCR,
  isOCRDisabled = false,
  ocrUnavailableReason,
}) => {
  const [showAllTags, setShowAllTags] = React.useState(false);

  const tagResetKey = `${show}:${currentImage?.id ?? ''}`;
  const [prevTagResetKey, setPrevTagResetKey] = React.useState(tagResetKey);
  if (tagResetKey !== prevTagResetKey) {
    setPrevTagResetKey(tagResetKey);
    setShowAllTags(false);
  }

  const getFormattedDate = () => {
    if (currentImage?.metadata?.date_created) {
      return new Date(currentImage.metadata.date_created).toLocaleDateString(
        'en-US',
        {
          year: 'numeric',
          month: 'long',
          day: 'numeric',
        },
      );
    }
    return 'Date not available';
  };

  const getImageName = () => {
    if (!currentImage) return 'Image';
    // Handle both Unix (/) and Windows (\) path separators
    return currentImage.path?.split(/[/\\]/).pop() || 'Image';
  };

  const handleLocationClick = async () => {
    if (currentImage?.metadata?.latitude && currentImage?.metadata?.longitude) {
      const { latitude, longitude } = currentImage.metadata;
      try {
        await open(`https://maps.google.com/?q=${latitude},${longitude}`);
      } catch (error) {
        console.error('Failed to open map URL:', error);
      }
    }
  };

  return (
    <AnimatePresence>
      {show && (
        <motion.div
          initial={{ opacity: 0, x: -20 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: -20 }}
          transition={{ type: 'spring', stiffness: 260, damping: 25 }}
          className="absolute top-10 left-6 z-50 w-[350px] rounded-xl border border-black/10 bg-white/80 p-6 shadow-xl backdrop-blur-lg dark:border-white/10 dark:bg-black/60"
        >
          <div className="mb-4 flex items-center justify-between border-b border-black/10 pb-3 dark:border-white/10">
            <h3 className="text-xl font-medium text-gray-900 dark:text-white">
              Image Details
            </h3>
            <button
              onClick={onClose}
              className="text-gray-500 hover:text-gray-900 dark:text-white/70 dark:hover:text-white"
              aria-label="Close info panel"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <div className="space-y-4 text-sm">
            <div className="flex items-start gap-3">
              <div className="rounded-lg bg-black/5 p-2 dark:bg-white/10">
                <ImageLucide className="h-5 w-5 text-blue-600 dark:text-blue-400" />
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-xs text-gray-500 dark:text-white/50">Name</p>
                <p
                  className="truncate font-medium text-gray-900 dark:text-white"
                  title={getImageName()}
                >
                  {getImageName()}
                </p>
              </div>
            </div>

            <div className="flex items-start gap-3">
              <div className="rounded-lg bg-black/5 p-2 dark:bg-white/10">
                <Calendar className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
              </div>
              <div>
                <p className="text-xs text-gray-500 dark:text-white/50">Date</p>
                <p className="font-medium text-gray-900 dark:text-white">
                  {getFormattedDate()}
                </p>
              </div>
            </div>

            <div className="flex items-start gap-3">
              <div className="rounded-lg bg-black/5 p-2 dark:bg-white/10">
                <MapPin className="h-5 w-5 text-red-600 dark:text-red-400" />
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-xs text-gray-500 dark:text-white/50">
                  Location
                </p>
                {currentImage?.metadata?.latitude &&
                currentImage?.metadata?.longitude ? (
                  <button
                    type="button"
                    onClick={handleLocationClick}
                    className="flex w-full items-center truncate text-left font-medium text-gray-900 hover:underline dark:text-white"
                  >
                    {`Lat: ${currentImage.metadata.latitude.toFixed(4)}, Lon: ${currentImage.metadata.longitude.toFixed(4)}`}
                    <SquareArrowOutUpRight className="ml-1 h-[14px] w-[14px]" />
                  </button>
                ) : (
                  <p className="font-medium text-gray-900 dark:text-white">
                    Location not available
                  </p>
                )}
              </div>
            </div>

            <div className="flex items-start gap-3">
              <div className="rounded-lg bg-black/5 p-2 dark:bg-white/10">
                <Tag className="h-5 w-5 text-purple-600 dark:text-purple-400" />
              </div>
              <div className="flex-1">
                <p className="mb-1 text-xs text-gray-500 dark:text-white/50">
                  Tags
                </p>
                {currentImage?.tags?.length ? (
                  <div className="flex flex-wrap gap-1">
                    {(showAllTags
                      ? currentImage.tags
                      : currentImage.tags.slice(0, 3)
                    ).map((tag, i) => (
                      <span
                        key={i}
                        className="rounded-full border border-black/20 px-2 py-0.5 text-xs text-gray-800 dark:border-white/30 dark:text-white"
                      >
                        {tag}
                      </span>
                    ))}
                    {currentImage.tags.length > 3 && (
                      <button
                        type="button"
                        onClick={() => setShowAllTags((prev) => !prev)}
                        className="focus-visible:ring-ring/50 inline-flex items-center gap-1.5 rounded-full bg-black/10 px-2 py-0.5 text-xs font-medium whitespace-nowrap text-gray-800 shadow-xs transition-all outline-none hover:bg-black/15 focus-visible:ring-[3px] dark:bg-white/15 dark:text-white dark:hover:bg-white/20"
                      >
                        {showAllTags ? (
                          <Minus
                            className="h-2.5 w-2.5 shrink-0"
                            strokeWidth={2.5}
                          />
                        ) : (
                          <Plus
                            className="h-2.5 w-2.5 shrink-0"
                            strokeWidth={2.5}
                          />
                        )}
                        <span>{showAllTags ? 'show less' : 'show more'}</span>
                      </button>
                    )}
                  </div>
                ) : (
                  <p className="text-gray-500 dark:text-white/60">
                    No tags available
                  </p>
                )}
              </div>
            </div>

            <div className="flex items-start gap-3">
              <div className="rounded-lg bg-black/5 p-2 dark:bg-white/10">
                <Info className="h-5 w-5 text-amber-600 dark:text-amber-400" />
              </div>
              <div>
                <p className="text-xs text-gray-500 dark:text-white/50">
                  Position
                </p>
                <p className="font-medium text-gray-900 dark:text-white">
                  {currentIndex + 1} of {totalImages}
                </p>
              </div>
            </div>

            {onOpenOCR && (
              <div className="flex items-start gap-3">
                <div className="rounded-lg bg-black/5 p-2 dark:bg-white/10">
                  <ScanText className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-xs text-gray-500 dark:text-white/50">
                    Recognized Text
                  </p>
                  <button
                    type="button"
                    onClick={onOpenOCR}
                    disabled={isOCRDisabled}
                    title={
                      isOCRDisabled
                        ? ocrUnavailableReason || 'OCR is unavailable'
                        : undefined
                    }
                    className={`mt-0.5 flex items-center gap-1 text-xs font-medium ${
                      isOCRDisabled
                        ? 'cursor-not-allowed text-gray-400 dark:text-white/40'
                        : 'cursor-pointer text-indigo-600 hover:underline dark:text-indigo-400'
                    }`}
                  >
                    <span>
                      {isOCRDisabled
                        ? ocrUnavailableReason || 'OCR unavailable'
                        : 'Extract & copy text'}
                    </span>
                  </button>
                </div>
              </div>
            )}

            <div className="mt-4 border-t border-black/10 pt-3 dark:border-white/10">
              <button
                className="w-full rounded-lg bg-black/5 py-2 text-gray-900 hover:bg-black/10 dark:bg-white/10 dark:text-white dark:hover:bg-white/20"
                onClick={async (e) => {
                  e.preventDefault();
                  if (currentImage?.path) {
                    try {
                      await invoke<void>('open_image_file', {
                        path: currentImage.path,
                      });
                    } catch (err) {
                      console.error('Failed to open file:', err);
                    }
                  }
                }}
              >
                Open Original File
              </button>
            </div>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
