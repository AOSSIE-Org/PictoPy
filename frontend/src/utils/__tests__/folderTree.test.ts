import { FolderDetails } from '@/types/Folder';
import {
  buildFolderTree,
  flattenFolderTree,
  FolderTreeNode,
} from '@/utils/folderTree';

const folder = (
  folder_id: string,
  folder_path: string,
  counts: Pick<FolderDetails, 'image_count' | 'video_count'> = {},
): FolderDetails => ({
  folder_id,
  folder_path,
  last_modified_time: 0,
  AI_Tagging: false,
  ...counts,
});

const pathsInTree = (nodes: FolderTreeNode[]): string[] =>
  nodes.flatMap((node) => [
    node.folder.folder_path,
    ...pathsInTree(node.children),
  ]);

describe('buildFolderTree', () => {
  it('nests folders under their registered parent and sorts siblings', () => {
    const tree = buildFolderTree([
      folder('photos', 'C:\\Photos'),
      folder('2024', 'C:\\Photos\\2024'),
      folder('archive', 'C:\\Photos\\Archive'),
    ]);

    expect(tree).toHaveLength(1);
    expect(tree[0].folder.folder_id).toBe('photos');
    expect(pathsInTree(tree)).toEqual([
      'C:\\Photos',
      'C:\\Photos\\2024',
      'C:\\Photos\\Archive',
    ]);
  });

  it('counts only the files directly in each folder', () => {
    const tree = buildFolderTree([
      folder('photos', 'C:\\Photos', { image_count: 2, video_count: 1 }),
      folder('2024', 'C:\\Photos\\2024', { image_count: 3 }),
      folder('archive', 'C:\\Photos\\Archive', { video_count: 4 }),
    ]);

    expect(tree[0].totalFiles).toBe(3);
    expect(
      tree[0].children.map((node) => [node.folder.folder_id, node.totalFiles]),
    ).toEqual([
      ['2024', 3],
      ['archive', 4],
    ]);
  });

  it('skips unregistered levels between two registered folders', () => {
    const tree = buildFolderTree([
      folder('photos', 'C:\\Photos'),
      folder('trip', 'C:\\Photos\\2024\\Trip'),
    ]);

    expect(tree).toHaveLength(1);
    expect(tree[0].children).toHaveLength(1);
    expect(tree[0].children[0].folder.folder_id).toBe('trip');
  });

  it('keeps folders from unrelated locations as separate roots', () => {
    const tree = buildFolderTree([
      folder('photos', 'C:\\Photos'),
      folder('media', 'D:\\Media'),
    ]);

    expect(pathsInTree(tree)).toEqual(['C:\\Photos', 'D:\\Media']);
  });

  it('keeps every Windows folder ID when paths differ only by separator or case', () => {
    const tree = buildFolderTree([
      folder('first', 'C:\\Photos'),
      folder('second', 'c:/photos'),
      folder('child', 'C:\\Photos\\2024'),
    ]);

    // Both registrations survive; the child nests under only one of them.
    expect(pathsInTree(tree).sort()).toEqual([
      'C:\\Photos',
      'C:\\Photos\\2024',
      'c:/photos',
    ]);
    const parents = tree.filter((node) => node.children.length > 0);
    expect(parents).toHaveLength(1);
    expect(parents[0].children[0].folder.folder_id).toBe('child');
  });

  it('nests POSIX folders under their registered parent', () => {
    const tree = buildFolderTree([
      folder('photos', '/tmp/Photos'),
      folder('trip', '/tmp/Photos/Trip'),
      folder('deep', '/tmp/Photos/2024/Trip'),
    ]);

    expect(tree).toHaveLength(1);
    expect(tree[0].folder.folder_id).toBe('photos');
    expect(
      tree[0].children.map((node) => node.folder.folder_id).sort(),
    ).toEqual(['deep', 'trip']);
  });

  it('nests UNC folders under their registered parent regardless of case', () => {
    const tree = buildFolderTree([
      folder('photos', '\\\\Server\\Share\\Photos'),
      folder('trip', '\\\\server\\share\\photos\\Trip'),
    ]);

    expect(tree).toHaveLength(1);
    expect(tree[0].folder.folder_id).toBe('photos');
    expect(tree[0].children.map((node) => node.folder.folder_id)).toEqual([
      'trip',
    ]);
  });

  it('keeps case-distinct POSIX paths as separate nodes', () => {
    const tree = buildFolderTree([
      folder('upper', '/Photos'),
      folder('lower', '/photos'),
      folder('child', '/Photos/2024'),
    ]);

    expect(tree.map((node) => node.folder.folder_id).sort()).toEqual([
      'lower',
      'upper',
    ]);
    const upper = tree.find((node) => node.folder.folder_id === 'upper');
    const lower = tree.find((node) => node.folder.folder_id === 'lower');
    expect(upper?.children.map((node) => node.folder.folder_id)).toEqual([
      'child',
    ]);
    expect(lower?.children).toHaveLength(0);
    expect(pathsInTree(tree).sort()).toEqual([
      '/Photos',
      '/Photos/2024',
      '/photos',
    ]);
  });
});

describe('flattenFolderTree', () => {
  const tree = buildFolderTree([
    folder('photos', 'C:\\Photos'),
    folder('2024', 'C:\\Photos\\2024'),
    folder('trip', 'C:\\Photos\\2024\\Trip'),
  ]);

  it('emits every row with its depth when nothing is collapsed', () => {
    const rows = flattenFolderTree(tree, new Set());

    expect(rows.map((row) => [row.node.folder.folder_id, row.depth])).toEqual([
      ['photos', 0],
      ['2024', 1],
      ['trip', 2],
    ]);
  });

  it('hides the children of a collapsed folder', () => {
    const rows = flattenFolderTree(tree, new Set(['2024']));

    expect(rows.map((row) => row.node.folder.folder_id)).toEqual([
      'photos',
      '2024',
    ]);
  });

  it('hides the children of a collapsed POSIX or UNC folder', () => {
    const posixTree = buildFolderTree([
      folder('photos', '/tmp/Photos'),
      folder('trip', '/tmp/Photos/Trip'),
    ]);
    const uncTree = buildFolderTree([
      folder('share', '\\\\Server\\Share'),
      folder('photos', '\\\\Server\\Share\\Photos'),
    ]);

    expect(
      flattenFolderTree(posixTree, new Set(['photos'])).map(
        (row) => row.node.folder.folder_id,
      ),
    ).toEqual(['photos']);
    expect(
      flattenFolderTree(uncTree, new Set(['share'])).map(
        (row) => row.node.folder.folder_id,
      ),
    ).toEqual(['share']);
  });
});
