export interface FolderDetails {
  folder_id: string;
  folder_path: string;
  parent_folder_id?: string;
  last_modified_time: number;
  AI_Tagging: boolean;
  taggingCompleted?: boolean;
  image_count?: number;
  video_count?: number;
  indexing_status?: IndexingStatus;
}

export type IndexingStatus =
  | 'not_started'
  | 'in_progress'
  | 'completed'
  | 'interrupted';

// 'interrupted' is stopped, not in flight, or the card spins on a walk nobody
// will run. Unknown reads as pending, matching the old "anything but completed".
export const isIndexingPending = (status?: IndexingStatus): boolean =>
  status !== 'completed' && status !== 'interrupted';

/** Whether any folder still has background work that changes its counts or flags. */
export const hasPendingFolderWork = (folders: FolderDetails[]): boolean =>
  folders.some(
    (folder) =>
      isIndexingPending(folder.indexing_status) ||
      (folder.AI_Tagging && folder.taggingCompleted === false),
  );

/** IDs of every folder nested anywhere below `folderId`. */
export const collectSubfolderIds = (
  folders: FolderDetails[],
  folderId: string,
): string[] => {
  const children = new Map<string, string[]>();
  for (const f of folders) {
    if (!f.parent_folder_id) continue;
    const siblings = children.get(f.parent_folder_id);
    if (siblings) siblings.push(f.folder_id);
    else children.set(f.parent_folder_id, [f.folder_id]);
  }

  // Seeded with the selected folder so a parent cycle (A -> B -> A) ends
  // instead of looping, and the folder never counts as its own subfolder.
  const visited = new Set<string>([folderId]);
  const stack = [...(children.get(folderId) ?? [])];
  const ids: string[] = [];
  while (stack.length) {
    const id = stack.pop() as string;
    if (visited.has(id)) continue;
    visited.add(id);
    ids.push(id);
    stack.push(...(children.get(id) ?? []));
  }
  return ids;
};

/** Number of folders nested anywhere below `folderId`. */
export const countSubfolders = (
  folders: FolderDetails[],
  folderId: string,
): number => collectSubfolderIds(folders, folderId).length;

export interface GetAllFoldersData {
  folders: FolderDetails[];
  total_count: number;
}
