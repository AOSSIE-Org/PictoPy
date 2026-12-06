import { fireEvent, render, screen, within } from '@/test-utils';

import { FolderDetails } from '@/types/Folder';
import { FolderTaggingInfo } from '@/types/FolderStatus';
import FolderTree from '../FolderTree';

const folder = (
  folder_id: string,
  folder_path: string,
  overrides: Partial<FolderDetails> = {},
): FolderDetails => ({
  folder_id,
  folder_path,
  last_modified_time: 0,
  AI_Tagging: false,
  indexing_status: 'completed',
  ...overrides,
});

const taggingInfo = (
  folder_id: string,
  tagging_percentage: number,
): FolderTaggingInfo => ({
  folder_id,
  folder_path: `/${folder_id}`,
  tagging_percentage,
  embedding_percentage: 0,
  total_images: 10,
  tagged_images: 0,
  embedded_images: 0,
  total_videos: 0,
  tagged_videos: 0,
  embedded_videos: 0,
  ai_tagging: true,
});

const folders = [
  folder('photos', 'C:\\Photos', { image_count: 2, video_count: 1 }),
  folder('2024', 'C:\\Photos\\2024', { image_count: 3 }),
  folder('archive', 'C:\\Photos\\Archive'),
];

const renderTree = (
  props: Partial<React.ComponentProps<typeof FolderTree>> = {},
) => {
  const onDelete = jest.fn();
  const onSetAITagging = jest.fn();
  render(
    <FolderTree
      folders={folders}
      onDelete={onDelete}
      onSetAITagging={onSetAITagging}
      actionsPending={false}
      {...props}
    />,
  );
  return { onDelete, onSetAITagging };
};

const rowFor = (name: string) =>
  screen.getByText(name).closest('[role="treeitem"]') as HTMLElement;

describe('FolderTree', () => {
  it('shows folder names with the full path as the hover title', () => {
    renderTree();

    expect(rowFor('Photos')).toHaveAttribute('title', 'C:\\Photos');
    expect(rowFor('2024')).toHaveAttribute('title', 'C:\\Photos\\2024');
    expect(rowFor('Archive')).toHaveAttribute('title', 'C:\\Photos\\Archive');
    expect(rowFor('Photos')).toHaveAttribute('aria-level', '1');
    expect(rowFor('2024')).toHaveAttribute('aria-level', '2');
  });

  it('indents folders nested more than one level deep', () => {
    renderTree({
      folders: [
        folder('photos', 'C:\\Photos'),
        folder('2024', 'C:\\Photos\\2024'),
        folder('trip', 'C:\\Photos\\2024\\Trip'),
      ],
    });

    expect(rowFor('Trip')).toHaveAttribute('aria-level', '3');
    expect(rowFor('Trip')).toHaveStyle({ paddingLeft: '44px' });
  });

  it('shows only the files directly in each folder', () => {
    renderTree();

    expect(within(rowFor('Photos')).getByText('3')).toBeInTheDocument();
    expect(within(rowFor('2024')).getByText('3')).toBeInTheDocument();
    expect(within(rowFor('Archive')).getByText('0')).toBeInTheDocument();
  });

  it('labels the columns above the tree', () => {
    renderTree();

    expect(screen.getByText('NAME')).toBeInTheDocument();
    expect(screen.getByText('FILES')).toBeInTheDocument();
    expect(screen.getByText('AI TAGGING')).toBeInTheDocument();
  });

  it('shows the full path under top-level folders only', () => {
    renderTree();

    const rootRow = rowFor('Photos');
    expect(within(rootRow).getByText('C:\\Photos')).toBeInTheDocument();
    expect(rootRow.querySelector('img')).toHaveClass('h-6', 'w-6');

    const childRow = rowFor('2024');
    expect(
      within(childRow).queryByText('C:\\Photos\\2024'),
    ).not.toBeInTheDocument();
    expect(childRow.querySelector('img')).toHaveClass('h-5', 'w-5');
  });

  it('collapses and expands a folder from a row click', () => {
    renderTree();
    const parentRow = rowFor('Photos');

    expect(parentRow).toHaveAttribute('aria-expanded', 'true');

    fireEvent.click(parentRow);

    expect(
      screen.getByText('2024').closest('[aria-hidden="true"]'),
    ).not.toBeNull();
    expect(parentRow).toHaveAttribute('aria-expanded', 'false');

    fireEvent.click(parentRow);

    expect(screen.getByText('2024').closest('[aria-hidden="true"]')).toBeNull();
    expect(parentRow).toHaveAttribute('aria-expanded', 'true');
  });

  it('replaces, extends, and toggles the selection', () => {
    renderTree();

    fireEvent.click(rowFor('2024'));
    expect(rowFor('2024')).toHaveAttribute('aria-selected', 'true');

    fireEvent.click(rowFor('Archive'), { ctrlKey: true });
    expect(rowFor('2024')).toHaveAttribute('aria-selected', 'true');
    expect(rowFor('Archive')).toHaveAttribute('aria-selected', 'true');

    fireEvent.click(rowFor('Archive'), { ctrlKey: true });
    expect(rowFor('Archive')).toHaveAttribute('aria-selected', 'false');
  });

  it('selects a range with shift click', () => {
    renderTree();

    fireEvent.click(rowFor('2024'));
    fireEvent.click(rowFor('Archive'), { shiftKey: true });

    expect(rowFor('2024')).toHaveAttribute('aria-selected', 'true');
    expect(rowFor('Archive')).toHaveAttribute('aria-selected', 'true');
  });

  it('clears the selection when clicking outside the table', () => {
    renderTree();

    fireEvent.click(rowFor('2024'));
    expect(rowFor('2024')).toHaveAttribute('aria-selected', 'true');

    fireEvent.pointerDown(document.body);

    expect(rowFor('2024')).toHaveAttribute('aria-selected', 'false');
  });

  it('fills every selected row and borders only the current one', () => {
    renderTree();

    fireEvent.click(rowFor('2024'));
    expect(rowFor('2024')).toHaveClass('bg-ring/15', 'border-ring');

    fireEvent.click(rowFor('Archive'), { ctrlKey: true });

    expect(rowFor('2024')).toHaveClass('bg-ring/15');
    expect(rowFor('2024')).not.toHaveClass('border-ring');
    expect(rowFor('Archive')).toHaveClass('bg-ring/15', 'border-ring');
  });

  it('deletes a single folder from the context menu without a dialog', () => {
    const { onDelete } = renderTree();

    fireEvent.contextMenu(rowFor('2024'), {
      clientX: 10,
      clientY: 10,
    });
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));

    expect(onDelete).toHaveBeenCalledWith(['2024']);
    expect(
      screen.queryByRole('menuitem', { name: /AI tagging/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText('Delete folders?')).not.toBeInTheDocument();
  });

  it('passes a multi-folder selection to the delete handler', () => {
    const { onDelete } = renderTree();

    fireEvent.click(rowFor('2024'));
    fireEvent.click(rowFor('Archive'), { shiftKey: true });
    fireEvent.contextMenu(rowFor('Archive'), {
      clientX: 10,
      clientY: 10,
    });
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));

    expect(onDelete).toHaveBeenCalledWith(
      expect.arrayContaining(['2024', 'archive']),
    );
    expect(onDelete.mock.calls[0][0]).toHaveLength(2);
    expect(screen.queryByText('Delete folders?')).not.toBeInTheDocument();
  });

  it('focuses the context menu, navigates it, and restores focus to the row', () => {
    renderTree();

    const row = rowFor('2024');
    row.focus();
    fireEvent.contextMenu(row, { clientX: 10, clientY: 10 });

    const deleteItem = screen.getByRole('menuitem', { name: 'Delete' });
    expect(deleteItem).toHaveFocus();

    fireEvent.keyDown(window, { key: 'ArrowDown' });
    expect(deleteItem).toHaveFocus();

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(row).toHaveFocus();
  });

  it('toggles AI tagging from the row switch without selecting the row', () => {
    const { onSetAITagging } = renderTree();

    const row = rowFor('2024');
    fireEvent.click(within(row).getByRole('switch'));

    expect(onSetAITagging).toHaveBeenCalledWith(['2024'], true);
    expect(row).toHaveAttribute('aria-selected', 'false');
  });

  it('shows the processing loader, percentage, and progress bar without an elapsed timer', () => {
    renderTree({
      folders: [
        folder('photos', 'C:\\Photos', {
          AI_Tagging: true,
          taggingCompleted: false,
        }),
      ],
      taggingStatus: {
        photos: taggingInfo('photos', 24.6),
      },
    });

    const row = rowFor('Photos');
    const label = within(row).getByText('Processing');
    expect(within(row).getByText('25%')).toBeInTheDocument();
    const progress = within(row).getByRole('progressbar');

    expect(label).toBeInTheDocument();
    expect(progress).toBeInTheDocument();
    expect(
      progress.querySelector('[data-slot="progress-indicator"]'),
    ).toHaveStyle({ transform: 'translateX(-75%)' });
    expect(
      label.compareDocumentPosition(progress) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(within(row).queryByText(/\d+\.\ds/)).not.toBeInTheDocument();
    expect(within(row).queryByText('Enabled')).not.toBeInTheDocument();
  });

  it('shows Indexing without a progress bar while indexing is pending', () => {
    renderTree({
      folders: [
        folder('photos', 'C:\\Photos', {
          indexing_status: 'not_started',
          AI_Tagging: true,
          taggingCompleted: false,
        }),
      ],
    });

    const row = rowFor('Photos');
    const spinner = within(row).getAllByRole('status')[0];
    expect(spinner.textContent).not.toMatch(/Processing|\d+\.\d/);
    expect(within(row).queryByText('0')).not.toBeInTheDocument();
    expect(within(row).getByText('Indexing')).toBeInTheDocument();
    expect(within(row).queryByText(/Processing/)).not.toBeInTheDocument();
    expect(within(row).queryByRole('progressbar')).not.toBeInTheDocument();
    expect(within(row).queryByText(/\d+\.\ds/)).not.toBeInTheDocument();
    // The toggle stays visible but disabled until indexing resolves, so it
    // cannot be switched on before any images exist.
    expect(within(row).getByRole('switch')).toBeDisabled();
    expect(within(row).queryByText('Enabled')).not.toBeInTheDocument();
  });

  it('shows interrupted indexing separately from tagging state', () => {
    renderTree({
      folders: [
        folder('photos', 'C:\\Photos', {
          indexing_status: 'interrupted',
          AI_Tagging: true,
          taggingCompleted: false,
        }),
        folder('2024', 'C:\\Photos\\2024', {
          indexing_status: 'interrupted',
          AI_Tagging: true,
          taggingCompleted: true,
        }),
      ],
      taggingStatus: {
        photos: taggingInfo('photos', 60),
      },
    });

    const photosRow = rowFor('Photos');
    expect(within(photosRow).queryByText('Indexing')).not.toBeInTheDocument();
    expect(within(photosRow).queryByText('Processing')).not.toBeInTheDocument();
    expect(
      within(photosRow).getByText('Indexing was interrupted - sync to finish.'),
    ).toBeInTheDocument();

    const childRow = rowFor('2024');
    expect(
      within(childRow).getByText('Indexing was interrupted - sync to finish.'),
    ).toBeInTheDocument();
    expect(within(childRow).queryByText('Enabled')).not.toBeInTheDocument();
  });

  it('disables the row switch while AI tagging is running', () => {
    renderTree({
      folders: [
        folder('photos', 'C:\\Photos', {
          AI_Tagging: true,
          taggingCompleted: false,
        }),
      ],
    });

    expect(within(rowFor('Photos')).getByRole('switch')).toBeDisabled();
  });

  it('shows Enabled to the right of a visible switch once AI tagging completes', () => {
    renderTree({
      folders: [
        folder('photos', 'C:\\Photos', {
          AI_Tagging: true,
          taggingCompleted: true,
        }),
      ],
    });

    const row = rowFor('Photos');
    const toggle = within(row).getByRole('switch');
    const pill = within(row).getByText('Enabled');

    expect(toggle).toBeEnabled();
    expect(toggle).not.toHaveClass('opacity-0', 'pointer-events-none');
    expect(
      toggle.compareDocumentPosition(pill) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(screen.queryByText(/Processing/)).not.toBeInTheDocument();
  });

  it('shows Enabled when the completion flag is missing', () => {
    renderTree({
      folders: [folder('photos', 'C:\\Photos', { AI_Tagging: true })],
    });

    expect(screen.getByText('Enabled')).toBeInTheDocument();
    expect(screen.queryByText(/Processing/)).not.toBeInTheDocument();
  });

  it('shows neither status when AI tagging is off', () => {
    renderTree();

    expect(screen.queryByText(/Processing/)).not.toBeInTheDocument();
    expect(screen.queryByText('Enabled')).not.toBeInTheDocument();
  });

  it('keeps the switch visible and disabled while AI tagging is running', () => {
    renderTree({
      folders: [
        folder('photos', 'C:\\Photos', {
          AI_Tagging: true,
          taggingCompleted: false,
        }),
      ],
    });

    const row = rowFor('Photos');
    const toggle = within(row).getByRole('switch');
    const label = within(row).getByText('Processing');
    const loaderWrapper = label.closest('span')?.parentElement;

    expect(toggle).toBeDisabled();
    expect(toggle).not.toHaveClass('opacity-0', 'pointer-events-none');
    expect(loaderWrapper).not.toHaveClass('group-hover/row:opacity-0');
  });

  it('keeps disabled switches visible during pending actions', () => {
    renderTree({
      actionsPending: true,
      folders: [
        folder('photos', 'C:\\Photos', {
          AI_Tagging: true,
          taggingCompleted: true,
        }),
      ],
    });

    const toggle = within(rowFor('Photos')).getByRole('switch');
    expect(toggle).toBeDisabled();
    expect(toggle).not.toHaveClass('opacity-0', 'pointer-events-none');
  });

  it('shows processing only on the folder still tagging, not other enabled folders', () => {
    renderTree({
      folders: [
        folder('photos', 'C:\\Photos', {
          AI_Tagging: true,
          taggingCompleted: true,
        }),
        folder('2024', 'C:\\Photos\\2024', {
          AI_Tagging: true,
          taggingCompleted: false,
        }),
        folder('archive', 'C:\\Photos\\Archive', {
          AI_Tagging: false,
        }),
      ],
      taggingStatus: {
        '2024': taggingInfo('2024', 40),
      },
    });

    expect(within(rowFor('Photos')).getByText('Enabled')).toBeInTheDocument();
    expect(
      within(rowFor('Photos')).queryByText(/Processing/),
    ).not.toBeInTheDocument();

    expect(within(rowFor('2024')).getByText('Processing')).toBeInTheDocument();

    expect(within(rowFor('2024')).getByText('40%')).toBeInTheDocument();

    expect(
      within(rowFor('2024')).queryByText('Enabled'),
    ).not.toBeInTheDocument();

    expect(
      within(rowFor('Archive')).queryByText(/Processing/),
    ).not.toBeInTheDocument();
    expect(
      within(rowFor('Archive')).queryByText('Enabled'),
    ).not.toBeInTheDocument();
  });
});
