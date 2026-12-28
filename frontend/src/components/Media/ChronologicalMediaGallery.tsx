import { useMemo, useRef, useEffect, useCallback } from 'react';
import { MEDIA_GRID_CLASS } from '@/constants/layout';
import { cn } from '@/lib/utils';
import { groupImagesByYearMonthFromMetadata } from '@/utils/dateUtils';

export type MonthMarker = {
  offset: number;
  month: string;
  year: string;
};

type ChronologicalMediaItem = {
  id: string;
  metadata?: { date_created: string | null };
};

export type ChronologicalMediaGalleryProps<T extends ChronologicalMediaItem> = {
  items: T[];
  itemLabel: { singular: string; plural: string };
  renderItem: (item: T, chronologicalIndex: number) => React.ReactNode;
  renderViewer?: (sortedItems: T[]) => React.ReactNode;
  showTitle?: boolean;
  title?: string;
  titleRight?: React.ReactNode;
  className?: string;
  onMonthOffsetsChange?: (markers: MonthMarker[]) => void;
  scrollContainerRef?: React.RefObject<HTMLElement | null>;
};

export const ChronologicalMediaGallery = <T extends ChronologicalMediaItem>({
  items,
  itemLabel,
  renderItem,
  renderViewer,
  showTitle = false,
  title = 'Gallery',
  titleRight,
  className = '',
  onMonthOffsetsChange,
  scrollContainerRef,
}: ChronologicalMediaGalleryProps<T>) => {
  const monthHeaderRefs = useRef<Map<string, HTMLDivElement | null>>(new Map());
  const galleryRef = useRef<HTMLDivElement>(null);

  const grouped = useMemo(
    () => groupImagesByYearMonthFromMetadata(items),
    [items],
  );

  const sortedGrouped = useMemo(() => {
    return Object.entries(grouped)
      .sort((a, b) => Number(b[0]) - Number(a[0]))
      .map(([year, months]) => ({
        year,
        months: Object.entries(months).sort(
          (a, b) => Number(b[0]) - Number(a[0]),
        ),
      }));
  }, [grouped]);

  // Flatten in displayed order so prev/next viewer navigation matches the grid.
  const chronologicallySortedItems = useMemo(() => {
    return sortedGrouped.flatMap(({ months }) =>
      months.flatMap(([, groupItems]) => groupItems),
    );
  }, [sortedGrouped]);

  const itemIndexMap = useMemo(() => {
    const map = new Map<string, number>();
    chronologicallySortedItems.forEach((item, idx) => {
      map.set(item.id, idx);
    });
    return map;
  }, [chronologicallySortedItems]);

  const recomputeMarkers = useCallback(() => {
    if (!onMonthOffsetsChange) return;
    if (monthHeaderRefs.current.size === 0) {
      onMonthOffsetsChange([]);
      return;
    }

    const scroller = scrollContainerRef?.current;
    const scrollerTop = scroller ? scroller.getBoundingClientRect().top : 0;

    const entries = Array.from(monthHeaderRefs.current.entries()).flatMap(
      ([key, el]) => {
        if (!el) return [];
        const [y, m] = key.split('-');
        const monthName = new Date(Number(y), Number(m) - 1).toLocaleString(
          'default',
          { month: 'long' },
        );
        const offset = scroller
          ? el.getBoundingClientRect().top - scrollerTop + scroller.scrollTop
          : el.offsetTop;
        return [{ offset, month: monthName, year: y }];
      },
    );
    entries.sort((a, b) => a.offset - b.offset);
    onMonthOffsetsChange(entries);
  }, [onMonthOffsetsChange, scrollContainerRef]);

  useEffect(() => {
    recomputeMarkers();
  }, [items, recomputeMarkers]);

  useEffect(() => {
    const elementToObserve = scrollContainerRef?.current ?? galleryRef.current;
    if (!elementToObserve) return;

    const observer = new ResizeObserver(recomputeMarkers);
    observer.observe(elementToObserve);

    return () => {
      observer.disconnect();
    };
  }, [recomputeMarkers, scrollContainerRef]);

  return (
    <>
      <div ref={galleryRef} className={cn('space-y-0', className)}>
        {showTitle && (
          <div className="mt-6 mb-6 flex items-center justify-between">
            <h1 className="text-2xl font-bold">{title}</h1>
            {titleRight && <div>{titleRight}</div>}
          </div>
        )}

        {sortedGrouped.map(({ year, months }) => (
          <div key={year} data-year={year}>
            {months.map(([month, groupItems]) => {
              const monthName = new Date(
                Number(year),
                Number(month) - 1,
              ).toLocaleString('default', { month: 'long' });

              return (
                <div
                  key={`${year}-${month}`}
                  className="mb-8"
                  data-timeline-month={`${year}-${month}`}
                  id={`timeline-section-${year}-${month}`}
                  ref={(el) => {
                    const key = `${year}-${month}`;
                    if (el) {
                      monthHeaderRefs.current.set(key, el);
                    } else {
                      monthHeaderRefs.current.delete(key);
                    }
                  }}
                >
                  <div className="bg-background sticky top-0 z-10 py-3 backdrop-blur-sm">
                    <h3 className="flex items-center text-xl font-semibold text-gray-800 dark:text-gray-200">
                      <div className="bg-primary mr-2 h-6 w-1"></div>
                      {monthName} {year}
                      <div className="mt-1 ml-2 text-sm font-normal text-gray-500">
                        {groupItems.length}{' '}
                        {groupItems.length === 1
                          ? itemLabel.singular
                          : itemLabel.plural}
                      </div>
                    </h3>
                  </div>

                  <div className={cn(MEDIA_GRID_CLASS, 'p-2')}>
                    {groupItems.map((item) => {
                      const chronologicalIndex =
                        itemIndexMap.get(item.id) ?? -1;

                      return (
                        <div key={item.id} className="group relative">
                          {renderItem(item, chronologicalIndex)}
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        ))}
      </div>
      {renderViewer?.(chronologicallySortedItems)}
    </>
  );
};
