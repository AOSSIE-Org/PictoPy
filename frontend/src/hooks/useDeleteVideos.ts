import { useQueryClient } from '@tanstack/react-query';
import { useDispatch } from 'react-redux';
import { deleteVideos } from '@/api/api-functions/videos';
import { showInfoDialog } from '@/features/infoDialogSlice';
import { removeVideos } from '@/features/videoSlice';
import { MEMORIES_QUERY_KEY } from '@/hooks/useMemories';
import { useMutationFeedback } from '@/hooks/useMutationFeedback';
import { usePictoMutation } from '@/hooks/useQueryExtension';
import { Video } from '@/types/Media';

interface DeleteVideosArgs {
  videoId: string;
  deleteFromDevice: boolean;
  viewRevision: number;
}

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
          showInfoDialog({
            title: 'Some Files Could Not Be Deleted',
            message: `PictoPy could not finish deleting: ${failedPaths
              .map((path) => path.split(/[/\\]/).pop())
              .join(', ')}`,
            variant: 'error',
          }),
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
    showLoading: false,
    showSuccess: false,
    errorTitle: 'Delete Failed',
    errorMessage: 'Could not delete the video. Please try again.',
  });

  return {
    deleteVideos: mutation.mutateAsync,
    deleteVideosPending: mutation.isPending,
  };
};
