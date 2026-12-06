import React, { useState } from 'react';
import { ConfirmDialog } from '@/components/Dialog/ConfirmDialog';

export interface DeleteFolderDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** One folder for a single delete, several for a bulk delete. */
  folderPaths: string[];
  subfolderCount: number;
  /** Starting state of the "Also delete subfolders" checkbox. */
  defaultDeleteSubfolders?: boolean;
  /** deleteSubfolders=false means only the listed folders go; subfolders stay. */
  onConfirm: (
    deleteSubfolders: boolean,
    dontShowAgain: boolean,
  ) => void | Promise<void>;
}

const folderName = (path: string) =>
  path.split(/[\\/]/).filter(Boolean).pop() ?? path;

/** Asks whether a folder's subfolders should go with it or stay in the library. */
export const DeleteFolderDialog: React.FC<DeleteFolderDialogProps> = ({
  open,
  onOpenChange,
  folderPaths,
  subfolderCount,
  defaultDeleteSubfolders = false,
  onConfirm,
}) => {
  // Starts from the Settings default (off = keep subfolders, the safer choice).
  const [deleteSubfolders, setDeleteSubfolders] = useState(
    defaultDeleteSubfolders,
  );
  const [dontShowAgain, setDontShowAgain] = useState(false);
  const plural = subfolderCount === 1 ? 'subfolder' : 'subfolders';
  const isBulk = folderPaths.length !== 1;
  const subject = isBulk
    ? `${folderPaths.length} folders`
    : `"${folderName(folderPaths[0] ?? '')}"`;

  const handleOpenChange = (next: boolean) => {
    if (!next) {
      setDeleteSubfolders(defaultDeleteSubfolders);
      setDontShowAgain(false);
    }
    onOpenChange(next);
  };

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={handleOpenChange}
      title={isBulk ? 'Delete folders' : 'Delete folder'}
      description={`Remove ${subject} and ${isBulk ? 'their' : 'its'} photos and videos from PictoPy. Files on your computer are not touched.`}
      confirmLabel="Delete"
      onConfirm={() => onConfirm(deleteSubfolders, dontShowAgain)}
      checkboxLabel={
        subfolderCount > 0
          ? `Also delete ${subfolderCount} ${plural}`
          : undefined
      }
      checkboxChecked={deleteSubfolders}
      onCheckboxChange={setDeleteSubfolders}
      checkboxHint={
        deleteSubfolders
          ? `The ${subfolderCount} ${plural} and all their photos and videos will be removed from PictoPy too.`
          : `The ${plural} stay in your library with their photos and videos.`
      }
      checkboxHintDestructive={deleteSubfolders}
      dontShowAgainChecked={dontShowAgain}
      onDontShowAgainChange={subfolderCount > 0 ? setDontShowAgain : undefined}
    />
  );
};

export default DeleteFolderDialog;
