import { render, screen, fireEvent, act } from '@testing-library/react';
import { Provider, useSelector } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { MemoryRouter } from 'react-router';
import imageReducer, {
  setImages,
  setCurrentViewIndex,
} from '@/features/imageSlice';
import { selectImages } from '@/features/imageSelectors';
import { Image } from '@/types/Media';
import { MediaView } from '../MediaView';

const mockDeleteImages = jest.fn();
jest.mock('@/hooks/useDeleteImagesAndVideos', () => ({
  useDeleteImages: () => ({ deleteImages: mockDeleteImages }),
}));
jest.mock('@/hooks/useToggleFav', () => ({
  useToggleFav: () => ({ toggleFavourite: jest.fn() }),
}));
jest.mock('@tauri-apps/plugin-opener', () => ({ revealItemInDir: jest.fn() }));
jest.mock('../ImageViewer', () => ({ ImageViewer: () => null }));
jest.mock('../MediaThumbnails', () => ({ MediaThumbnails: () => null }));
jest.mock('../MediaInfoPanel', () => ({ MediaInfoPanel: () => null }));

const images: Image[] = ['a', 'b', 'c'].map((id) => ({
  id,
  path: `/photos/${id}.jpg`,
  thumbnailPath: `/thumbnails/${id}.jpg`,
  folder_id: 'folder',
  isTagged: false,
}));

const Viewer = () => <MediaView images={useSelector(selectImages)} />;

const renderViewer = () => {
  const store = configureStore({ reducer: { images: imageReducer } });
  store.dispatch(setImages(images));
  store.dispatch(setCurrentViewIndex(0));
  render(
    <Provider store={store}>
      <MemoryRouter>
        <Viewer />
      </MemoryRouter>
    </Provider>,
  );
  return store;
};

const click = (name: string) =>
  fireEvent.click(screen.getByRole('button', { name }));

// The viewer's trash button stays mounted, so the dialog's is the last one.
const confirmDelete = async () => {
  const buttons = screen.getAllByRole('button', {
    name: 'Delete',
    hidden: true,
  });
  await act(async () => {
    fireEvent.click(buttons[buttons.length - 1]);
  });
};

const advanceSlideshow = () =>
  act(() => {
    jest.advanceTimersByTime(3000);
  });

describe('MediaView delete dialog', () => {
  beforeEach(() => {
    jest.useFakeTimers();
    localStorage.clear();
    mockDeleteImages.mockClear();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  test('pauses the slideshow and resumes it after deleting', async () => {
    const store = renderViewer();
    click('Toggle Slideshow');
    click('Delete');

    advanceSlideshow();
    expect(store.getState().images.currentViewIndex).toBe(0);

    await confirmDelete();
    expect(mockDeleteImages).toHaveBeenCalledWith({
      imageIds: ['a'],
      deleteFromDevice: false,
    });

    advanceSlideshow();
    expect(store.getState().images.currentViewIndex).toBe(1);
  });

  test('resumes the slideshow after cancelling', () => {
    const store = renderViewer();
    click('Toggle Slideshow');
    click('Delete');
    click('Cancel');

    advanceSlideshow();

    expect(store.getState().images.currentViewIndex).toBe(1);
    expect(mockDeleteImages).not.toHaveBeenCalled();
  });

  test('ignores arrow keys while open', async () => {
    const store = renderViewer();
    click('Delete');

    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'ArrowRight' });
    expect(store.getState().images.currentViewIndex).toBe(0);

    await confirmDelete();
    expect(mockDeleteImages).toHaveBeenCalledWith({
      imageIds: ['a'],
      deleteFromDevice: false,
    });
  });

  test('deletes the chosen photo even if the viewer moves', async () => {
    const store = renderViewer();
    click('Delete');

    act(() => {
      store.dispatch(setCurrentViewIndex(2));
    });
    await confirmDelete();

    expect(mockDeleteImages).toHaveBeenCalledWith({
      imageIds: ['a'],
      deleteFromDevice: false,
    });
  });

  test('closes only the dialog on Escape', () => {
    const store = renderViewer();
    click('Delete');

    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(store.getState().images.currentViewIndex).toBe(0);
  });
});
