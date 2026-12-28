import { useCallback, useSyncExternalStore } from 'react';

const DOCK_MAGNIFICATION_KEY = 'pictopy:dockMagnification';
// Lets Face Collections pick up a change made on the Settings page.
const CHANGE_EVENT = 'pictopy:dockMagnification-changed';

/**
 * Whether Face Collections enlarges faces under the pointer. Off is the
 * default, and a storage failure also counts as "off".
 */
export const getDockMagnificationPreference = (): boolean => {
  try {
    return localStorage.getItem(DOCK_MAGNIFICATION_KEY) === 'true';
  } catch (err) {
    console.error('Failed to read "Dock Magnification" preference', err);
    return false;
  }
};

/** Returns true if the write succeeded. */
export const setDockMagnificationPreference = (value: boolean): boolean => {
  try {
    localStorage.setItem(DOCK_MAGNIFICATION_KEY, String(value));
    window.dispatchEvent(new Event(CHANGE_EVENT));
    return true;
  } catch (err) {
    console.error('Failed to save "Dock Magnification" preference', err);
    return false;
  }
};

const subscribe = (onChange: () => void) => {
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => window.removeEventListener(CHANGE_EVENT, onChange);
};

/** Value + setter for the Settings switch and Face Collections. */
export const useDockMagnificationPreference = () => {
  // Read from storage, so readers only ever see what was actually saved.
  const dockMagnification = useSyncExternalStore(
    subscribe,
    getDockMagnificationPreference,
  );

  const setDockMagnification = useCallback((value: boolean) => {
    setDockMagnificationPreference(value);
  }, []);

  return { dockMagnification, setDockMagnification };
};

export default useDockMagnificationPreference;
