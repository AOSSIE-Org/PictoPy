import {
  Children,
  type CSSProperties,
  type PropsWithChildren,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { cn } from '@/lib/utils';
import { GALLERY_GRID_SIZES, useGalleryView } from '@/hooks/useGalleryView';
import type { GallerySize } from '@/features/galleryViewSlice';

interface GalleryGridProps extends PropsWithChildren {
  className?: string;
  size?: GallerySize;
  balanced?: boolean;
  alignIncompleteRowLeft?: boolean;
}

export function GalleryGrid({
  children,
  className,
  size,
  balanced = false,
  alignIncompleteRowLeft = false,
}: GalleryGridProps) {
  const [selectedSize] = useGalleryView();
  const gridSize = size ?? selectedSize;
  const { tileSize, gap } = GALLERY_GRID_SIZES[gridSize];
  const gridRef = useRef<HTMLDivElement>(null);
  const [columnCount, setColumnCount] = useState<number | null>(null);
  const childrenArray = Children.toArray(children);

  useLayoutEffect(() => {
    const element = gridRef.current;
    if (!balanced || !alignIncompleteRowLeft || !element) return;

    const updateColumnCount = () => {
      const computedStyle = window.getComputedStyle(element);
      const horizontalPadding =
        (parseFloat(computedStyle.paddingLeft) || 0) +
        (parseFloat(computedStyle.paddingRight) || 0);
      const contentWidth = Math.max(0, element.clientWidth - horizontalPadding);
      const itemWidth = Math.max(1, Math.min(tileSize, contentWidth));
      const columns = Math.max(
        1,
        Math.floor((contentWidth + gap) / (itemWidth + gap)),
      );
      setColumnCount(columns);
    };

    updateColumnCount();
    const observer = new ResizeObserver(updateColumnCount);
    observer.observe(element);
    return () => observer.disconnect();
  }, [alignIncompleteRowLeft, balanced, gap, tileSize]);

  const rows =
    balanced && alignIncompleteRowLeft && columnCount !== null
      ? Array.from(
          { length: Math.ceil(childrenArray.length / columnCount) },
          (_, index) =>
            childrenArray.slice(
              index * columnCount,
              (index + 1) * columnCount,
            ),
        )
      : [childrenArray];

  const style: CSSProperties = balanced
    ? { gap: `${gap}px` }
    : {
        gridTemplateColumns: `repeat(auto-fill, minmax(min(100%, ${tileSize}px), min(100%, ${tileSize}px)))`,
        gap: `${gap}px`,
      };

  return (
    <div
      ref={gridRef}
      className={cn(
        balanced
          ? alignIncompleteRowLeft
            ? 'flex flex-col justify-evenly'
            : 'flex flex-wrap justify-evenly'
          : 'grid',
        className,
      )}
      data-gallery-size={gridSize}
      style={style}
    >
      {balanced && alignIncompleteRowLeft
        ? rows.map((row, index) => (
            <div
              key={index}
              className={cn(
                'flex',
                index === rows.length - 1 && row.length < (columnCount ?? 0)
                  ? 'justify-start'
                  : 'justify-center',
              )}
              style={{ gap: `${gap}px` }}
            >
              {row}
            </div>
          ))
        : children}
    </div>
  );
}
