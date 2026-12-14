import { useQueryClient } from '@tanstack/react-query';
import { useDispatch } from 'react-redux';
import { deleteImages } from '@/api/api-functions/images';
import { deleteVideos } from '@/api/api-functions/videos';
import { removeImages } from '@/features/imageSlice';
import { showInfoDialog } from '@/features/infoDialogSlice';
import { removeVideos } from '@/features/videoSlice';
import { MEMORIES_QUERY_KEY } from '@/hooks/useMemories';
import { useMutationFeedback } from '@/hooks/useMutationFeedback';
import { usePictoMutation } from '@/hooks/useQueryExtension';
import type { Video } from '@/types/Media';

interface DeleteImagesArgs {
  imageIds: string[];
  /** True also deletes each file from its folder on disk. */
  deleteFromDevice: boolean;
}

interface DeleteVideosArgs {
  videoId: string;
  deleteFromDevice: boolean;
  viewRevision: number;
}

const deleteFeedbackOptions = {
  showLoading: false,
  showSuccess: false,
  errorTitle: 'Delete Failed',
};

function showFailedDeletionDialog(failedPaths: string[], message: string) {
  const filenames = failedPaths.map((path) => path.split(/[/\\]/).pop());

  return showInfoDialog({
    title: 'Some Files Could Not Be Deleted',
    message: `${message}: ${filenames.join(', ')}`,
    variant: 'error',
  });
}

export const useDeleteImages = () => {
  const dispatch = useDispatch();
  const queryClient = useQueryClient();

  const deleteImagesMutation = usePictoMutation({
    mutationFn: async ({ imageIds, deleteFromDevice }: DeleteImagesArgs) =>
      deleteImages({
        image_ids: imageIds,
        delete_from_device: deleteFromDevice,
      }),
    autoInvalidateTags: ['images'],
    onSuccess: (data) => {
      const { deleted_ids: deletedIds = [], failed_paths: failedPaths = [] } =
        data.data ?? {};

      // Drop only the ones that actually got deleted -- a path in
      // failed_paths means its row is still there, so it must keep showing.
      dispatch(removeImages(deletedIds));

      if (failedPaths.length > 0) {
        dispatch(
          showFailedDeletionDialog(
            failedPaths,
            'The following file(s) could not be deleted from your device',
          ),
        );
      }

      // Separate calls: autoInvalidateTags is passed through as a single queryKey
      // and matches by prefix, so neither of these matches ['images'].
      queryClient.invalidateQueries({ queryKey: ['album-images'] });
      queryClient.invalidateQueries({ queryKey: ['person-images'] });
      queryClient.invalidateQueries({ queryKey: MEMORIES_QUERY_KEY });
    },
  });

  useMutationFeedback(deleteImagesMutation, {
    ...deleteFeedbackOptions,
    errorMessage: 'Could not delete the photo. Please try again.',
  });

  return {
    deleteImages: (args: DeleteImagesArgs) => deleteImagesMutation.mutate(args),
    deleteImagesPending: deleteImagesMutation.isPending,
  };
};

export const useDeleteVideos = (getVisibleVideos: () => Video[]) => {
  const dispatch = useDispatch();
  const queryClient = useQueryClient();

  const mutation = usePictoMutation({
    mutationFn: ({ videoId, deleteFromDevice }: DeleteVideosArgs) =>
      deleteVideos({
        video_ids: [videoId],
        delete_from_device: deleteFromDevice,
      }),
    retry: false,
    onSuccess: (
      { data: { failed_paths: failedPaths } },
      { videoId, viewRevision },
    ) => {
      if (failedPaths.length > 0) {
        dispatch(
          showFailedDeletionDialog(
            failedPaths,
            'PictoPy could not finish deleting',
          ),
        );
        return;
      }

      const remainingVisibleCount = getVisibleVideos().filter(
        (video) => video.id !== videoId,
      ).length;
      // This request targets one video. An empty success means it was already
      // absent, for example if a folder scan removed it first.
      dispatch(
        removeVideos({
          ids: [videoId],
          remainingVisibleCount,
          viewRevision,
        }),
      );
      const affectedQueries = [
        ['videos'],
        ['search-results-videos'],
        ['person-images'],
        ['people-search'],
        ['face-search'],
        ['clusters'],
        MEMORIES_QUERY_KEY,
      ];
      for (const queryKey of affectedQueries) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
  });

  useMutationFeedback(mutation, {
    ...deleteFeedbackOptions,
    errorMessage: 'Could not delete the video. Please try again.',
  });

  return {
    deleteVideos: mutation.mutateAsync,
    deleteVideosPending: mutation.isPending,
  };
};
