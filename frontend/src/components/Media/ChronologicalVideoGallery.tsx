import { useDispatch, useSelector } from 'react-redux';
import { VideoCard } from '@/components/Media/VideoCard';
import { Video } from '@/types/Media';
import { VideoPlayerOverlay } from '@/components/VideoPlayer/VideoPlayerOverlay';
import { setCurrentViewIndex } from '@/features/videoSlice';
import { selectIsVideoViewOpen } from '@/features/videoSelectors';
import {
  ChronologicalMediaGallery,
  MonthMarker,
} from './ChronologicalMediaGallery';

const VIDEO_ITEM_LABEL = { singular: 'video', plural: 'videos' };

type ChronologicalVideoGalleryProps = {
  videos: Video[];
  showTitle?: boolean;
  title?: string;
  titleRight?: React.ReactNode;
  className?: string;
  onMonthOffsetsChange?: (markers: MonthMarker[]) => void;
  scrollContainerRef?: React.RefObject<HTMLElement | null>;
};

export const ChronologicalVideoGallery = ({
  videos,
  showTitle = false,
  title = 'Video Gallery',
  titleRight,
  className = '',
  onMonthOffsetsChange,
  scrollContainerRef,
}: ChronologicalVideoGalleryProps) => {
  const dispatch = useDispatch();
  const isVideoViewOpen = useSelector(selectIsVideoViewOpen);

  return (
    <ChronologicalMediaGallery
      items={videos}
      itemLabel={VIDEO_ITEM_LABEL}
      showTitle={showTitle}
      title={title}
      titleRight={titleRight}
      className={className}
      onMonthOffsetsChange={onMonthOffsetsChange}
      scrollContainerRef={scrollContainerRef}
      renderItem={(video, chronologicalIndex) => (
        <VideoCard
          video={video}
          onClick={() => dispatch(setCurrentViewIndex(chronologicalIndex))}
          className="w-full transition-transform duration-200 group-hover:scale-105"
        />
      )}
      renderViewer={(sortedVideos) =>
        isVideoViewOpen ? <VideoPlayerOverlay videos={sortedVideos} /> : null
      }
    />
  );
};
