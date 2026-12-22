import { AspectRatio } from '@/components/ui/aspect-ratio';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { Check, Heart } from 'lucide-react';
import { useCallback, useState } from 'react';
import { Image } from '@/types/Media';
import { ImageTags } from './ImageTags';
import { convertFileSrc } from '@tauri-apps/api/core';
import { useToggleFav } from '@/hooks/useToggleFav';

interface ImageCardViewProps {
  image: Image;
  className?: string;
  isSelected?: boolean;
  showTags?: boolean;
  onClick?: () => void;
  imageIndex?: number;
}

export function ImageCard({
  image,
  className,
  isSelected = false,
  showTags = true,
  onClick,
}: ImageCardViewProps) {
  const [isImageHovered, setIsImageHovered] = useState(false);
  // Default to empty array if no tags are provided
  const tags = image.tags || [];
  const { toggleFavourite } = useToggleFav();

  // Prefer the generated thumbnail, but fall back to the original image and
  // finally a bundled placeholder. After the cache is cleared the DB still
  // holds a thumbnailPath whose file is gone, so without this the card would
  // show a broken image until the next folder sync regenerates the thumbnail.
  // Disk paths go through convertFileSrc; the bundled asset is served as-is.
  const PLACEHOLDER_SRC = '/placeholder-album.svg';
  const diskCandidates = [image.thumbnailPath, image.path].filter(
    (p): p is string => Boolean(p),
  );
  const [srcIndex, setSrcIndex] = useState(0);
  const imgSrc =
    srcIndex < diskCandidates.length
      ? convertFileSrc(diskCandidates[srcIndex])
      : PLACEHOLDER_SRC;
  const handleImgError = useCallback(() => {
    // Step down through disk candidates, then stop on the placeholder.
    setSrcIndex((i) => (i < diskCandidates.length ? i + 1 : i));
  }, [diskCandidates.length]);

  const handleToggleFavourite = useCallback(() => {
    if (image?.id) {
      toggleFavourite(image.id);
    }
  }, [image, toggleFavourite]);
  return (
    <div
      className={cn(
        'group bg-card cursor-pointer overflow-hidden rounded-lg border transition-all hover:shadow-md',
        isSelected ? 'ring-2 ring-[#4088fa]' : '',
        className,
      )}
      onMouseEnter={() => setIsImageHovered(true)}
      onMouseLeave={() => setIsImageHovered(false)}
      onClick={onClick}
    >
      <div className="relative">
        {/* Selection tick mark -- top-left, so it never overlaps the
            favourite button at top-right */}
        {isSelected && (
          <div className="absolute top-2 left-2 z-10 rounded-full bg-[#4088fa] p-1">
            <Check className="h-4 w-4 text-white" />
          </div>
        )}

        <AspectRatio ratio={1}>
          <img
            src={imgSrc}
            onError={handleImgError}
            alt={
              image.metadata?.name || image.path.split(/[/\\]/).pop() || 'Image'
            }
            loading="lazy"
            className={cn(
              'h-full w-full object-cover transition-transform group-hover:scale-105',
              isSelected ? 'opacity-95' : '',
            )}
          />
          {/* Dark overlay on hover */}
          <div className="pointer-events-none absolute inset-0 bg-black/30 opacity-0 transition-opacity duration-200 group-hover:opacity-100" />

          {/* Favourite action: top-right, matching VideoCard's placement */}
          <div className="absolute top-2 right-2 z-20 opacity-0 transition-opacity duration-200 group-hover:opacity-100 focus-within:opacity-100">
            <Button
              variant="ghost"
              size="icon"
              className={`cursor-pointer rounded-full p-2.5 text-white transition-all duration-300 ${
                image.isFavourite
                  ? 'bg-rose-500/80 hover:bg-rose-600 hover:shadow-lg'
                  : 'bg-white/10 hover:bg-white/20 hover:shadow-lg'
              }`}
              onClick={(e) => {
                e.stopPropagation();
                handleToggleFavourite();
              }}
            >
              {image.isFavourite ? (
                <Heart className="h-5 w-5" fill="currentColor"></Heart>
              ) : (
                <Heart className="h-5 w-5" />
              )}
              <span className="sr-only">Favourite</span>
            </Button>
          </div>
        </AspectRatio>

        {/* Tag section */}
        <ImageTags
          tags={tags}
          showTags={showTags}
          isImageHovered={isImageHovered}
        />
      </div>
    </div>
  );
}
