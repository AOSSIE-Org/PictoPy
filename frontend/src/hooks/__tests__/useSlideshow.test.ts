import { act, renderHook } from '@testing-library/react';
import { useSlideshow } from '../useSlideshow';

describe('useSlideshow', () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  test('keeps its interval through rerenders and uses the latest navigation handlers', () => {
    const firstNext = jest.fn();
    const latestNext = jest.fn();
    const latestLoopToStart = jest.fn();

    const { result, rerender } = renderHook(
      ({ onNextImage, onLoopToStart, currentIndex }) =>
        useSlideshow(3, onNextImage, onLoopToStart, currentIndex),
      {
        initialProps: {
          onNextImage: firstNext,
          onLoopToStart: jest.fn(),
          currentIndex: 0,
        },
      },
    );

    act(() => {
      result.current.toggleSlideshow();
    });

    act(() => {
      jest.advanceTimersByTime(1500);
    });

    rerender({
      onNextImage: latestNext,
      onLoopToStart: latestLoopToStart,
      currentIndex: 0,
    });

    act(() => {
      jest.advanceTimersByTime(1500);
    });

    expect(firstNext).not.toHaveBeenCalled();
    expect(latestNext).toHaveBeenCalledTimes(1);

    act(() => {
      jest.advanceTimersByTime(1000);
    });

    rerender({
      onNextImage: latestNext,
      onLoopToStart: latestLoopToStart,
      currentIndex: 2,
    });

    act(() => {
      jest.advanceTimersByTime(2999);
    });

    expect(latestLoopToStart).not.toHaveBeenCalled();
    expect(latestNext).toHaveBeenCalledTimes(1);

    act(() => {
      jest.advanceTimersByTime(1);
    });

    expect(latestLoopToStart).toHaveBeenCalledTimes(1);
    expect(latestNext).toHaveBeenCalledTimes(1);
  });
});
