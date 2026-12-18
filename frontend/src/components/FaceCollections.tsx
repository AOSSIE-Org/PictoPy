import {
  KeyboardEvent,
  ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { useNavigate } from 'react-router';
import {
  MotionValue,
  motion,
  useMotionValue,
  useSpring,
  useTransform,
} from 'framer-motion';
import { Card, CardContent } from '@/components/ui/card';
import { PersonAvatar } from '@/components/PersonAvatar';
import { getPersonName, getPhotoCountText } from '@/utils/personUtils';
import { Button } from '@/components/ui/button';
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Users,
} from 'lucide-react';
import { MultiPersonSearchDialog } from '@/components/Dialog/MultiPersonSearchDialog';
import { RootState } from '@/app/store';
import { setClusters } from '@/features/faceClustersSlice';
import { usePictoQuery } from '@/hooks/useQueryExtension';
import { useDockMagnificationPreference } from '@/hooks/useDockMagnificationPreference';
import { fetchAllClusters } from '@/api/api-functions';
import { cn } from '@/lib/utils';
import { Cluster } from '@/types/Media';

interface FaceCollectionsProps {
  onSearchActivated?: (
    names: string[],
    matchMode: 'match_any' | 'match_all',
  ) => void;
}

// How far from the pointer (px) a face still grows, and how large it gets.
const MAGNIFY_RANGE = 150;
const MAGNIFY_SCALE = 1.4;

const AVATAR_CLASS =
  'border-accent-foreground w-16 border-[1px] md:h-20 md:w-20';

// framer-motion's useReducedMotion reads the setting only once, so follow the
// media query itself to react when a system setting changes.
function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      const list = window.matchMedia?.(query);
      list?.addEventListener('change', onChange);
      return () => list?.removeEventListener('change', onChange);
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia?.(query).matches ?? false,
  );
}

// Faces move under the pointer when it moves and when the row scrolls, so
// either one changing has to re-measure them.
interface DockMotion {
  pointerX: MotionValue<number>;
  scrollLeft: MotionValue<number>;
}

interface DockAvatarProps {
  dock: DockMotion;
  children: ReactNode;
}

/** Scales its avatar up as the pointer nears it, like the macOS Dock. */
function DockAvatar({ dock, children }: DockAvatarProps) {
  const ref = useRef<HTMLDivElement>(null);
  const distance = useTransform<number, number>(
    [dock.pointerX, dock.scrollLeft],
    ([x]) => {
      const bounds = ref.current?.getBoundingClientRect();
      return bounds ? x - (bounds.left + bounds.width / 2) : Infinity;
    },
  );
  const scale = useSpring(
    useTransform(
      distance,
      [-MAGNIFY_RANGE, 0, MAGNIFY_RANGE],
      [1, MAGNIFY_SCALE, 1],
    ),
    { stiffness: 300, damping: 25, mass: 0.5 },
  );

  return (
    <motion.div
      ref={ref}
      data-testid="dock-avatar"
      style={{ scale, transformOrigin: 'bottom' }}
    >
      {children}
    </motion.div>
  );
}

interface PersonButtonProps {
  cluster: Cluster;
  className?: string;
  dock?: DockMotion;
  onSelect: (clusterId: string) => void;
}

function PersonButton({
  cluster,
  className,
  dock,
  onSelect,
}: PersonButtonProps) {
  const name = getPersonName(cluster);
  const avatar = <PersonAvatar cluster={cluster} className={AVATAR_CLASS} />;

  return (
    <button
      type="button"
      title={name}
      className={cn(
        'focus-visible:ring-ring flex cursor-pointer flex-col items-center gap-2 rounded-lg p-4 focus-visible:ring-2 focus-visible:outline-none',
        className,
      )}
      onClick={() => onSelect(cluster.cluster_id)}
    >
      {dock ? <DockAvatar dock={dock}>{avatar}</DockAvatar> : avatar}
      <div className="w-full text-center">
        <p className="truncate font-medium">{name}</p>
        <p className="text-muted-foreground text-xs">
          {getPhotoCountText(cluster.face_count, cluster.video_count)}
        </p>
      </div>
    </button>
  );
}

// Arrow keys move focus between people; focusing scrolls the person into view.
const handlePeopleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
  const current =
    event.target instanceof HTMLElement ? event.target.closest('button') : null;
  const sibling =
    event.key === 'ArrowLeft'
      ? current?.previousElementSibling
      : current?.nextElementSibling;
  if (sibling instanceof HTMLElement) {
    event.preventDefault();
    sibling.focus();
  }
};

export function FaceCollections({ onSearchActivated }: FaceCollectionsProps) {
  const navigate = useNavigate();
  const dispatch = useDispatch();
  const [isSearchDialogOpen, setIsSearchDialogOpen] = useState(false);
  const [isExpanded, setIsExpanded] = useState(false);
  const rowRef = useRef<HTMLDivElement>(null);
  const [canScrollLeft, setCanScrollLeft] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);
  const [page, setPage] = useState(1);
  const [pageCount, setPageCount] = useState(1);

  const { dockMagnification } = useDockMagnificationPreference();
  const prefersReducedMotion = useMediaQuery(
    '(prefers-reduced-motion: reduce)',
  );
  const isCoarsePointer = useMediaQuery('(pointer: coarse)');
  // Magnifying needs a hovering pointer and stays off when motion is reduced.
  const magnify =
    dockMagnification && !prefersReducedMotion && !isCoarsePointer;
  const pointerX = useMotionValue(Infinity);
  const rowScrollLeft = useMotionValue(0);
  const dock: DockMotion = { pointerX, scrollLeft: rowScrollLeft };

  const { clusters } = useSelector((state: RootState) => state.faceClusters);

  const { data: clustersData, isSuccess: clustersSuccess } = usePictoQuery({
    queryKey: ['clusters'],
    queryFn: fetchAllClusters,
  });

  useEffect(() => {
    if (clustersSuccess && clustersData?.data?.clusters) {
      const clusters = (clustersData.data.clusters || []) as Cluster[];
      dispatch(setClusters(clusters));
    }
  }, [clustersData, clustersSuccess, dispatch]);

  // Highest face_count first, so the most prominent people show up first.
  const sortedClusters = useMemo(
    () =>
      [...(clusters ?? [])].sort(
        (a: Cluster, b: Cluster) => (b.face_count ?? 0) - (a.face_count ?? 0),
      ),
    [clusters],
  );

  // One page is one visible width: the distance the ‹ › buttons scroll. A 1px
  // tolerance absorbs fractional scroll positions on scaled displays.
  const measureRow = useCallback(() => {
    const row = rowRef.current;
    if (!row) return;
    const { scrollLeft, clientWidth, scrollWidth } = row;
    const atEnd = scrollLeft + clientWidth >= scrollWidth - 1;
    const total =
      clientWidth > 0
        ? Math.max(1, Math.ceil((scrollWidth - 1) / clientWidth))
        : 1;
    rowScrollLeft.set(scrollLeft);
    setCanScrollLeft(scrollLeft > 1);
    setCanScrollRight(!atEnd);
    setPageCount(total);
    // The last page only counts once the row reaches its end, so "Page 4 of 4"
    // never shows while there are still people to the right.
    setPage(
      atEnd || total === 1
        ? total
        : Math.min(total - 1, Math.round(scrollLeft / clientWidth) + 1),
    );
  }, [rowScrollLeft]);

  // The row remounts when the grid collapses, and its width changes with the
  // people in it, so re-attach and re-measure in both cases.
  useEffect(() => {
    const row = rowRef.current;
    if (!row) return;
    measureRow();
    row.addEventListener('scroll', measureRow, { passive: true });
    const resizeObserver = new ResizeObserver(measureRow);
    resizeObserver.observe(row);
    return () => {
      row.removeEventListener('scroll', measureRow);
      resizeObserver.disconnect();
    };
  }, [sortedClusters.length, isExpanded, measureRow]);

  const scrollRow = (direction: -1 | 1) => {
    const row = rowRef.current;
    if (!row) return;
    row.scrollBy({ left: direction * row.clientWidth, behavior: 'smooth' });
  };

  const handlePersonClick = (clusterId: string) => {
    navigate(`/person/${clusterId}`);
  };

  if (!clusters || clusters.length === 0) {
    return (
      <Card className="border-primary/20 w-full">
        <CardContent className="p-6">
          <h2 className="mb-4 text-xl font-semibold">Face Collections</h2>
          <p className="text-muted-foreground">
            No face collections found. PictoPy will automatically detect and
            group faces as you add more photos.
          </p>
        </CardContent>
      </Card>
    );
  }

  const showToggle = isExpanded || canScrollLeft || canScrollRight;

  return (
    <Card className="border-primary/20 w-full">
      <CardContent>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-xl font-semibold">Face Collections</h2>
          <Button
            variant="ghost"
            size="sm"
            className="cursor-pointer"
            onClick={() => setIsSearchDialogOpen(true)}
            title="Search multiple people at once"
          >
            <Users className="mr-2 h-4 w-4" />
            Search multiple people
          </Button>
        </div>
        <p className="text-muted-foreground mb-6">
          PictoPy has identified these people in your photos. Click on a person
          to see all their photos.
        </p>
        {isExpanded ? (
          <div
            role="group"
            aria-label="People"
            onKeyDown={handlePeopleKeyDown}
            className="grid grid-cols-8 gap-4"
          >
            {sortedClusters.map((cluster: Cluster) => (
              <PersonButton
                key={cluster.cluster_id}
                cluster={cluster}
                className="min-w-0"
                onSelect={handlePersonClick}
              />
            ))}
          </div>
        ) : (
          // One row keeps this card a fixed height however many people there
          // are, so the photo grid below never moves (#1420). The top padding
          // leaves room for magnified faces.
          <div className="relative">
            <div
              ref={rowRef}
              role="group"
              aria-label="People"
              onKeyDown={handlePeopleKeyDown}
              onMouseMove={
                magnify ? (event) => pointerX.set(event.clientX) : undefined
              }
              onMouseLeave={magnify ? () => pointerX.set(Infinity) : undefined}
              className="hide-scrollbar flex snap-x snap-mandatory gap-4 overflow-x-auto scroll-smooth pt-4"
            >
              {sortedClusters.map((cluster: Cluster) => (
                <PersonButton
                  key={cluster.cluster_id}
                  cluster={cluster}
                  className="w-28 shrink-0 snap-start md:w-32"
                  dock={magnify ? dock : undefined}
                  onSelect={handlePersonClick}
                />
              ))}
            </div>
            {canScrollLeft && (
              <>
                <div className="from-card pointer-events-none absolute inset-y-0 left-0 w-16 bg-linear-to-r to-transparent" />
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-muted-foreground hover:text-foreground absolute top-1/2 left-0 -translate-y-1/2 cursor-pointer hover:bg-transparent"
                  aria-label="Scroll people left"
                  onClick={() => scrollRow(-1)}
                >
                  <ChevronLeft className="size-6" />
                </Button>
              </>
            )}
            {canScrollRight && (
              <>
                <div className="from-card pointer-events-none absolute inset-y-0 right-0 w-16 bg-linear-to-l to-transparent" />
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-muted-foreground hover:text-foreground absolute top-1/2 right-0 -translate-y-1/2 cursor-pointer hover:bg-transparent"
                  aria-label="Scroll people right"
                  onClick={() => scrollRow(1)}
                >
                  <ChevronRight className="size-6" />
                </Button>
              </>
            )}
          </div>
        )}
        {showToggle && (
          <div className="mt-2 grid grid-cols-3 items-center">
            {!isExpanded && pageCount > 1 && (
              <span className="text-muted-foreground col-start-2 justify-self-center text-sm">
                Page {page} of {pageCount}
              </span>
            )}
            <Button
              variant="ghost"
              size="sm"
              className="col-start-3 cursor-pointer justify-self-end"
              aria-expanded={isExpanded}
              onClick={() => setIsExpanded((expanded) => !expanded)}
            >
              {isExpanded ? (
                <>
                  Show less
                  <ChevronUp className="ml-1 h-4 w-4" />
                </>
              ) : (
                <>
                  Show all ({sortedClusters.length})
                  <ChevronDown className="ml-1 h-4 w-4" />
                </>
              )}
            </Button>
          </div>
        )}
        <MultiPersonSearchDialog
          open={isSearchDialogOpen}
          onOpenChange={setIsSearchDialogOpen}
          onSearchActivated={onSearchActivated}
        />
      </CardContent>
    </Card>
  );
}
