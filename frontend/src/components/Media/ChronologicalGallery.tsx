import { useDispatch, useSelector } from 'react-redux';
import { ImageCard } from '@/components/Media/ImageCard';
import { Image } from '@/types/Media';
import { setCurrentViewIndex } from '@/features/imageSlice';
import { selectIsImageViewOpen } from '@/features/imageSelectors';
import {
  ChronologicalMediaGallery,
  MonthMarker,
} from './ChronologicalMediaGallery';
import { MediaView } from './MediaView';

export type { MonthMarker };

const IMAGE_ITEM_LABEL = { singular: 'image', plural: 'images' };

type ChronologicalGalleryProps = {
  images: Image[];
  showTitle?: boolean;
  title?: string;
  titleRight?: React.ReactNode;
  className?: string;
  onMonthOffsetsChange?: (markers: MonthMarker[]) => void;
  scrollContainerRef?: React.RefObject<HTMLElement | null>;
};

export const ChronologicalGallery = ({
  images,
  showTitle = false,
  title = 'Image Gallery',
  titleRight,
  className = '',
  onMonthOffsetsChange,
  scrollContainerRef,
}: ChronologicalGalleryProps) => {
  const dispatch = useDispatch();
  const isImageViewOpen = useSelector(selectIsImageViewOpen);

  return (
    <ChronologicalMediaGallery
      items={images}
      itemLabel={IMAGE_ITEM_LABEL}
      showTitle={showTitle}
      title={title}
      titleRight={titleRight}
      className={className}
      onMonthOffsetsChange={onMonthOffsetsChange}
      scrollContainerRef={scrollContainerRef}
      renderItem={(img, chronologicalIndex) => (
        <ImageCard
          image={img}
          onClick={() => dispatch(setCurrentViewIndex(chronologicalIndex))}
          className="w-full transition-transform duration-200 group-hover:scale-105"
        />
      )}
      renderViewer={(sortedImages) =>
        isImageViewOpen ? <MediaView images={sortedImages} /> : null
      }
    />
  );
};
