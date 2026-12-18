import type { SyntheticEvent } from 'react';
import {
  createImageErrorHandler,
  handlePlaceholderImageError,
  PLACEHOLDER_IMAGE_SRC,
} from '../imageFallback';

const createImageErrorFixture = (initialSrc: string) => {
  const img = document.createElement('img');
  img.setAttribute('src', initialSrc);
  img.onerror = jest.fn();

  const event = {
    currentTarget: img,
  } as SyntheticEvent<HTMLImageElement>;

  return { img, event };
};

describe('imageFallback', () => {
  describe('PLACEHOLDER_IMAGE_SRC', () => {
    test('exports the default placeholder path', () => {
      expect(PLACEHOLDER_IMAGE_SRC).toBe('/photo.png');
    });
  });

  describe('createImageErrorHandler', () => {
    test('swaps image source to default placeholder and clears onerror', () => {
      const handler = createImageErrorHandler();
      const { img, event } = createImageErrorFixture('broken-image.jpg');

      handler(event);

      expect(img.getAttribute('src')).toBe(PLACEHOLDER_IMAGE_SRC);
      expect(img.onerror).toBeNull();
    });

    test('swaps image source to custom fallback when provided', () => {
      const customFallback = '/placeholder-album.svg';
      const handler = createImageErrorHandler(customFallback);
      const { img, event } = createImageErrorFixture('missing-album.jpg');

      handler(event);

      expect(img.getAttribute('src')).toBe(customFallback);
      expect(img.onerror).toBeNull();
    });

    test('detaches onerror to prevent infinite loop on broken fallback', () => {
      const handler = createImageErrorHandler('/photo.png');
      const { img, event } = createImageErrorFixture('initial-broken.jpg');

      handler(event);

      expect(img.onerror).toBeNull();
    });
  });

  describe('handlePlaceholderImageError', () => {
    test('is a stable handler instance that uses the default placeholder', () => {
      const { img, event } = createImageErrorFixture('failed-thumbnail.jpg');

      handlePlaceholderImageError(event);

      expect(img.getAttribute('src')).toBe(PLACEHOLDER_IMAGE_SRC);
      expect(img.onerror).toBeNull();
    });
  });
});
