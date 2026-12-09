import { act, renderHook } from '@testing-library/react';

import {
  getDockMagnificationPreference,
  setDockMagnificationPreference,
  useDockMagnificationPreference,
} from '../useDockMagnificationPreference';

beforeEach(() => localStorage.clear());

describe('dock magnification preference', () => {
  it('defaults to off', () => {
    expect(getDockMagnificationPreference()).toBe(false);
  });

  it('round-trips the value', () => {
    expect(setDockMagnificationPreference(true)).toBe(true);
    expect(getDockMagnificationPreference()).toBe(true);
  });

  it('treats a storage failure as "off"', () => {
    jest.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied');
    });
    jest.spyOn(console, 'error').mockImplementation(() => {});

    expect(getDockMagnificationPreference()).toBe(false);

    jest.restoreAllMocks();
  });
});

describe('useDockMagnificationPreference', () => {
  it('reads the stored value and saves changes', () => {
    localStorage.setItem('pictopy:dockMagnification', 'true');
    const { result } = renderHook(() => useDockMagnificationPreference());
    expect(result.current.dockMagnification).toBe(true);

    act(() => result.current.setDockMagnification(false));

    expect(result.current.dockMagnification).toBe(false);
    expect(getDockMagnificationPreference()).toBe(false);
  });

  it('follows a change saved elsewhere, e.g. from Settings', () => {
    const { result } = renderHook(() => useDockMagnificationPreference());
    expect(result.current.dockMagnification).toBe(false);

    act(() => {
      setDockMagnificationPreference(true);
    });

    expect(result.current.dockMagnification).toBe(true);
  });
});
