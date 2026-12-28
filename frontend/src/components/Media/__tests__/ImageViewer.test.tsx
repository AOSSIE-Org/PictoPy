import { fireEvent, render, screen } from '@testing-library/react';
import { ImageViewer } from '../ImageViewer';
import { PLACEHOLDER_IMAGE_SRC } from '@/utils/imageFallback';

jest.mock('@tauri-apps/api/core', () => ({
  convertFileSrc: (path: string) => path,
}));

const ORIGINAL = '/media/drive/photo.jpg';
const THUMBNAIL = '/home/user/thumbnails/photo.jpg';

const renderViewer = (
  props: Partial<{ imagePath: string; thumbnailPath: string }> = {},
) =>
  render(
    <ImageViewer
      imagePath={ORIGINAL}
      thumbnailPath={THUMBNAIL}
      alt="test image"
      rotation={0}
      {...props}
    />,
  );

const getImage = () => screen.getByAltText('test image') as HTMLImageElement;

describe('ImageViewer missing originals', () => {
  test('shows the original when it loads', () => {
    renderViewer();

    expect(getImage()).toHaveAttribute('src', ORIGINAL);
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  test('falls back to the thumbnail and explains why', () => {
    renderViewer();

    fireEvent.error(getImage());

    expect(getImage()).toHaveAttribute('src', THUMBNAIL);
    expect(screen.getByRole('status')).toHaveTextContent(
      /original file isn't available/i,
    );
  });

  test('falls back to the placeholder when the thumbnail fails too', () => {
    renderViewer();

    fireEvent.error(getImage());
    fireEvent.error(getImage());

    expect(getImage().src).toContain(PLACEHOLDER_IMAGE_SRC);
  });

  test('goes straight to the placeholder without a thumbnail', () => {
    renderViewer({ thumbnailPath: '' });

    fireEvent.error(getImage());

    expect(getImage().src).toContain(PLACEHOLDER_IMAGE_SRC);
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  test('tries the original again after switching images', () => {
    const { rerender } = renderViewer();
    fireEvent.error(getImage());

    rerender(
      <ImageViewer
        imagePath="/media/drive/next.jpg"
        thumbnailPath="/home/user/thumbnails/next.jpg"
        alt="test image"
        rotation={0}
      />,
    );

    expect(getImage()).toHaveAttribute('src', '/media/drive/next.jpg');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});
