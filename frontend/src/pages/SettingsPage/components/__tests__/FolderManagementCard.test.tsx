import { render, screen } from '@/test-utils';
import userEvent from '@testing-library/user-event';

import FolderManagementCard from '../FolderManagementCard';
import { Switch } from '@/components/ui/switch';
import { useDeleteSubfoldersPreference } from '@/hooks/useDeleteSubfoldersPreference';
import type { FolderDetails } from '@/types/Folder';

const mockDeleteFolder = jest.fn();
const mockRefetchFolders = jest.fn();

const folder = (id: string, parent?: string): FolderDetails => ({
  folder_id: id,
  folder_path: `/${id}`,
  parent_folder_id: parent,
  last_modified_time: 0,
  AI_Tagging: false,
});

// /parent has two subfolders (a child and a grandchild), /solo has none.
const mockFolders = [
  folder('parent'),
  folder('child', 'parent'),
  folder('grandchild', 'child'),
  folder('solo'),
];

// Mutated per test so the folder-load error state can be exercised without
// a second mock module; defaults match the happy-path tests below.
let mockFolderOperations = {
  folders: mockFolders,
  isError: false,
  refetchFolders: mockRefetchFolders,
  toggleAITagging: jest.fn(),
  deleteFolder: mockDeleteFolder,
  enableAITaggingPending: false,
  disableAITaggingPending: false,
  deleteFolderPending: false,
};

jest.mock('@/hooks/useFolderOperations', () => ({
  useFolderOperations: () => mockFolderOperations,
}));
jest.mock('@/hooks/useLibraryProcessingStatus', () => ({
  useLibraryProcessingStatus: () => ({ semanticAvailable: false }),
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

const clickDelete = (user: ReturnType<typeof userEvent.setup>, path: string) =>
  user.click(screen.getByRole('button', { name: `Delete folder ${path}` }));

const confirmDelete = (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole('button', { name: 'Delete' }));

beforeEach(() => {
  localStorage.clear();
  mockDeleteFolder.mockClear();
  mockRefetchFolders.mockClear();
  mockFolderOperations = {
    folders: mockFolders,
    isError: false,
    refetchFolders: mockRefetchFolders,
    toggleAITagging: jest.fn(),
    deleteFolder: mockDeleteFolder,
    enableAITaggingPending: false,
    disableAITaggingPending: false,
    deleteFolderPending: false,
  };
});

describe('FolderManagementCard folder load error', () => {
  it('renders a retry button when the folder list fails to load', () => {
    mockFolderOperations = {
      ...mockFolderOperations,
      folders: [],
      isError: true,
    };
    render(<FolderManagementCard />);

    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
    expect(screen.queryByText('/parent')).not.toBeInTheDocument();
  });

  it('calls refetch when the retry button is clicked', async () => {
    mockFolderOperations = {
      ...mockFolderOperations,
      folders: [],
      isError: true,
    };
    const user = userEvent.setup();
    render(<FolderManagementCard />);

    await user.click(screen.getByRole('button', { name: /retry/i }));

    expect(mockRefetchFolders).toHaveBeenCalledTimes(1);
  });

  it('does not show the error state once folders have loaded', () => {
    mockFolderOperations = { ...mockFolderOperations, isError: false };
    render(<FolderManagementCard />);

    expect(
      screen.queryByRole('button', { name: /retry/i }),
    ).not.toBeInTheDocument();
  });

  it('keeps showing the cached list on a later error rather than the error state', () => {
    // folders already loaded once; a later poll failing should not blank the list.
    mockFolderOperations = {
      ...mockFolderOperations,
      folders: mockFolders,
      isError: true,
    };
    render(<FolderManagementCard />);

    expect(screen.getByText('/parent')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /retry/i }),
    ).not.toBeInTheDocument();
  });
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

    // /child has a single subfolder (the grandchild); /parent has two levels.
    await clickDelete(user, '/child');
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
