import { FolderDetails } from '@/types/Folder';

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

export const buildFolderTree = (folders: FolderDetails[]): FolderTreeNode[] => {
  const nodesByPath = new Map<string, FolderTreeNode>();
  for (const folder of folders) {
    nodesByPath.set(pathKey(folder.folder_path), {
      folder,
      totalFiles: (folder.image_count ?? 0) + (folder.video_count ?? 0),
      children: [],
    });
  }

  const roots: FolderTreeNode[] = [];
  for (const node of nodesByPath.values()) {
    const nodePath = node.folder.folder_path;
    const segments = pathSegments(nodePath);
    // A rebuilt ancestor has lost the drive or UNC prefix marker
    // `isWindowsPath` searches for, so take the case rule from the full path.
    const windows = isWindowsPath(nodePath);
    let parent: FolderTreeNode | undefined;

    // Only registered folders are shown, so nest under the nearest registered
    // ancestor and skip unregistered levels in between.
    for (let length = segments.length - 1; length > 0; length -= 1) {
      const ancestorKey = segments.slice(0, length).join('/');
      parent = nodesByPath.get(
        windows ? ancestorKey.toLowerCase() : ancestorKey,
      );
      if (parent) {
        break;
      }
    }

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
