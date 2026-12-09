import { FolderDetails, collectSubfolderIds, countSubfolders } from '../Folder';

const folder = (id: string, path = `/${id}`): FolderDetails => ({
  folder_id: id,
  folder_path: path,
  last_modified_time: 0,
  AI_Tagging: false,
});

describe('countSubfolders', () => {
  const folders = [
    folder('root', '/root'),
    folder('a', '/root/a'),
    folder('b', '/root/a/b'),
    folder('c', '/root/a/c'),
    folder('other', '/other'),
  ];

  test('counts every level below the folder', () => {
    expect(countSubfolders(folders, 'root')).toBe(3);
    expect(countSubfolders(folders, 'a')).toBe(2);
  });

  test('is zero for a leaf or an unknown id', () => {
    expect(countSubfolders(folders, 'b')).toBe(0);
    expect(countSubfolders(folders, 'other')).toBe(0);
    expect(countSubfolders(folders, 'missing')).toBe(0);
  });
});

describe('collectSubfolderIds', () => {
  const folders = [
    folder('root', '/root'),
    folder('a', '/root/a'),
    folder('b', '/root/a/b'),
    folder('c', '/root/a/c'),
    folder('other', '/other'),
  ];

  test('returns every nested folder id', () => {
    expect(collectSubfolderIds(folders, 'root')).toEqual(
      expect.arrayContaining(['a', 'b', 'c']),
    );
    expect(collectSubfolderIds(folders, 'root')).toHaveLength(3);
    expect(collectSubfolderIds(folders, 'a')).toEqual(
      expect.arrayContaining(['b', 'c']),
    );
  });

  test('returns nothing for a leaf or an unknown id', () => {
    expect(collectSubfolderIds(folders, 'b')).toEqual([]);
    expect(collectSubfolderIds(folders, 'other')).toEqual([]);
    expect(collectSubfolderIds(folders, 'missing')).toEqual([]);
  });

  test('includes folders under unregistered intermediate levels', () => {
    const sparse = [
      folder('photos', '/photos'),
      folder('trip', '/photos/2024/trip'),
    ];

    expect(collectSubfolderIds(sparse, 'photos')).toEqual(['trip']);
    expect(countSubfolders(sparse, 'photos')).toBe(1);
  });
});
