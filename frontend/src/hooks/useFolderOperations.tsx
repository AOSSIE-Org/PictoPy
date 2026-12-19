import { useEffect } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { focusManager, useQueryClient } from '@tanstack/react-query';
import { usePictoMutation, usePictoQuery } from '@/hooks/useQueryExtension';
import {
  enableAITagging,
  getAllFolders,
  disableAITagging,
  deleteFolders,
} from '@/api/api-functions';
import { selectAllFolders } from '@/features/folderSelectors';
import { setFolders, setTaggingStatus } from '@/features/folderSlice';
import { FolderDetails, isIndexingPending } from '@/types/Folder';
import { useMutationFeedback } from './useMutationFeedback';
import { getFoldersTaggingStatus } from '@/api/api-functions/folders';
import { MEMORIES_QUERY_KEY } from '@/hooks/useMemories';
import { getDeleteSubfoldersPreference } from '@/hooks/useDeleteSubfoldersPreference';

/**
 * Custom hook for folder operations
 * Manages folder queries, AI tagging mutations, and folder deletion
 */
export const useFolderOperations = () => {
  const dispatch = useDispatch();
  const queryClient = useQueryClient();
  const folders = useSelector(selectAllFolders);

  // Query for folders
  const foldersQuery = usePictoQuery({
    queryKey: ['folders'],
    queryFn: getAllFolders,
    refetchInterval: (query) => {
      const hasPending = folders.some(
        (f) => f.AI_Tagging && isIndexingPending(f.indexing_status),
      );
      if (!hasPending) return false;

      if (query.state.status === 'error') {
        // Back off after a failure instead of stopping outright, so progress
        // recovers if the backend comes back during indexing. But unlike the
        // healthy case below, don't keep hammering a failing backend while
        // the window isn't in focus -- refetchIntervalInBackground only
        // takes a static value, so this is the per-state equivalent of
        // setting it to false just for the error branch.
        return focusManager.isFocused() ? 10000 : false;
      }
      return 1000;
    },
    refetchIntervalInBackground: true,
    staleTime: 1000,
    retryOnMount: false, // Don't retry on component mount
    refetchOnWindowFocus: false, // Don't refetch when window gains focus
  });

  const taggingStatusQuery = usePictoQuery({
    queryKey: ['folders', 'tagging-status'],
    queryFn: getFoldersTaggingStatus,
    staleTime: 1000,
    refetchInterval: 1000,
    refetchIntervalInBackground: true,
    enabled: folders.some((f) => f.AI_Tagging),
    retry: 2, // Retry failed requests up to 2 times before giving up
    retryOnMount: false, // Don't retry on component mount
    refetchOnWindowFocus: false, // Don't refetch when window gains focus
  });

  // Apply feedback to the folders query
  useMutationFeedback(
    {
      isPending: foldersQuery.isLoading,
      isSuccess: foldersQuery.isSuccess,
      isError: foldersQuery.isError,
      error: foldersQuery.error,
    },
    {
      loadingMessage: 'Loading folders',
      showSuccess: false,
      errorMessage: 'Failed to load folders. Please try again.',
      onSuccess: () => {
        const folders = foldersQuery.data?.data?.folders as FolderDetails[];
        dispatch(setFolders(folders));
      },
    },
  );

  // Update Redux store when folders data changes
  useEffect(() => {
    if (foldersQuery.data?.data?.folders) {
      const folders = foldersQuery.data.data.folders as FolderDetails[];
      dispatch(setFolders(folders));
    }
  }, [foldersQuery.data, dispatch]);

  // Update Redux store with tagging status on each poll
  useEffect(() => {
    if (taggingStatusQuery.data?.success) {
      const raw = taggingStatusQuery.data.data as any;
      if (Array.isArray(raw)) {
        dispatch(setTaggingStatus(raw));
      }
    }
  }, [taggingStatusQuery.data, dispatch]);

  useEffect(() => {
    if (taggingStatusQuery.isError) {
      console.error(
        'Failed to fetch tagging status:',
        taggingStatusQuery.error,
      );

      const errorMessage = taggingStatusQuery.errorMessage || 'Unknown error';
      console.warn(`Tagging status query failed: ${errorMessage}`);
    }
  }, [
    taggingStatusQuery.isError,
    taggingStatusQuery.error,
    taggingStatusQuery.errorMessage,
  ]);

  // Enable AI tagging mutation
  const enableAITaggingMutation = usePictoMutation({
    mutationFn: async (folder_id: string) =>
      enableAITagging({ folder_ids: [folder_id] }),
    autoInvalidateTags: ['folders'],
  });

  // Apply feedback to the enable AI tagging mutation
  useMutationFeedback(enableAITaggingMutation, {
    showLoading: true,
    loadingMessage: 'Enabling AI tagging',
    showSuccess: false,
    errorTitle: 'AI Tagging Error',
    errorMessage: 'Failed to enable AI tagging. Please try again.',
  });

  // Disable AI tagging mutation
  const disableAITaggingMutation = usePictoMutation({
    mutationFn: async (folder_id: string) =>
      disableAITagging({ folder_ids: [folder_id] }),
    autoInvalidateTags: ['folders'],
  });

  // Apply feedback to the disable AI tagging mutation
  useMutationFeedback(disableAITaggingMutation, {
    showLoading: true,
    loadingMessage: 'Disabling AI tagging',
    successTitle: 'AI Tagging Disabled',
    successMessage: 'AI tagging has been disabled for the selected folder.',
    errorTitle: 'AI Tagging Error',
    errorMessage: 'Failed to disable AI tagging. Please try again.',
  });

  // Delete folder mutation
  const deleteFolderMutation = usePictoMutation({
    mutationFn: async ({
      folderId,
      keepSubfolders,
    }: {
      folderId: string;
      keepSubfolders: boolean;
    }) =>
      deleteFolders({
        folder_ids: [folderId],
        keep_subfolders: keepSubfolders,
      }),
    autoInvalidateTags: ['folders'],
    // Deleting a folder cascades to its images and faces, so clusters and memories
    // go stale. Separate calls: autoInvalidateTags is one prefix-matched key.
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['clusters'] });
      queryClient.invalidateQueries({ queryKey: MEMORIES_QUERY_KEY });
    },
  });

  // Apply feedback to the delete folder mutation
  useMutationFeedback(deleteFolderMutation, {
    showLoading: true,
    loadingMessage: 'Deleting folder',
    successTitle: 'Folder Deleted',
    successMessage:
      'The folder has been successfully removed from your library.',
    errorTitle: 'Delete Error',
    errorMessage: 'Failed to delete the folder. Please try again.',
  });

  /**
   * Toggle AI tagging for a folder
   */
  const toggleAITagging = (folder: FolderDetails) => {
    if (folder.AI_Tagging) {
      disableAITaggingMutation.mutate(folder.folder_id);
    } else {
      enableAITaggingMutation.mutate(folder.folder_id);
    }
  };

  /**
   * Delete a folder. With keepSubfolders, its subfolders stay in the library.
   * When omitted, the saved "Delete Subfolders" setting decides, so a caller
   * can't cascade by accident (e.g. over a child added since the list loaded).
   */
  const deleteFolder = (
    folderId: string,
    keepSubfolders = !getDeleteSubfoldersPreference(),
  ) => {
    deleteFolderMutation.mutate({ folderId, keepSubfolders });
  };

  return {
    // Data
    folders,
    isLoading: foldersQuery.isLoading,
    isError: foldersQuery.isError,
    refetchFolders: foldersQuery.refetch,

    // Operations
    toggleAITagging,
    deleteFolder,

    // Mutation states (for use in UI, e.g., disabling buttons)
    enableAITaggingPending: enableAITaggingMutation.isPending,
    disableAITaggingPending: disableAITaggingMutation.isPending,
    deleteFolderPending: deleteFolderMutation.isPending,
  };
};

export default useFolderOperations;
