import { useRef, useImperativeHandle, forwardRef } from 'react';
import {
  ZoomableImage,
  ZoomableImageRef,
  OverlayRenderProps,
} from './ZoomableImage';

interface ImageViewerProps {
  imagePath: string;
  alt: string;
  rotation: number;
  resetSignal?: number;
  renderOverlay?: (props: OverlayRenderProps) => React.ReactNode;
}

export interface ImageViewerRef {
  zoomIn: () => void;
  zoomOut: () => void;
  reset: () => void;
}

export const ImageViewer = forwardRef<ImageViewerRef, ImageViewerProps>(
  ({ imagePath, alt, rotation, resetSignal, renderOverlay }, ref) => {
    const zoomableImageRef = useRef<ZoomableImageRef>(null);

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
      <ZoomableImage
        ref={zoomableImageRef}
        imagePath={imagePath}
        alt={alt}
        rotation={rotation}
        resetSignal={resetSignal}
        renderOverlay={renderOverlay}
      />
    );
  },
);

ImageViewer.displayName = 'ImageViewer';
