import { useRef, useImperativeHandle, useState, forwardRef } from 'react';
import { ImageOff } from 'lucide-react';
import { ZoomableImage, ZoomableImageRef } from './ZoomableImage';

interface ImageViewerProps {
  imagePath: string;
  alt: string;
  rotation: number;
  resetSignal?: number;
  thumbnailPath?: string;
}

export interface ImageViewerRef {
  zoomIn: () => void;
  zoomOut: () => void;
  reset: () => void;
}

export const ImageViewer = forwardRef<ImageViewerRef, ImageViewerProps>(
  ({ imagePath, alt, rotation, resetSignal, thumbnailPath }, ref) => {
    const zoomableImageRef = useRef<ZoomableImageRef>(null);
    const [previewFor, setPreviewFor] = useState<string | null>(null);

    useImperativeHandle(
      ref,
      () => ({
        zoomIn: () => zoomableImageRef.current?.zoomIn(),
        zoomOut: () => zoomableImageRef.current?.zoomOut(),
        reset: () => zoomableImageRef.current?.reset(),
      }),
      [],
    );

    return (
      <>
        <ZoomableImage
          ref={zoomableImageRef}
          imagePath={imagePath}
          alt={alt}
          rotation={rotation}
          resetSignal={resetSignal}
          fallbackPath={thumbnailPath}
          onFallback={() => setPreviewFor(imagePath)}
        />

        {/* The library outlives its files: a moved file or an unmounted
            drive leaves only the thumbnail, and the user should know why. */}
        {previewFor === imagePath && (
          <div
            role="status"
            aria-live="polite"
            className="absolute top-4 left-4 z-40 flex max-w-md items-start gap-2 rounded-md bg-black/5 px-3 py-2 text-sm text-gray-700 dark:bg-white/10 dark:text-white"
          >
            <ImageOff className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Showing a preview. The original file isn't available: it may have
              been moved, or be on a drive that isn't connected.
            </span>
          </div>
        )}
      </>
    );
  },
);

ImageViewer.displayName = 'ImageViewer';
