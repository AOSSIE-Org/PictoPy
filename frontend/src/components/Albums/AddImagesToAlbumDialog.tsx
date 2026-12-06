import React, { useState, useEffect } from 'react';
import { useDispatch } from 'react-redux';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ScrollArea } from '@/components/ui/scroll-area';
import { AddImagesToAlbumDialogProps } from '@/types/Album';
import { usePictoMutation, usePictoQuery } from '@/hooks/useQueryExtension';
import { addImagesToAlbum, fetchAllImages } from '@/api/api-functions';
import { showInfoDialog } from '@/features/infoDialogSlice';
import { useMutationFeedback } from '@/hooks/useMutationFeedback';
import { AspectRatio } from '@/components/ui/aspect-ratio';
import { Image } from '@/types/Media';
import { convertFileSrc } from '@tauri-apps/api/core';
import { Search, Check } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
export const AddImagesToAlbumDialog: React.FC<AddImagesToAlbumDialogProps> = ({
  isOpen,
  onClose,
  albumId,
  albumName,
}) => {
  const dispatch = useDispatch();
  const [selectedImages, setSelectedImages] = useState<Set<string>>(new Set());
  const [searchQuery, setSearchQuery] = useState('');
  const [allImages, setAllImages] = useState<Image[]>([]);
  const queryClient = useQueryClient();

  const { data: imagesData, isLoading } = usePictoQuery({
    queryKey: ['images'],
    queryFn: () => fetchAllImages(),
    enabled: isOpen,
  });

  useEffect(() => {
    if (imagesData?.data) {
      setAllImages(imagesData.data as Image[]);
    }
  }, [imagesData]);

  const addImagesMutation = usePictoMutation({
    mutationFn: (data: { image_ids: string[] }) =>
      addImagesToAlbum(albumId, data),
    // The list page shows a photo count per album, so it is stale after adding.
    // The detail keys are invalidated in onSuccess, which runs even if this
    // dialog unmounts before the request settles.
    autoInvalidateTags: ['albums'],
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['album', albumId] });
      queryClient.invalidateQueries({ queryKey: ['album-images', albumId] });
    },
  });

  useMutationFeedback(addImagesMutation, {
    loadingMessage: 'Adding images to album...',
    successTitle: 'Success',
    successMessage: `Images added to album successfully!`,
    errorTitle: 'Error',
    errorMessage: 'Failed to add images. Please try again.',
    onSuccess: () => {
      handleClose();
    },
  });

  const handleImageToggle = (imageId: string) => {
    const newSelected = new Set(selectedImages);
    if (newSelected.has(imageId)) {
      newSelected.delete(imageId);
    } else {
      newSelected.add(imageId);
    }
    setSelectedImages(newSelected);
  };

  const handleSubmit = () => {
    if (selectedImages.size === 0) {
      dispatch(
        showInfoDialog({
          title: 'No Images Selected',
          message: 'Please select at least one image to add to the album.',
          variant: 'info',
        }),
      );
      return;
    }

    addImagesMutation.mutate({ image_ids: Array.from(selectedImages) });
  };

  const handleClose = () => {
    setSelectedImages(new Set());
    setSearchQuery('');
    onClose();
  };

  const filteredImages = allImages.filter((image) => {
    const searchLower = searchQuery.toLowerCase();
    const fileName = image.path.split('/').pop()?.toLowerCase() || '';
    return fileName.includes(searchLower);
  });

  return (
    <Dialog open={isOpen} onOpenChange={handleClose}>
      <DialogContent className="flex max-h-[85vh] flex-col overflow-hidden p-0 sm:max-w-[820px]">
        <DialogHeader className="px-6 pt-6">
          <DialogTitle>Add Images to "{albumName}"</DialogTitle>
          <DialogDescription>
            Select images to add to this album. You can select multiple images.
          </DialogDescription>
        </DialogHeader>
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-hidden px-6 py-4">
          {/* Search Input */}
          <div className="relative shrink-0">
            <Search className="text-muted-foreground absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2" />
            <Input
              placeholder="Search images..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-10"
            />
          </div>
          {/* Image Grid */}
          <ScrollArea className="flex-1 overflow-auto">
            {isLoading ? (
              <div className="flex items-center justify-center py-8">
                <p className="text-muted-foreground">Loading images...</p>
              </div>
            ) : filteredImages.length === 0 ? (
              <div className="flex items-center justify-center py-8">
                <p className="text-muted-foreground">
                  {searchQuery
                    ? 'No images found matching your search'
                    : 'No images available'}
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-4 gap-3 p-4">
                {filteredImages.map((image) => (
                  <button
                    key={image.id}
                    type="button"
                    aria-pressed={selectedImages.has(image.id)}
                    aria-label={
                      image.path.split(/[/\\]/).pop() || 'Untitled image'
                    }
                    className="group hover:border-primary focus-visible:ring-ring relative w-full cursor-pointer appearance-none overflow-hidden rounded-md border-2 bg-transparent p-0 text-left transition-all focus-visible:ring-2 focus-visible:outline-none"
                    style={{
                      borderColor: selectedImages.has(image.id)
                        ? 'hsl(var(--primary))'
                        : 'transparent',
                    }}
                    onClick={() => handleImageToggle(image.id)}
                  >
                    <AspectRatio ratio={1}>
                      <img
                        src={convertFileSrc(image.thumbnailPath || image.path)}
                        alt=""
                        loading="lazy"
                        className="h-full w-full object-cover"
                        onError={(e) => {
                          const img = e.currentTarget;
                          img.onerror = null;
                          const placeholder = window.matchMedia(
                            '(prefers-color-scheme: dark)',
                          ).matches
                            ? '/placeholder-album.svg'
                            : '/placeholder-album-light.svg';
                          img.src = placeholder;
                        }}
                      />

                      {selectedImages.has(image.id) && (
                        <div className="bg-primary/20 absolute inset-0 flex items-center justify-center">
                          <div className="bg-primary flex h-8 w-8 items-center justify-center rounded-full">
                            <Check className="text-primary-foreground h-5 w-5" />
                          </div>
                        </div>
                      )}
                    </AspectRatio>
                  </button>
                ))}
              </div>
            )}
          </ScrollArea>
        </div>
        {/* Selected Count */}
        {selectedImages.size > 0 && (
          <div className="px-6 pb-2">
            <p className="text-muted-foreground text-sm">
              {selectedImages.size} image{selectedImages.size > 1 ? 's' : ''}{' '}
              selected
            </p>
          </div>
        )}
        <DialogFooter className="px-6 pb-6">
          <Button
            type="button"
            variant="outline"
            onClick={handleClose}
            disabled={addImagesMutation.isPending}
          >
            Cancel
          </Button>
          <Button
            onClick={handleSubmit}
            disabled={addImagesMutation.isPending || selectedImages.size === 0}
          >
            {addImagesMutation.isPending
              ? 'Adding...'
              : `Add ${selectedImages.size > 0 ? selectedImages.size : ''} Image${selectedImages.size !== 1 ? 's' : ''}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};
