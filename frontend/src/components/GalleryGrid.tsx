import { Children, type PropsWithChildren } from 'react';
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

  return (
    <div
      className={cn('grid justify-center p-3', className)}
      data-gallery-size={gridSize}
      style={{
        gridTemplateColumns: `repeat(auto-fill, ${tileSize}px)`,
        gap: `${gap}px`,
      }}
    >
      {Children.map(children, (child) => (
        <div className="shrink-0" style={{ width: `${tileSize}px` }}>
          {child}
        </div>
      ))}
    </div>
  );
}
