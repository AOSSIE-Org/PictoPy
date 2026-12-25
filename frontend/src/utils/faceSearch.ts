import { ROUTES } from '@/constants/routes';

// Face search reuses the text search results page, in its own "face" mode.
export const FACE_SEARCH_MODE = 'face';
// The backend rejects a search with more faces than this
// (FACE_SEARCH_MAX_SELECTED_FACES in backend/app/config/settings.py).
export const MAX_SELECTED_FACES = 5;

export const skippedFacesText = (count: number): string =>
  count === 1
    ? '1 more face was too small or blurry to use.'
    : `${count} more faces were too small or blurry to use.`;

export const FACE_SEARCH_PATH = `/${ROUTES.SEARCH}?mode=${FACE_SEARCH_MODE}`;

export const isFaceSearchLocation = (location: {
  pathname: string;
  search: string;
}): boolean =>
  location.pathname === `/${ROUTES.SEARCH}` &&
  new URLSearchParams(location.search).get('mode') === FACE_SEARCH_MODE;
