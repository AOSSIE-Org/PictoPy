import { fireEvent, render, screen } from '@/test-utils';
import userEvent from '@testing-library/user-event';

import FolderManagementCard from '../FolderManagementCard';
import { Switch } from '@/components/ui/switch';
import { useDeleteSubfoldersPreference } from '@/hooks/useDeleteSubfoldersPreference';
import type { FolderDetails } from '@/types/Folder';

const mockDeleteFolder = jest.fn();
const mockDeleteFolders = jest.fn();
const mockSetAITagging = jest.fn();

const folder = (id: string, path: string, parent?: string): FolderDetails => ({
  folder_id: id,
  folder_path: path,
  parent_folder_id: parent,
  last_modified_time: 0,
  AI_Tagging: false,
  indexing_status: 'completed',
});

// /parent has two subfolders (a child and a grandchild), /solo has none.
const defaultFolders = (): FolderDetails[] => [
  folder('parent', '/parent'),
  folder('child', '/parent/child', 'parent'),
  folder('grandchild', '/parent/child/grandchild', 'child'),
  folder('solo', '/solo'),
];

let mockFolders = defaultFolders();

jest.mock('@/hooks/useFolderOperations', () => ({
  useFolderOperations: () => ({
    folders: mockFolders,
    setAITagging: mockSetAITagging,
    deleteFolder: mockDeleteFolder,
    deleteFolders: mockDeleteFolders,
    actionsPending: false,
  }),
}));
jest.mock('@/hooks/useLibraryProcessingStatus', () => ({
  useLibraryProcessingStatus: () => ({
    semanticAvailable: false,
    taggingStatus: {},
  }),
}));
jest.mock('@/components/FolderPicker/FolderPicker', () => () => null);

// Wired like the "Delete Subfolders" switch in UserPreferencesCard, through the
// real hook, so tests change the setting the way a user does in Settings.
const SettingsSwitch = () => {
  const { deleteSubfolders, setDeleteSubfolders } =
    useDeleteSubfoldersPreference();
  return (
    <Switch
      aria-label="Delete Subfolders"
      checked={deleteSubfolders}
      onCheckedChange={setDeleteSubfolders}
    />
  );
};

const renderWithSettings = () =>
  render(
    <>
      <SettingsSwitch />
      <FolderManagementCard />
    </>,
  );

const clickDelete = (
  user: ReturnType<typeof userEvent.setup>,
  path: string,
) => {
  fireEvent.contextMenu(screen.getByTitle(path), {
    clientX: 10,
    clientY: 10,
  });
  return user.click(screen.getByRole('menuitem', { name: 'Delete' }));
};

const confirmDelete = (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole('button', { name: 'Delete' }));

const deleteSelection = (
  user: ReturnType<typeof userEvent.setup>,
  paths: string[],
) => {
  fireEvent.click(screen.getByTitle(paths[0]));
  paths.slice(1).forEach((path) => {
    fireEvent.click(screen.getByTitle(path), { ctrlKey: true });
  });
  fireEvent.contextMenu(screen.getByTitle(paths[0]), {
    clientX: 10,
    clientY: 10,
  });
  return user.click(screen.getByRole('menuitem', { name: 'Delete' }));
};

beforeEach(() => {
  localStorage.clear();
  mockFolders = defaultFolders();
  mockDeleteFolder.mockClear();
  mockDeleteFolders.mockClear();
  mockSetAITagging.mockClear();
});

describe('FolderManagementCard folder deletion', () => {
  // /solo looks like a leaf in the cached list. A subfolder may have been
  // added since, so the saved setting must still decide, not a blanket cascade.
  it('applies the saved setting to a folder that looks like a leaf', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickDelete(user, '/solo');

    expect(mockDeleteFolder).toHaveBeenCalledWith('solo', true);
    expect(screen.queryByText('Delete folder')).not.toBeInTheDocument();
  });

  it('cascades a leaf-looking folder only when the setting is on', async () => {
    localStorage.setItem('pictopy:deleteSubfolders', 'true');
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickDelete(user, '/solo');

    expect(mockDeleteFolder).toHaveBeenCalledWith('solo', false);
  });

  it('asks first when the folder has subfolders', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickDelete(user, '/parent');

    expect(screen.getByText('Also delete 2 subfolders')).toBeInTheDocument();
    expect(mockDeleteFolder).not.toHaveBeenCalled();
  });

  it('counts nested subfolders, not just direct children', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    // /parent/child has a single subfolder (the grandchild); /parent has two levels.
    await clickDelete(user, '/parent/child');
    expect(screen.getByText('Also delete 1 subfolder')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    await clickDelete(user, '/parent');
    expect(screen.getByText('Also delete 2 subfolders')).toBeInTheDocument();
  });

  it('keeps subfolders by default', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickDelete(user, '/parent');
    await confirmDelete(user);

    expect(mockDeleteFolder).toHaveBeenCalledWith('parent', true);
  });

  it('deletes subfolders when the Settings default is on', async () => {
    localStorage.setItem('pictopy:deleteSubfolders', 'true');
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickDelete(user, '/parent');
    expect(screen.getByLabelText('Also delete 2 subfolders')).toBeChecked();
    await confirmDelete(user);

    expect(mockDeleteFolder).toHaveBeenCalledWith('parent', false);
  });

  it('asks for the subfolder choice before deleting several folders', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await deleteSelection(user, ['/solo', '/parent']);

    expect(screen.getByText('Delete folders')).toBeInTheDocument();
    expect(screen.getByLabelText('Also delete 2 subfolders')).not.toBeChecked();
    expect(mockDeleteFolders).not.toHaveBeenCalled();

    await confirmDelete(user);

    expect(mockDeleteFolders).toHaveBeenCalledWith(
      expect.arrayContaining(['solo', 'parent']),
      true,
    );
  });

  it('deletes the subfolders of a bulk selection when asked', async () => {
    localStorage.setItem('pictopy:deleteSubfolders', 'true');
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await deleteSelection(user, ['/solo', '/parent']);

    expect(screen.getByLabelText('Also delete 2 subfolders')).toBeChecked();
    await confirmDelete(user);

    expect(mockDeleteFolders).toHaveBeenCalledWith(
      expect.arrayContaining(['solo', 'parent']),
      false,
    );
  });

  it('applies the saved setting to a bulk selection after "Don\'t show again"', async () => {
    localStorage.setItem('pictopy:deleteSubfolders', 'true');
    localStorage.setItem('pictopy:skipFolderDeleteConfirmation', 'true');
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await deleteSelection(user, ['/solo', '/parent']);

    expect(screen.queryByText('Delete folders')).not.toBeInTheDocument();
    expect(mockDeleteFolders).toHaveBeenCalledWith(
      expect.arrayContaining(['solo', 'parent']),
      false,
    );
  });

  it('remembers the choice made in the dialog as the new default', async () => {
    const user = userEvent.setup();
    renderWithSettings();

    await clickDelete(user, '/parent');
    await user.click(screen.getByLabelText('Also delete 2 subfolders'));
    await confirmDelete(user);

    expect(mockDeleteFolder).toHaveBeenCalledWith('parent', false);
    expect(localStorage.getItem('pictopy:deleteSubfolders')).toBe('true');
    // the mounted Settings switch follows the new default
    expect(
      screen.getByRole('switch', { name: 'Delete Subfolders' }),
    ).toBeChecked();
  });

  it('cancelling deletes nothing and changes no setting', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickDelete(user, '/parent');
    await user.click(screen.getByLabelText('Also delete 2 subfolders'));
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(mockDeleteFolder).not.toHaveBeenCalled();
    expect(localStorage.getItem('pictopy:deleteSubfolders')).toBeNull();
  });

  it('skips the dialog after "Don\'t show again" and uses the default', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickDelete(user, '/parent');
    await user.click(screen.getByLabelText("Don't show again"));
    await confirmDelete(user);
    mockDeleteFolder.mockClear();

    await clickDelete(user, '/parent');

    // No dialog; the saved default (keep subfolders) is applied directly.
    expect(
      screen.queryByText('Also delete 2 subfolders'),
    ).not.toBeInTheDocument();
    expect(mockDeleteFolder).toHaveBeenCalledWith('parent', true);
  });

  it('shows the dialog again after the Settings switch is flipped', async () => {
    const user = userEvent.setup();
    renderWithSettings();

    await clickDelete(user, '/parent');
    await user.click(screen.getByLabelText("Don't show again"));
    await confirmDelete(user);
    mockDeleteFolder.mockClear();

    // the user flips "Delete Subfolders" in Settings
    await user.click(screen.getByRole('switch', { name: 'Delete Subfolders' }));
    await clickDelete(user, '/parent');

    expect(screen.getByLabelText('Also delete 2 subfolders')).toBeChecked();
    expect(mockDeleteFolder).not.toHaveBeenCalled();
  });

  it('does not grant "Don\'t show again" when the new default fails to save', async () => {
    // saved default is "delete subfolders"; only that write will fail
    localStorage.setItem('pictopy:deleteSubfolders', 'true');
    const realSetItem = Storage.prototype.setItem;
    const setItemSpy = jest
      .spyOn(Storage.prototype, 'setItem')
      .mockImplementation(function (this: Storage, key: string, value: string) {
        if (key === 'pictopy:deleteSubfolders') throw new Error('quota');
        return realSetItem.call(this, key, value);
      });
    const errorSpy = jest.spyOn(console, 'error').mockImplementation(() => {});
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickDelete(user, '/parent');
    await user.click(screen.getByLabelText('Also delete 2 subfolders')); // keep
    await user.click(screen.getByLabelText("Don't show again"));
    await confirmDelete(user);

    // this deletion still follows what was chosen in the dialog
    expect(mockDeleteFolder).toHaveBeenCalledWith('parent', true);
    mockDeleteFolder.mockClear();

    await clickDelete(user, '/parent');

    // the old "delete subfolders" default must not apply without asking
    expect(
      screen.getByLabelText('Also delete 2 subfolders'),
    ).toBeInTheDocument();
    expect(mockDeleteFolder).not.toHaveBeenCalled();
    expect(
      localStorage.getItem('pictopy:skipFolderDeleteConfirmation'),
    ).toBeNull();

    setItemSpy.mockRestore();
    errorSpy.mockRestore();
  });
});

describe('FolderManagementCard AI tagging', () => {
  const clickAITagging = (
    user: ReturnType<typeof userEvent.setup>,
    name: string,
  ) =>
    user.click(screen.getByRole('switch', { name: `AI tagging for ${name}` }));

  it('enables AI tagging for a leaf folder without a dialog', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'solo');

    expect(mockSetAITagging).toHaveBeenCalledWith(['solo'], true);
    expect(screen.queryByText('Enable AI tagging')).not.toBeInTheDocument();
  });

  it('asks before enabling a folder that has subfolders', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'parent');

    expect(screen.getByText('Enable AI tagging')).toBeInTheDocument();
    expect(screen.getByLabelText('Also enable 2 subfolders')).toBeChecked();
    expect(mockSetAITagging).not.toHaveBeenCalled();
  });

  it('enables the folder and its subfolders by default', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'parent');
    await user.click(screen.getByRole('button', { name: 'Enable' }));

    const folderIds = mockSetAITagging.mock.calls[0][0];
    expect(folderIds).toEqual(
      expect.arrayContaining(['parent', 'child', 'grandchild']),
    );
    expect(folderIds).toHaveLength(3);
    expect(mockSetAITagging).toHaveBeenCalledWith(expect.any(Array), true);
  });

  it('can enable only the selected folder', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'parent');
    await user.click(screen.getByLabelText('Also enable 2 subfolders'));
    await user.click(screen.getByRole('button', { name: 'Enable' }));

    expect(mockSetAITagging).toHaveBeenCalledWith(['parent'], true);
  });

  it('cancelling changes nothing', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'parent');
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(mockSetAITagging).not.toHaveBeenCalled();
  });

  it('asks before disabling a folder that has subfolders', async () => {
    mockFolders = mockFolders.map((f) =>
      f.folder_id === 'parent' ? { ...f, AI_Tagging: true } : f,
    );
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'parent');

    expect(screen.getByText('Disable AI tagging')).toBeInTheDocument();
    expect(screen.getByLabelText('Also disable 2 subfolders')).toBeChecked();

    await user.click(screen.getByRole('button', { name: 'Disable' }));

    const folderIds = mockSetAITagging.mock.calls[0][0];
    expect(folderIds).toEqual(
      expect.arrayContaining(['parent', 'child', 'grandchild']),
    );
    expect(mockSetAITagging).toHaveBeenCalledWith(expect.any(Array), false);
  });

  it('starts the dialog from the AI Tag Subfolders setting', async () => {
    localStorage.setItem('pictopy:aiTagSubfolders', 'false');
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'parent');

    expect(screen.getByLabelText('Also enable 2 subfolders')).not.toBeChecked();
  });

  it('skips the dialog after "Don\'t show again" and uses the saved default', async () => {
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'parent');
    await user.click(screen.getByLabelText('Also enable 2 subfolders'));
    await user.click(screen.getByLabelText("Don't show again"));
    await user.click(screen.getByRole('button', { name: 'Enable' }));

    expect(mockSetAITagging).toHaveBeenCalledWith(['parent'], true);
    expect(localStorage.getItem('pictopy:aiTagSubfolders')).toBe('false');
    mockSetAITagging.mockClear();

    await clickAITagging(user, 'parent');

    // No dialog; the saved default (only the selected folder) is applied.
    expect(screen.queryByText('Enable AI tagging')).not.toBeInTheDocument();
    expect(mockSetAITagging).toHaveBeenCalledWith(['parent'], true);
  });

  it('does not grant "Don\'t show again" when the new default fails to save', async () => {
    localStorage.setItem('pictopy:aiTagSubfolders', 'true');
    const realSetItem = Storage.prototype.setItem;
    const setItemSpy = jest
      .spyOn(Storage.prototype, 'setItem')
      .mockImplementation(function (this: Storage, key: string, value: string) {
        if (key === 'pictopy:aiTagSubfolders') throw new Error('quota');
        return realSetItem.call(this, key, value);
      });
    const errorSpy = jest.spyOn(console, 'error').mockImplementation(() => {});
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await clickAITagging(user, 'parent');
    await user.click(screen.getByLabelText('Also enable 2 subfolders')); // parent only
    await user.click(screen.getByLabelText("Don't show again"));
    await user.click(screen.getByRole('button', { name: 'Enable' }));

    // This action still follows what was chosen in the dialog.
    expect(mockSetAITagging).toHaveBeenCalledWith(['parent'], true);
    mockSetAITagging.mockClear();

    await clickAITagging(user, 'parent');

    // The old default must not apply without asking.
    expect(
      screen.getByLabelText('Also enable 2 subfolders'),
    ).toBeInTheDocument();
    expect(mockSetAITagging).not.toHaveBeenCalled();
    expect(
      localStorage.getItem('pictopy:skipFolderAITaggingConfirmation'),
    ).toBeNull();

    setItemSpy.mockRestore();
    errorSpy.mockRestore();
  });
});
