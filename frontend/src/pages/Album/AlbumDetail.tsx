import { useEffect, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { useParams, useNavigate, useLocation } from 'react-router';
import axios from 'axios';
import { Button } from '@/components/ui/button';
import { ArrowLeft, Plus, Trash2 } from 'lucide-react';
import { ImageCard } from '@/components/Media/ImageCard';
import { DetailPageHeader } from '@/components/DetailPage/DetailPageHeader';
import { MediaView } from '@/components/Media/MediaView';
import { AddImagesToAlbumDialog } from '@/components/Albums/AddImagesToAlbumDialog';
import { usePictoQuery, usePictoMutation } from '@/hooks/useQueryExtension';
import { useQueryClient } from '@tanstack/react-query';
import {
  getAlbumById,
  getAlbumImages,
  removeMultipleImagesFromAlbum,
  fetchAllImages,
} from '@/api/api-functions';
import {
  setSelectedAlbum,
  setAlbumImages,
  clearAlbumImages,
} from '@/features/albumsSlice';
import {
  setCurrentViewIndex,
  setImages,
  clearImages,
} from '@/features/imageSlice';
import {
  selectSelectedAlbum,
  selectAlbumImages,
} from '@/features/albumSelectors';
import { selectIsImageViewOpen } from '@/features/imageSelectors';
import { showInfoDialog } from '@/features/infoDialogSlice';
import { showLoader, hideLoader } from '@/features/loaderSlice';
import { useMutationFeedback } from '@/hooks/useMutationFeedback';
import { Album } from '@/types/Album';
import { Image } from '@/types/Media';

// Matches an ImageCard's square tile so the grid does not resize on load.
const ImageCardSkeleton: React.FC = () => (
  <div
    className="bg-muted aspect-square w-full animate-pulse rounded-lg"
    data-testid="album-image-skeleton"
  />
);

export const AlbumDetail = () => {
  const queryClient = useQueryClient();
  const dispatch = useDispatch();
  const navigate = useNavigate();
  const location = useLocation();
  const { albumId } = useParams<{ albumId: string }>();

  const album = useSelector(selectSelectedAlbum);
  const images = useSelector(selectAlbumImages);
  const isImageViewOpen = useSelector(selectIsImageViewOpen);

  const [isAddImagesDialogOpen, setIsAddImagesDialogOpen] = useState(false);
  const [selectedImages, setSelectedImages] = useState<Set<string>>(new Set());
  const [isSelectionMode, setIsSelectionMode] = useState(false);

  // Locked albums pass their password through navigation state.
  const password = location.state?.password;

  const { data: albumData, isLoading: isLoadingAlbum } = usePictoQuery({
    queryKey: ['album', albumId],
    queryFn: () => getAlbumById(albumId!),
    enabled: !!albumId,
  });

  const {
    data: imagesData,
    isLoading: isLoadingImages,
    isPending: isImagesPending,
    isSuccess: imagesSuccess,
    isError: imagesError,
    refetch: refetchImages,
  } = usePictoQuery({
    // Keyed on the password so each attempt is checked, not served from cache.
    queryKey: ['album-images', albumId, password],
    queryFn: () =>
      getAlbumImages(albumId!, password ? { password } : undefined),
    enabled: !!albumId && !!album,
    // Drop the result on leaving, so reopening after a password change checks
    // the password again instead of showing the album from cache.
    gcTime: 0,
    // A wrong password stays wrong, so retrying only delays the error.
    retry: (failureCount, error) => {
      if (axios.isAxiosError(error) && error.response?.status === 401) {
        return false;
      }
      return failureCount < 2;
    },
  });

  // Fetch all images to get full details
  const { data: allImagesData, isLoading: isLoadingAllImages } = usePictoQuery({
    queryKey: ['images'],
    queryFn: () => fetchAllImages(),
    enabled: !!albumId && !!album,
  });

  // The grid needs both responses: one names the album's images, the other
  // carries their details.
  const isLoadingContent = isLoadingImages || isLoadingAllImages;

  const removeImagesMutation = usePictoMutation({
    mutationFn: ({
      albumId,
      imageIds,
    }: {
      albumId: string;
      imageIds: string[];
    }) => removeMultipleImagesFromAlbum(albumId, { image_ids: imageIds }),
    autoInvalidateTags: ['albums'],
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({
        queryKey: ['album', variables.albumId],
      });
      queryClient.invalidateQueries({
        queryKey: ['album-images', variables.albumId],
      });
    },
  });

  useMutationFeedback(removeImagesMutation, {
    loadingMessage: 'Removing images from album...',
    successTitle: 'Success',
    successMessage: 'Images removed from album successfully!',
    errorTitle: 'Error',
    errorMessage: 'Failed to remove images. Please try again.',
    onSuccess: () => {
      setSelectedImages(new Set());
      setIsSelectionMode(false);
      refetchImages();
    },
  });

  useEffect(() => {
    if (albumData) {
      // Backend returns album data with album_id, album_name format
      const responseData = albumData.data as any;
      const backendAlbum = (responseData?.album || responseData) as any;

      if (backendAlbum && backendAlbum.album_id) {
        // Transform backend format to frontend format
        const albumInfo: Album = {
          id: backendAlbum.album_id,
          name: backendAlbum.album_name,
          description: backendAlbum.description || '',
          is_locked: backendAlbum.is_locked || false,
          cover_image_path: backendAlbum.cover_image_path,
          image_count: backendAlbum.image_count || 0,
          created_at: backendAlbum.created_at ?? null,
          updated_at: backendAlbum.updated_at ?? null,
        };
        dispatch(setSelectedAlbum(albumInfo));
      }
    }
  }, [albumData, dispatch]);

  useEffect(() => {
    if (imagesError) {
      dispatch(
        showInfoDialog({
          title: 'Error',
          message:
            'Failed to load album images. Please check your password and try again.',
          variant: 'error',
        }),
      );
      navigate('/albums');
    } else if (
      imagesSuccess &&
      imagesData &&
      allImagesData &&
      // The images request is keyed on the route, the selection on the
      // metadata request. Storing images while the selection still points at
      // the previous album lets setSelectedAlbum clear them as a stale album's
      // photos. Waiting for the two to agree keeps either response order safe.
      album?.id === albumId
    ) {
      // Backend returns {"success":true,"image_ids":[...]} structure
      const responseData = imagesData as any;
      const imageIds = (responseData?.image_ids || []) as string[];

      // Get full image data from all images
      const allImages = (allImagesData?.data || []) as Image[];

      // Filter images that are in this album
      const albumImages = allImages.filter((img) => imageIds.includes(img.id));

      dispatch(setAlbumImages(albumImages));
      dispatch(setImages(albumImages));
    }
  }, [
    imagesData,
    allImagesData,
    imagesSuccess,
    imagesError,
    dispatch,
    navigate,
    album?.id,
    albumId,
  ]);

  // Showing a locked album's header before the backend accepts the password
  // would suggest it is unlocked. Pending, since the check waits on the store.
  const isVerifyingPassword =
    (!!password || !!album?.is_locked) &&
    isImagesPending &&
    (isLoadingAlbum || !!albumData);

  useEffect(() => {
    if (!isVerifyingPassword) return;
    dispatch(showLoader('Verifying password...'));
    return () => {
      dispatch(hideLoader());
    };
  }, [isVerifyingPassword, dispatch]);

  useEffect(() => {
    return () => {
      dispatch(clearAlbumImages());
      dispatch(clearImages());
      dispatch(setSelectedAlbum(null));
    };
  }, [dispatch]);

  const handleImageClick = (index: number) => {
    if (isSelectionMode) {
      const imageId = images[index].id;
      const newSelected = new Set(selectedImages);
      if (newSelected.has(imageId)) {
        newSelected.delete(imageId);
      } else {
        newSelected.add(imageId);
      }
      setSelectedImages(newSelected);
    } else {
      dispatch(setCurrentViewIndex(index));
    }
  };

  const handleRemoveSelected = () => {
    if (selectedImages.size === 0) return;

    removeImagesMutation.mutate({
      albumId: albumId!,
      imageIds: Array.from(selectedImages),
    });
  };

  const handleBack = () => {
    navigate('/albums');
  };

  // A failed load redirects to /albums from an effect, which runs after this
  // render, so the album must not flash in between.
  if (isVerifyingPassword || imagesError) {
    return null;
  }

  if (isLoadingAlbum) {
    return (
      <div className="flex h-full items-center justify-center">
        <p className="text-muted-foreground">Loading album...</p>
      </div>
    );
  }

  if (!album) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="text-center">
          <p className="text-muted-foreground mb-4">Album not found</p>
          <Button onClick={handleBack}>
            <ArrowLeft className="mr-2 h-4 w-4" />
            Back to Albums
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <DetailPageHeader
        backLabel="Back to Albums"
        onBack={handleBack}
        title={album.name}
        description={album.description}
        meta={
          <>
            {images.length} {images.length === 1 ? 'photo' : 'photos'}
            {selectedImages.size > 0 && ` • ${selectedImages.size} selected`}
          </>
        }
        actions={
          isSelectionMode ? (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setIsSelectionMode(false);
                  setSelectedImages(new Set());
                }}
              >
                Cancel
              </Button>
              <Button
                variant="destructive"
                size="sm"
                onClick={handleRemoveSelected}
                disabled={selectedImages.size === 0}
              >
                <Trash2 className="mr-2 h-4 w-4" />
                Remove Selected
              </Button>
            </>
          ) : (
            <>
              {images.length > 0 && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setIsSelectionMode(true)}
                >
                  Select Images
                </Button>
              )}
              <Button size="sm" onClick={() => setIsAddImagesDialogOpen(true)}>
                <Plus className="mr-2 h-4 w-4" />
                Add Images
              </Button>
            </>
          )
        }
      />

      {/* Images Grid */}
      <div className="flex-1 overflow-y-auto pt-2">
        {isLoadingContent ? (
          <div className="grid grid-cols-2 gap-4 pb-6 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6">
            {Array.from({ length: 12 }).map((_, index) => (
              <ImageCardSkeleton key={index} />
            ))}
          </div>
        ) : images.length === 0 ? (
          <div className="flex h-full items-center justify-center">
            <div className="text-center">
              <p className="text-muted-foreground mb-4">
                No images in this album yet
              </p>
              <Button onClick={() => setIsAddImagesDialogOpen(true)}>
                <Plus className="mr-2 h-4 w-4" />
                Add Images
              </Button>
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-4 pb-6 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6">
            {images.map((image, index) => (
              <div
                key={image.id}
                className="relative cursor-pointer"
                onClick={() => handleImageClick(index)}
              >
                <ImageCard
                  image={image}
                  className={
                    isSelectionMode && selectedImages.has(image.id)
                      ? 'ring-primary ring-2 ring-offset-2'
                      : ''
                  }
                />
                {isSelectionMode && selectedImages.has(image.id) && (
                  <div className="bg-primary text-primary-foreground absolute top-2 right-2 flex h-6 w-6 items-center justify-center rounded-full">
                    ✓
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Media View */}
      {isImageViewOpen && <MediaView images={images} />}

      {/* Add Images Dialog */}
      <AddImagesToAlbumDialog
        isOpen={isAddImagesDialogOpen}
        onClose={() => {
          setIsAddImagesDialogOpen(false);
          refetchImages();
        }}
        albumId={albumId!}
        albumName={album.name}
      />
    </div>
  );
};

export default AlbumDetail;
