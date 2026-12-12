import { render, screen } from '@/test-utils';
import { fetchVideoCodec } from '@/api/api-functions/videos';
import { VideoErrorDetails } from '../VideoErrorDetails';

jest.mock('@/api/api-functions/videos', () => ({
  fetchVideoCodec: jest.fn(),
}));

const mockFetchCodec = jest.mocked(fetchVideoCodec);

const httpError = (status: number) => ({
  isAxiosError: true,
  response: { status },
});

describe('VideoErrorDetails', () => {
  beforeEach(() => mockFetchCodec.mockReset());

  test.each([
    ['hevc', /uses the HEVC \(H\.265\) codec/],
    ['hvc1', /uses the HEVC \(H\.265\) codec/],
    ['xyz1', /uses the XYZ1 codec/],
  ])('names the %s codec', async (codec, expected) => {
    mockFetchCodec.mockResolvedValue({ success: true, data: { codec } });
    render(<VideoErrorDetails videoId="v1" />);

    expect(await screen.findByText(expected)).toBeInTheDocument();
    expect(mockFetchCodec).toHaveBeenCalledWith('v1');
  });

  test('says the file is unavailable rather than blaming the codec', async () => {
    mockFetchCodec.mockRejectedValue(httpError(404));
    render(<VideoErrorDetails videoId="v1" />);

    expect(
      await screen.findByText(/The file isn't available/),
    ).toBeInTheDocument();
  });

  test('stays general when the codec cannot be read', async () => {
    mockFetchCodec.mockResolvedValue({ success: true, data: { codec: null } });
    render(<VideoErrorDetails videoId="v1" />);

    expect(await screen.findByText(/may be damaged/)).toBeInTheDocument();
  });

  test('stays general when the lookup fails', async () => {
    mockFetchCodec.mockRejectedValue(httpError(500));
    render(<VideoErrorDetails videoId="v1" />);

    expect(await screen.findByText(/may be damaged/)).toBeInTheDocument();
  });
});
