import {
  FolderDetails,
  hasPendingFolderWork,
  isIndexingPending,
} from '@/types/Folder';

const folder = (overrides: Partial<FolderDetails> = {}): FolderDetails => ({
  folder_id: 'folder',
  folder_path: '/folder',
  last_modified_time: 0,
  AI_Tagging: false,
  ...overrides,
});

describe('isIndexingPending', () => {
  it.each(['not_started', 'in_progress'] as const)(
    'treats %s as work in flight',
    (status) => {
      expect(isIndexingPending(status)).toBe(true);
    },
  );

  it('treats a finished walk as settled', () => {
    expect(isIndexingPending('completed')).toBe(false);
  });

  it('treats an interrupted walk as settled', () => {
    // A previous session died mid-walk. Nothing is running, so a spinner here
    // would wait on a walk nobody is going to start.
    expect(isIndexingPending('interrupted')).toBe(false);
  });

  it('treats a missing status as pending, as the old check did', () => {
    expect(isIndexingPending(undefined)).toBe(true);
  });
});

describe('hasPendingFolderWork', () => {
  it('polls a newly added folder while indexing, even with AI tagging off', () => {
    expect(
      hasPendingFolderWork([
        folder({ indexing_status: 'in_progress', AI_Tagging: false }),
      ]),
    ).toBe(true);
  });

  it('stops when indexing is finished and AI tagging is idle', () => {
    expect(
      hasPendingFolderWork([
        folder({
          indexing_status: 'completed',
          AI_Tagging: false,
          taggingCompleted: false,
        }),
      ]),
    ).toBe(false);
  });

  it('keeps polling while an AI-tagged folder is still tagging', () => {
    expect(
      hasPendingFolderWork([
        folder({
          indexing_status: 'completed',
          AI_Tagging: true,
          taggingCompleted: false,
        }),
      ]),
    ).toBe(true);
  });
});
