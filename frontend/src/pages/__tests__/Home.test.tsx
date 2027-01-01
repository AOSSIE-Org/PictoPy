import userEvent from '@testing-library/user-event';
import { act, render, screen } from '@/test-utils';
import {
  createReceiveSession,
  fetchAllImages,
  stopReceiveSession,
} from '@/api/api-functions';
import { Home } from '@/pages/Home/Home';
import { Image } from '@/types/Media';
import { ReceiveSession } from '@/types/Receive';

jest.mock('@/api/api-functions', () => ({
  createReceiveSession: jest.fn(),
  fetchAllImages: jest.fn(),
  stopReceiveSession: jest.fn(),
}));

const mockImages = jest.mocked(fetchAllImages);

const image: Image = {
  id: '1',
  path: '/pictures/IMG_1.jpg',
  thumbnailPath: '/thumbnails/IMG_1.jpg',
  folder_id: '1',
  isTagged: false,
};

const session: ReceiveSession = {
  id: 's1',
  state: 'waiting_for_phone',
  expires_at: '2026-12-31T10:00:00+00:00',
  is_paused: false,
  code: '4821',
  urls: [
    {
      interface: 'Wi-Fi',
      ip: '192.168.1.5',
      url: 'http://192.168.1.5:52130/r/#tok',
    },
  ],
  device_name: null,
  file_count: null,
  total_bytes: null,
  bits_per_second: 0,
  files: [],
};

const openDialog = async () => {
  await userEvent.click(
    await screen.findByRole('button', { name: 'Receive from phone' }),
  );
  await screen.findByText('4821');
};

beforeEach(() => {
  jest.clearAllMocks();
  jest
    .mocked(createReceiveSession)
    .mockResolvedValue({ success: true, data: session });
  jest
    .mocked(stopReceiveSession)
    .mockResolvedValue({ success: true, data: session });
});

describe('Home', () => {
  it('offers to receive photos next to the gallery', async () => {
    mockImages.mockResolvedValue({ success: true, data: [image] });
    render(<Home />);
    await screen.findByText('Image Gallery');
    await openDialog();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('keeps the dialog open when the first photos arrive', async () => {
    mockImages.mockResolvedValue({ success: true, data: [] });
    const { queryClient } = render(<Home />);
    await screen.findByText('No Images to Display');
    await openDialog();

    mockImages.mockResolvedValue({ success: true, data: [image] });
    await act(() => queryClient.invalidateQueries({ queryKey: ['images'] }));
    expect(await screen.findByText('Image Gallery')).toBeInTheDocument();
    expect(screen.getByText('4821')).toBeInTheDocument();
    expect(createReceiveSession).toHaveBeenCalledTimes(1);
  });
});
