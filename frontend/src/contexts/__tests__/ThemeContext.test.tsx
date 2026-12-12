import React from 'react';
import { act, renderHook } from '@testing-library/react';
import { ThemeProvider, useTheme } from '../ThemeContext';

type ChangeListener = () => void;

// A media query whose value the test can flip, standing in for the OS setting.
const createSystemDarkQuery = (initiallyDark: boolean) => {
  const listeners = new Set<ChangeListener>();
  const query = {
    matches: initiallyDark,
    media: '(prefers-color-scheme: dark)',
    addEventListener: jest.fn((_: string, listener: ChangeListener) =>
      listeners.add(listener),
    ),
    removeEventListener: jest.fn((_: string, listener: ChangeListener) =>
      listeners.delete(listener),
    ),
  };

  const setDark = (dark: boolean) => {
    query.matches = dark;
    listeners.forEach((listener) => listener());
  };

  return { query, listeners, setDark };
};

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <ThemeProvider>{children}</ThemeProvider>
);

describe('ThemeProvider', () => {
  const originalMatchMedia = window.matchMedia;
  const root = document.documentElement;

  const mockSystemTheme = (initiallyDark: boolean) => {
    const system = createSystemDarkQuery(initiallyDark);
    window.matchMedia = jest.fn().mockReturnValue(system.query);
    return system;
  };

  beforeEach(() => {
    localStorage.clear();
    root.classList.remove('light', 'dark');
  });

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
  });

  test('system theme applies the OS dark preference', () => {
    mockSystemTheme(true);

    renderHook(() => useTheme(), { wrapper });

    expect(root).toHaveClass('dark');
    expect(root).not.toHaveClass('light');
  });

  test('system theme follows an OS switch while open', () => {
    const system = mockSystemTheme(false);
    renderHook(() => useTheme(), { wrapper });
    expect(root).toHaveClass('light');

    act(() => system.setDark(true));
    expect(root).toHaveClass('dark');
    expect(root).not.toHaveClass('light');

    act(() => system.setDark(false));
    expect(root).toHaveClass('light');
    expect(root).not.toHaveClass('dark');
  });

  test('an explicit theme ignores OS switches', () => {
    const system = mockSystemTheme(false);
    const { result } = renderHook(() => useTheme(), { wrapper });

    act(() => result.current.setTheme('light'));
    act(() => system.setDark(true));

    expect(root).toHaveClass('light');
    expect(root).not.toHaveClass('dark');
  });

  test('stops listening when leaving system theme or unmounting', () => {
    const system = mockSystemTheme(false);
    const { result, unmount } = renderHook(() => useTheme(), { wrapper });
    expect(system.listeners.size).toBe(1);

    act(() => result.current.setTheme('dark'));
    expect(system.listeners.size).toBe(0);

    act(() => result.current.setTheme('system'));
    expect(system.listeners.size).toBe(1);

    unmount();
    expect(system.listeners.size).toBe(0);
  });
});
