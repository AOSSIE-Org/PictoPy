import type { FolderDetails } from '@/types/Folder';

export interface FolderTreeNode {
  folder: FolderDetails;
  totalFiles: number;
  children: FolderTreeNode[];
}

export interface FolderTreeRow {
  node: FolderTreeNode;
  depth: number;
}

const normalizePath = (path: string) =>
  path.replace(/\\/g, '/').replace(/\/+$/, '');

const isWindowsPath = (path: string) =>
  /^[a-zA-Z]:[\\/]/.test(path) || path.startsWith('\\\\');

// Windows paths are case-insensitive; POSIX paths may be case-sensitive, so
// collapsing their case would merge distinct folders and drop one of them.
const pathKey = (path: string) =>
  isWindowsPath(path) ? normalizePath(path).toLowerCase() : normalizePath(path);

// Keep the leading empty segment so joining an ancestor rebuilds an absolute
// POSIX path ('/Photos') instead of a relative one ('Photos').
const pathSegments = (path: string) => normalizePath(path).split('/');

// Maps each registered folder to the nearest registered ancestor folder id,
// skipping unregistered levels in between. Both the tree and the subfolder
// actions use this so they never disagree about what is nested where.
export const buildFolderParentMap = (
  folders: FolderDetails[],
): Map<string, string> => {
  const foldersByPath = new Map<string, FolderDetails>();
  for (const folder of folders) {
    foldersByPath.set(pathKey(folder.folder_path), folder);
  }

  const parentIds = new Map<string, string>();
  // Iterate the folders, not the path map: equivalent paths still represent
  // separate registered IDs that each need a parent.
  for (const folder of folders) {
    const segments = pathSegments(folder.folder_path);
    // A rebuilt ancestor has lost the drive or UNC prefix marker
    // `isWindowsPath` searches for, so take the case rule from the full path.
    const windows = isWindowsPath(folder.folder_path);

    for (let length = segments.length - 1; length > 0; length -= 1) {
      const ancestorKey = segments.slice(0, length).join('/');
      const ancestor = foldersByPath.get(
        windows ? ancestorKey.toLowerCase() : ancestorKey,
      );
      if (ancestor) {
        parentIds.set(folder.folder_id, ancestor.folder_id);
        break;
      }
    }
  }
  return parentIds;
};

export const buildFolderTree = (folders: FolderDetails[]): FolderTreeNode[] => {
  // One node per registered folder ID. Path keys only decide nesting; keying
  // nodes by path would drop a folder whose path normalizes like another's.
  const nodesById = new Map<string, FolderTreeNode>();
  for (const folder of folders) {
    nodesById.set(folder.folder_id, {
      folder,
      totalFiles: (folder.image_count ?? 0) + (folder.video_count ?? 0),
      children: [],
    });
  }

  const parentIds = buildFolderParentMap(folders);
  const roots: FolderTreeNode[] = [];
  for (const node of nodesById.values()) {
    const parent = nodesById.get(parentIds.get(node.folder.folder_id) ?? '');
    if (parent) {
      parent.children.push(node);
    } else {
      roots.push(node);
    }
  }

  const sortByPath = (list: FolderTreeNode[]): FolderTreeNode[] =>
    list
      .map((node) => ({ ...node, children: sortByPath(node.children) }))
      .sort((a, b) =>
        a.folder.folder_path.localeCompare(b.folder.folder_path, undefined, {
          numeric: true,
        }),
      );

  return sortByPath(roots);
};

export const flattenFolderTree = (
  nodes: FolderTreeNode[],
  collapsed: ReadonlySet<string>,
): FolderTreeRow[] => {
  const rows: FolderTreeRow[] = [];

  const walk = (list: FolderTreeNode[], depth: number) => {
    for (const node of list) {
      rows.push({ node, depth });
      if (!collapsed.has(node.folder.folder_id)) {
        walk(node.children, depth + 1);
      }
    }
  };

  walk(nodes, 0);
  return rows;
};
