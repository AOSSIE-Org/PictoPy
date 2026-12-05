import React, { useEffect, useState } from 'react';
import { Folder } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';

import FolderPicker from '@/components/FolderPicker/FolderPicker';
import { AITaggingFolderDialog } from '@/components/Dialog/AITaggingFolderDialog';
import { DeleteFolderDialog } from '@/components/Dialog/DeleteFolderDialog';
import {
  getDeleteSubfoldersPreference,
  setDeleteSubfoldersPreference,
  getSkipFolderDeleteConfirmationPreference,
  setSkipFolderDeleteConfirmationPreference,
} from '@/hooks/useDeleteSubfoldersPreference';

import {
  getAITagSubfoldersPreference,
  getSkipFolderAITaggingConfirmationPreference,
  setAITagSubfoldersPreference,
  setSkipFolderAITaggingConfirmationPreference,
} from '@/hooks/useAITagSubfoldersPreference';
import { useFolderOperations } from '@/hooks/useFolderOperations';
import { useLibraryProcessingStatus } from '@/hooks/useLibraryProcessingStatus';
import {
  FolderDetails,
  collectSubfolderIds,
  countSubfolders,
} from '@/types/Folder';

import FolderTree from './FolderTree';
import SettingsCard from './SettingsCard';

// Component for managing folder operations in settings
const FolderManagementCard: React.FC = () => {
  const queryClient = useQueryClient();
  const { folders, setAITagging, deleteFolder, deleteFolders, actionsPending } =
    useFolderOperations();
  const { taggingStatus } = useLibraryProcessingStatus();
  const [folderToDelete, setFolderToDelete] = useState<FolderDetails | null>(
    null,
  );
  const [folderAITagging, setFolderAITagging] = useState<{
    folder: FolderDetails;
    enabled: boolean;
  } | null>(null);

  // Force data refresh when window regains focus or visibility
  useEffect(() => {
    const handleFocus = () => {
      // Invalidating targeted queries forces the folder hooks to fetch fresh
      // data instantly without invalidating the entire app cache
      queryClient.invalidateQueries({ queryKey: ['models', 'status'] });
      queryClient.invalidateQueries({ queryKey: ['folders'] });
    };
    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        handleFocus();
      }
    };
    window.addEventListener('focus', handleFocus);
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => {
      window.removeEventListener('focus', handleFocus);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [queryClient]);

  // Ask only when the list shows subfolders and the user hasn't opted out of
  // the dialog. Otherwise the saved "Delete Subfolders" setting decides, also
  // for a folder the cached list shows as a leaf: a subfolder may have been
  // added since the list loaded, and it must not be cascaded away against the
  // setting.
  const handleDeleteClick = (folderIds: string[]) => {
    // Several folders: FolderTree already asked for confirmation, so delete
    // them under the saved "Delete Subfolders" setting.
    if (folderIds.length !== 1) {
      deleteFolders(folderIds, !getDeleteSubfoldersPreference());
      return;
    }

    // One folder: show the subfolder dialog only if it has subfolders and the
    // user hasn't opted out.
    const folder = folders.find((f) => f.folder_id === folderIds[0]);
    const hasSubfolders = folder
      ? countSubfolders(folders, folder.folder_id) > 0
      : false;

    if (
      folder &&
      hasSubfolders &&
      !getSkipFolderDeleteConfirmationPreference()
    ) {
      setFolderToDelete(folder);
    } else {
      deleteFolder(folderIds[0], !getDeleteSubfoldersPreference());
    }
  };

  const handleSetAITagging = (folderIds: string[], enabled: boolean) => {
    // Several folders: no per-folder subfolder context, so change just those.
    if (folderIds.length !== 1) {
      setAITagging(folderIds, enabled);
      return;
    }

    const folder = folders.find((f) => f.folder_id === folderIds[0]);
    const subfolderIds = folder
      ? collectSubfolderIds(folders, folder.folder_id)
      : [];
    if (!folder || subfolderIds.length === 0) {
      setAITagging(folderIds, enabled);
      return;
    }

    // "Don't show again" applies the saved default without asking.
    if (getSkipFolderAITaggingConfirmationPreference()) {
      const includeSubfolders = getAITagSubfoldersPreference();
      setAITagging(
        includeSubfolders
          ? [folder.folder_id, ...subfolderIds]
          : [folder.folder_id],
        enabled,
      );
      return;
    }

    setFolderAITagging({ folder, enabled });
  };

  const handleConfirmAITagging = (
    includeSubfolders: boolean,
    dontShowAgain: boolean,
  ) => {
    if (!folderAITagging) {
      return;
    }
    const { folder, enabled } = folderAITagging;
    // What was chosen in the dialog becomes the default for next time.
    const defaultSaved = setAITagSubfoldersPreference(includeSubfolders);
    // Grant the skip only if that default was saved; otherwise the old default
    // would silently apply next time.
    if (dontShowAgain && defaultSaved) {
      setSkipFolderAITaggingConfirmationPreference(true);
    }
    const folderIds = includeSubfolders
      ? [folder.folder_id, ...collectSubfolderIds(folders, folder.folder_id)]
      : [folder.folder_id];
    setAITagging(folderIds, enabled);
  };

  const handleConfirmDelete = (
    folder: FolderDetails,
    deleteSubfolders: boolean,
    dontShowAgain: boolean,
  ) => {
    // What was chosen in the dialog becomes the default for next time.
    const defaultSaved = setDeleteSubfoldersPreference(deleteSubfolders);
    // "Don't show again" lets later deletions run under the saved default, so
    // grant it only if that default is the one chosen here. If the write failed
    // the old default would silently apply to folders with subfolders.
    if (dontShowAgain && defaultSaved) {
      setSkipFolderDeleteConfirmationPreference(true);
    }
    // Fire-and-forget on purpose, like the photo-delete dialog: the hook owns
    // the loading and error UI (useMutationFeedback), so the dialog doesn't
    // need the promise and closes right away. This deletion uses the choice
    // made in the dialog, whether or not it could be saved as the default.
    deleteFolder(folder.folder_id, !deleteSubfolders);
  };

  return (
    <SettingsCard
      icon={Folder}
      iconClassName="h-10 w-10"
      title="Folder Management"
      description="Configure your photo library folders and AI settings"
      action={<FolderPicker />}
    >
      {folders.length > 0 ? (
        <FolderTree
          folders={folders}
          onDelete={handleDeleteClick}
          onSetAITagging={handleSetAITagging}
          actionsPending={actionsPending}
          taggingStatus={taggingStatus}
        />
      ) : (
        <div className="py-8 text-center">
          <Folder className="mx-auto mb-3 h-12 w-12 text-gray-400" />
          <h3 className="text-foreground mb-1 text-lg font-medium">
            No folders configured
          </h3>
          <p className="text-muted-foreground text-sm">
            Add your first photo library folder to get started
          </p>
        </div>
      )}

      {folderAITagging && (
        <AITaggingFolderDialog
          open
          onOpenChange={(open) => !open && setFolderAITagging(null)}
          folderPath={folderAITagging.folder.folder_path}
          subfolderCount={countSubfolders(
            folders,
            folderAITagging.folder.folder_id,
          )}
          enabled={folderAITagging.enabled}
          defaultIncludeSubfolders={getAITagSubfoldersPreference()}
          onConfirm={handleConfirmAITagging}
        />
      )}

      {folderToDelete && (
        <DeleteFolderDialog
          open
          onOpenChange={(open) => !open && setFolderToDelete(null)}
          folderPath={folderToDelete.folder_path}
          subfolderCount={countSubfolders(folders, folderToDelete.folder_id)}
          defaultDeleteSubfolders={getDeleteSubfoldersPreference()}
          onConfirm={(deleteSubfolders, dontShowAgain) =>
            handleConfirmDelete(folderToDelete, deleteSubfolders, dontShowAgain)
          }
        />
      )}
    </SettingsCard>
  );
};

export default FolderManagementCard;
