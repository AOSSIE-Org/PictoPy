import { useEffect, useState } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { ImageCard } from '@/components/Media/ImageCard';
import { GalleryGrid } from '@/components/GalleryGrid';
import { GalleryViewSelector } from '@/components/GalleryViewSelector';
import { MediaView } from '@/components/Media/MediaView';
import { VideoCard } from '@/components/Media/VideoCard';
import { VideoPlayerOverlay } from '@/components/VideoPlayer/VideoPlayerOverlay';
import { facePhotoToImage } from '@/utils/personUtils';
import { setCurrentViewIndex, setImages } from '@/features/imageSlice';
import {
  setCurrentViewIndex as setCurrentVideoViewIndex,
  setVideos,
} from '@/features/videoSlice';
import { showLoader, hideLoader } from '@/features/loaderSlice';
import { selectImages, selectIsImageViewOpen } from '@/features/imageSelectors';
import { selectIsVideoViewOpen, selectVideos } from '@/features/videoSelectors';
import { usePictoQuery, usePictoMutation } from '@/hooks/useQueryExtension';
import { fetchClusterImages, renameCluster } from '@/api/api-functions';
import { useNavigate, useParams } from 'react-router';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Check, Pencil, ArrowLeft } from 'lucide-react';

export const PersonImages = () => {
  const dispatch = useDispatch();
  const navigate = useNavigate();
  const { clusterId } = useParams<{ clusterId: string }>();
  const isImageViewOpen = useSelector(selectIsImageViewOpen);
  const images = useSelector(selectImages);
  const isVideoViewOpen = useSelector(selectIsVideoViewOpen);
  const videos = useSelector(selectVideos);
  const [clusterName, setClusterName] = useState<string>('random_name');
  const [isEditing, setIsEditing] = useState<boolean>(false);

  const [loadedClusterId, setLoadedClusterId] = useState<string | undefined>(
    undefined,
  );
  const { data, isLoading, isSuccess, isError } = usePictoQuery({
    queryKey: ['person-images', clusterId],
    queryFn: async () => fetchClusterImages({ clusterId: clusterId || '' }),
  });

  const { mutate: renameClusterMutate } = usePictoMutation({
    mutationFn: async (newName: string) =>
      renameCluster({ clusterId: clusterId || '', newName }),
  });

  useEffect(() => {
    if (isLoading) {
      dispatch(showLoader('Loading images'));
    } else if (isError) {
      dispatch(hideLoader());
    } else if (isSuccess) {
      const res = data?.data;
      dispatch(setImages((res?.images ?? []).map(facePhotoToImage)));
      dispatch(setVideos(res?.videos ?? []));
      setClusterName(res?.cluster_name || 'random_name');
      setLoadedClusterId(clusterId);
      dispatch(hideLoader());
    }
  }, [data, isSuccess, isError, isLoading, dispatch, clusterId]);

  // Fallback to query data until Redux slice syncs for this cluster (#1315)
  const personImages =
    clusterId !== undefined && loadedClusterId === clusterId
      ? images
      : (data?.data?.images ?? []).map(facePhotoToImage);
  const personVideos =
    clusterId !== undefined && loadedClusterId === clusterId
      ? videos
      : (data?.data?.videos ?? []);
  const displayName =
    clusterId !== undefined && loadedClusterId === clusterId
      ? clusterName
      : (data?.data?.cluster_name ?? 'random_name');

  const handleEditName = () => {
    setClusterName(clusterName);
    setIsEditing(true);
  };

  const handleSaveName = () => {
    setClusterName(clusterName);
    renameClusterMutate(clusterName);
    setIsEditing(false);
  };

  const handleNameChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setClusterName(e.target.value);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      handleSaveName();
    }
  };
  return (
    <div>
      <div className="my-6 flex items-center justify-between">
        <Button
          variant="outline"
          onClick={() => navigate(-1)} //Navigate 1 page back
          className="flex cursor-pointer items-center gap-2"
        >
          <ArrowLeft className="h-4 w-4" />
          Back
        </Button>

        <div className="flex items-center gap-3">
          <GalleryViewSelector />
          {isEditing ? (
            <div className="flex items-center gap-2">
              <Input
                value={clusterName}
                onChange={handleNameChange}
                onKeyDown={handleKeyDown}
                className="max-w-xs"
                placeholder="Enter person name"
              />
              <Button
                variant="outline"
                size="icon"
                onClick={handleSaveName}
                className="h-10 w-10 cursor-pointer"
              >
                <Check className="h-4 w-4" />
              </Button>
            </div>
          ) : (
            <Button
              variant="outline"
              onClick={handleEditName}
              className="flex cursor-pointer items-center gap-2"
            >
              <Pencil className="h-4 w-4" />
              Edit Name
            </Button>
          )}
        </div>
      </div>
      <div className="mb-6">
        <h1 className="text-2xl font-bold">{displayName}</h1>
      </div>
      <GalleryGrid className="pb-6">
        {personImages.map((image, index) => (
          <div key={image.id} className="group relative">
            <ImageCard
              image={image}
              imageIndex={index}
              className="w-full transition-transform duration-200 group-hover:scale-105"
              onClick={() => dispatch(setCurrentViewIndex(index))}
            />
          </div>
        ))}
      </GalleryGrid>

      {/* Videos the same person was found in, via their keyframes */}
      {personVideos.length > 0 && (
        <>
          <h2 className="mb-4 text-xl font-semibold">Videos</h2>
          <GalleryGrid className="pb-6">
            {personVideos.map((video, index) => (
              <div key={video.id} className="group relative">
                <VideoCard
                  video={video}
                  className="w-full transition-transform duration-200 group-hover:scale-105"
                  onClick={() => dispatch(setCurrentVideoViewIndex(index))}
                />
              </div>
            ))}
          </GalleryGrid>
        </>
      )}

      {/* Media Viewer Modals */}
      {isImageViewOpen && <MediaView images={personImages} />}
      {isVideoViewOpen && <VideoPlayerOverlay videos={personVideos} />}
    </div>
  );
};
