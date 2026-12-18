import { useCallback, useState } from 'react';

const SIDEBAR_OPEN_KEY = 'pictopy:sidebarOpen';

const readSidebarOpen = (): boolean => {
  try {
    return localStorage.getItem(SIDEBAR_OPEN_KEY) !== 'false';
  } catch (err) {
    console.error('Failed to read sidebar state', err);
    return true;
  }
};

/** Whether the main sidebar is expanded, kept across app restarts. */
export const useSidebarOpen = (): [boolean, (open: boolean) => void] => {
  const [open, setOpen] = useState(readSidebarOpen);

  const saveOpen = useCallback((value: boolean) => {
    setOpen(value);
    try {
      localStorage.setItem(SIDEBAR_OPEN_KEY, String(value));
    } catch (err) {
      console.error('Failed to save sidebar state', err);
    }
  }, []);

  return [open, saveOpen];
};
