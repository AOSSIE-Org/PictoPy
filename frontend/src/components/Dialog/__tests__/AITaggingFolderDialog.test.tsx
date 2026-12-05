import { render, screen, fireEvent, act } from '@testing-library/react';
import { AITaggingFolderDialog } from '../AITaggingFolderDialog';

const renderDialog = (
  props: Partial<React.ComponentProps<typeof AITaggingFolderDialog>> = {},
) =>
  render(
    <AITaggingFolderDialog
      open
      onOpenChange={jest.fn()}
      folderPath="/home/user/Photos"
      subfolderCount={3}
      enabled
      onConfirm={jest.fn()}
      {...props}
    />,
  );

describe('AITaggingFolderDialog', () => {
  test('names the folder and offers to enable the subfolders', () => {
    renderDialog();

    expect(screen.getByText(/"Photos"/)).toBeInTheDocument();
    expect(screen.getByText('Also enable 3 subfolders')).toBeInTheDocument();
    expect(screen.getByLabelText('Also enable 3 subfolders')).toBeChecked();
  });

  test('handles Windows paths and a single subfolder', () => {
    renderDialog({
      folderPath: 'C:\\Users\\me\\Pictures',
      subfolderCount: 1,
    });

    expect(screen.getByText(/"Pictures"/)).toBeInTheDocument();
    expect(screen.getByText('Also enable 1 subfolder')).toBeInTheDocument();
  });

  test('confirms with subfolders by default', async () => {
    const onConfirm = jest.fn();
    renderDialog({ onConfirm });

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Enable' }));
    });

    expect(onConfirm).toHaveBeenCalledWith(true, false);
  });

  test('can keep the change to the selected folder only', async () => {
    const onConfirm = jest.fn();
    renderDialog({ onConfirm });

    fireEvent.click(screen.getByLabelText('Also enable 3 subfolders'));
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Enable' }));
    });

    expect(onConfirm).toHaveBeenCalledWith(false, false);
  });

  test('starts from the saved default', () => {
    renderDialog({ defaultIncludeSubfolders: false });

    expect(screen.getByLabelText('Also enable 3 subfolders')).not.toBeChecked();
  });

  test('reports "Don\'t show again" when confirmed', async () => {
    const onConfirm = jest.fn();
    renderDialog({ onConfirm });

    fireEvent.click(screen.getByLabelText("Don't show again"));
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Enable' }));
    });

    expect(onConfirm).toHaveBeenCalledWith(true, true);
  });

  test('asks the same question when disabling', async () => {
    const onConfirm = jest.fn();
    renderDialog({ enabled: false, onConfirm });

    expect(screen.getByText('Disable AI tagging')).toBeInTheDocument();
    expect(screen.getByText('Also disable 3 subfolders')).toBeInTheDocument();
    expect(screen.getByLabelText('Also disable 3 subfolders')).toBeChecked();

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Disable' }));
    });

    expect(onConfirm).toHaveBeenCalledWith(true, false);
  });

  test('cancel does not confirm', () => {
    const onConfirm = jest.fn();
    const onOpenChange = jest.fn();
    renderDialog({ onConfirm, onOpenChange });

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(onConfirm).not.toHaveBeenCalled();
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
