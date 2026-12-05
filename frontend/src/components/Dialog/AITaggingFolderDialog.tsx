import React, { useState } from 'react';
import { ConfirmDialog } from '@/components/Dialog/ConfirmDialog';

export interface AITaggingFolderDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  folderPath: string;
  subfolderCount: number;
  /** true enables AI tagging, false disables it. */
  enabled: boolean;
  /** includeSubfolders=false leaves the subfolders' AI tagging unchanged. */
  onConfirm: (includeSubfolders: boolean) => void | Promise<void>;
}

const folderName = (path: string) =>
  path.split(/[\\/]/).filter(Boolean).pop() ?? path;

/** Asks whether AI tagging should change for a folder's subfolders too. */
export const AITaggingFolderDialog: React.FC<AITaggingFolderDialogProps> = ({
  open,
  onOpenChange,
  folderPath,
  subfolderCount,
  enabled,
  onConfirm,
}) => {
  const [includeSubfolders, setIncludeSubfolders] = useState(true);
  const name = folderName(folderPath);
  const plural = subfolderCount === 1 ? 'subfolder' : 'subfolders';
  const action = enabled ? 'enable' : 'disable';

  const handleOpenChange = (next: boolean) => {
    if (!next) {
      setIncludeSubfolders(true);
    }
    onOpenChange(next);
  };

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={handleOpenChange}
      title={enabled ? 'Enable AI tagging' : 'Disable AI tagging'}
      description={
        enabled
          ? `Turn on AI tagging for "${name}"? PictoPy will analyze the photos and videos in this folder.`
          : `Turn off AI tagging for "${name}"? Photos and videos already tagged keep their tags.`
      }
      confirmLabel={enabled ? 'Enable' : 'Disable'}
      destructive={false}
      onConfirm={() => onConfirm(includeSubfolders)}
      checkboxLabel={`Also ${action} ${subfolderCount} ${plural}`}
      checkboxChecked={includeSubfolders}
      onCheckboxChange={setIncludeSubfolders}
      checkboxHint={
        enabled
          ? includeSubfolders
            ? `The ${subfolderCount} ${plural} and their photos and videos will be analyzed too.`
            : `Only "${name}" will be analyzed.`
          : includeSubfolders
            ? `AI tagging will be turned off for the ${subfolderCount} ${plural} too.`
            : `The ${plural} keep their current AI tagging setting.`
      }
    />
  );
};

export default AITaggingFolderDialog;
