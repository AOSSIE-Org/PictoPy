import type { CSSProperties, PropsWithChildren } from 'react';
import { cn } from '@/lib/utils';
import { GALLERY_GRID_SIZES, useGalleryView } from '@/hooks/useGalleryView';
import type { GallerySize } from '@/features/galleryViewSlice';

interface GalleryGridProps extends PropsWithChildren {
  className?: string;
  size?: GallerySize;
}

export function GalleryGrid({ children, className, size }: GalleryGridProps) {
  const [selectedSize] = useGalleryView();
  const gridSize = size ?? selectedSize;
  const { tileSize, gap } = GALLERY_GRID_SIZES[gridSize];
  const style: CSSProperties = {
    gridTemplateColumns: `repeat(auto-fill, minmax(min(100%, ${tileSize}px), min(100%, ${tileSize}px)))`,
    gap: `${gap}px`,
  };

  return (
    <div
      className={cn('grid', className)}
      data-gallery-size={gridSize}
      style={style}
    >
      {children}
    </div>
  );
}
