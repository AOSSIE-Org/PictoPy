import { useCallback, useSyncExternalStore } from 'react';

const AI_TAG_SUBFOLDERS_KEY = 'pictopy:aiTagSubfolders';
const SKIP_FOLDER_AI_TAGGING_CONFIRM_KEY =
  'pictopy:skipFolderAITaggingConfirmation';
// Lets every mounted switch re-read after a change made elsewhere on the page
// (e.g. the AI-tagging dialog saving a new default).
const CHANGE_EVENT = 'pictopy:aiTagSubfolders-changed';

/**
 * Whether changing AI tagging for a folder should also change its subfolders
 * by default. Read straight from storage so callers get a fresh value right
 * before an action. On is the default, and a storage failure also counts as
 * "on" to match that default.
 */
export const getAITagSubfoldersPreference = (): boolean => {
  try {
    return localStorage.getItem(AI_TAG_SUBFOLDERS_KEY) !== 'false';
  } catch (err) {
    console.error('Failed to read "AI Tag Subfolders" preference', err);
    return true;
  }
};

/** Returns true if the write succeeded. */
export const setAITagSubfoldersPreference = (value: boolean): boolean => {
  try {
    localStorage.setItem(AI_TAG_SUBFOLDERS_KEY, String(value));
    window.dispatchEvent(new Event(CHANGE_EVENT));
    return true;
  } catch (err) {
    console.error('Failed to save "AI Tag Subfolders" preference', err);
    return false;
  }
};

/**
 * Whether the AI-tagging dialog is skipped ("Don't show again"). Like the
 * folder-delete one, the skip is anchored to the "AI Tag Subfolders" value it
 * was granted under: if that default changes, the anchor stops matching and
 * the dialog comes back rather than applying a default the user never
 * confirmed. A read failure means "show the dialog".
 */
export const getSkipFolderAITaggingConfirmationPreference = (): boolean => {
  try {
    const anchor = localStorage.getItem(SKIP_FOLDER_AI_TAGGING_CONFIRM_KEY);
    // Read the default failure-aware: the getter's "on" fallback must not confirm a skip.
    const defaultValue =
      localStorage.getItem(AI_TAG_SUBFOLDERS_KEY) !== 'false';
    return anchor !== null && anchor === String(defaultValue);
  } catch (err) {
    console.error('Failed to read AI-tagging confirmation preference', err);
    return false;
  }
};

/** Grants (true, anchored to the current default) or revokes (false) the skip. */
export const setSkipFolderAITaggingConfirmationPreference = (
  value: boolean,
): boolean => {
  try {
    if (value) {
      localStorage.setItem(
        SKIP_FOLDER_AI_TAGGING_CONFIRM_KEY,
        String(getAITagSubfoldersPreference()),
      );
    } else {
      localStorage.removeItem(SKIP_FOLDER_AI_TAGGING_CONFIRM_KEY);
    }
    return true;
  } catch (err) {
    console.error('Failed to save AI-tagging confirmation preference', err);
    return false;
  }
};

const subscribe = (onChange: () => void) => {
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => window.removeEventListener(CHANGE_EVENT, onChange);
};

/** Value + setter for the Settings switch; changing it brings the dialog back. */
export const useAITagSubfoldersPreference = () => {
  // Read from storage, so the switch only ever shows what was actually saved.
  const aiTagSubfolders = useSyncExternalStore(
    subscribe,
    getAITagSubfoldersPreference,
  );

  const setAITagSubfolders = useCallback((value: boolean) => {
    if (!setAITagSubfoldersPreference(value)) return;
    setSkipFolderAITaggingConfirmationPreference(false);
  }, []);

  return { aiTagSubfolders, setAITagSubfolders };
};

export default useAITagSubfoldersPreference;
