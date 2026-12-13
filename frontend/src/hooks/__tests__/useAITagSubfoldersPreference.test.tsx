import { act, renderHook } from '@testing-library/react';

import {
  getAITagSubfoldersPreference,
  setAITagSubfoldersPreference,
  getSkipFolderAITaggingConfirmationPreference,
  setSkipFolderAITaggingConfirmationPreference,
  useAITagSubfoldersPreference,
} from '../useAITagSubfoldersPreference';

beforeEach(() => localStorage.clear());

describe('AI tag subfolders preference', () => {
  it('defaults to tagging subfolders', () => {
    expect(getAITagSubfoldersPreference()).toBe(true);
    expect(getSkipFolderAITaggingConfirmationPreference()).toBe(false);
  });

  it('round-trips the value', () => {
    expect(setAITagSubfoldersPreference(false)).toBe(true);
    expect(getAITagSubfoldersPreference()).toBe(false);
  });

  it('treats a storage failure as "tag subfolders"', () => {
    const spy = jest
      .spyOn(Storage.prototype, 'getItem')
      .mockImplementation(() => {
        throw new Error('denied');
      });
    jest.spyOn(console, 'error').mockImplementation(() => {});

    expect(getAITagSubfoldersPreference()).toBe(true);
    expect(getSkipFolderAITaggingConfirmationPreference()).toBe(false);

    spy.mockRestore();
    jest.restoreAllMocks();
  });
});

describe('skip AI-tagging confirmation', () => {
  it('is granted for the current default', () => {
    setSkipFolderAITaggingConfirmationPreference(true);
    expect(getSkipFolderAITaggingConfirmationPreference()).toBe(true);
  });

  it('lapses when the default changes afterwards', () => {
    setSkipFolderAITaggingConfirmationPreference(true);
    setAITagSubfoldersPreference(false);
    expect(getSkipFolderAITaggingConfirmationPreference()).toBe(false);
  });

  it('does not confirm the skip when the default read fails', () => {
    localStorage.setItem('pictopy:skipFolderAITaggingConfirmation', 'true');
    const spy = jest
      .spyOn(Storage.prototype, 'getItem')
      .mockImplementation((key) => {
        if (key === 'pictopy:skipFolderAITaggingConfirmation') return 'true';
        throw new Error('denied');
      });
    jest.spyOn(console, 'error').mockImplementation(() => {});

    expect(getSkipFolderAITaggingConfirmationPreference()).toBe(false);

    spy.mockRestore();
    jest.restoreAllMocks();
  });

  it('can be revoked', () => {
    setSkipFolderAITaggingConfirmationPreference(true);
    setSkipFolderAITaggingConfirmationPreference(false);
    expect(getSkipFolderAITaggingConfirmationPreference()).toBe(false);
  });
});

describe('useAITagSubfoldersPreference', () => {
  it('reads the stored value and saves changes', () => {
    localStorage.setItem('pictopy:aiTagSubfolders', 'false');
    const { result } = renderHook(() => useAITagSubfoldersPreference());
    expect(result.current.aiTagSubfolders).toBe(false);

    act(() => result.current.setAITagSubfolders(true));

    expect(result.current.aiTagSubfolders).toBe(true);
    expect(getAITagSubfoldersPreference()).toBe(true);
  });

  it('brings the confirmation dialog back when toggled', () => {
    setSkipFolderAITaggingConfirmationPreference(true);
    const { result } = renderHook(() => useAITagSubfoldersPreference());

    act(() => result.current.setAITagSubfolders(false));

    expect(getSkipFolderAITaggingConfirmationPreference()).toBe(false);
  });

  it('follows a change saved elsewhere, e.g. from the dialog', () => {
    const { result } = renderHook(() => useAITagSubfoldersPreference());
    expect(result.current.aiTagSubfolders).toBe(true);

    act(() => {
      setAITagSubfoldersPreference(false);
    });

    expect(result.current.aiTagSubfolders).toBe(false);
  });

  it('does not show a value that failed to save', () => {
    const { result } = renderHook(() => useAITagSubfoldersPreference());
    const spy = jest
      .spyOn(Storage.prototype, 'setItem')
      .mockImplementation(() => {
        throw new Error('full');
      });
    jest.spyOn(console, 'error').mockImplementation(() => {});

    act(() => result.current.setAITagSubfolders(false));

    expect(result.current.aiTagSubfolders).toBe(true);
    spy.mockRestore();
    jest.restoreAllMocks();
  });
});
