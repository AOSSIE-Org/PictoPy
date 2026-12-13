import { render, screen, fireEvent, waitFor } from '@/test-utils';
import { MediaView } from '../MediaView';
import { extractImageOCR, fetchOCRStatus } from '@/api/api-functions/ocr';
import { Image } from '@/types/Media';

jest.mock('@/api/api-functions/ocr', () => ({
  extractImageOCR: jest.fn(),
  fetchOCRStatus: jest.fn(),
}));

jest.mock('@tauri-apps/plugin-opener', () => ({
  revealItemInDir: jest.fn().mockResolvedValue(undefined),
}));

jest.mock('@tauri-apps/api/core', () => ({
  convertFileSrc: (path: string) => `asset://${path}`,
}));

const mockExtractImageOCR = extractImageOCR as jest.MockedFunction<
  typeof extractImageOCR
>;
const mockFetchOCRStatus = fetchOCRStatus as jest.MockedFunction<
  typeof fetchOCRStatus
>;

const sampleImages: Image[] = [
  {
    id: 'img-1',
    path: '/photos/receipt.png',
    thumbnailPath: '/thumbs/receipt.png',
    folder_id: 'folder-1',
    isTagged: true,
    isFavourite: false,
    metadata: {
      name: 'receipt.png',
      date_created: '2026-01-01T00:00:00',
      width: 800,
      height: 600,
      file_location: '/photos/receipt.png',
      file_size: 2048,
      item_type: 'image/png',
    },
  },
];

describe('MediaView OCR Lens error handling', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  test('displays failure message with retry on rejected OCR request and succeeds on retry', async () => {
    const consoleErrorSpy = jest
      .spyOn(console, 'error')
      .mockImplementation(() => {});
    mockExtractImageOCR.mockRejectedValueOnce(new Error('Network error'));

    render(<MediaView images={sampleImages} />, {
      preloadedState: {
        images: {
          images: sampleImages,
          currentViewIndex: 0,
        },
      },
    });

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );

    expect(
      await screen.findByText('Failed to extract text'),
    ).toBeInTheDocument();
    expect(screen.queryByText('No text detected')).not.toBeInTheDocument();

    mockExtractImageOCR.mockResolvedValueOnce({
      success: true,
      message: 'OK',
      data: {
        image_id: 'img-1',
        text: 'Hello World',
        lines: [
          { text: 'Hello World', confidence: 0.99, box: [10, 10, 80, 20] },
        ],
        engine_used: 'rapid_ocr',
        cached: false,
      },
    });

    fireEvent.click(screen.getByRole('button', { name: /retry/i }));

    await waitFor(() => {
      expect(screen.getByText('1 block detected')).toBeInTheDocument();
    });
    expect(mockExtractImageOCR).toHaveBeenCalledTimes(2);
    consoleErrorSpy.mockRestore();
  });

  test('displays failure message when OCR response has success: false', async () => {
    mockExtractImageOCR.mockResolvedValueOnce({
      success: false,
      message: 'OCR engine unavailable',
      data: null,
    });

    render(<MediaView images={sampleImages} />, {
      preloadedState: {
        images: {
          images: sampleImages,
          currentViewIndex: 0,
        },
      },
    });

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );

    expect(
      await screen.findByText('OCR engine unavailable'),
    ).toBeInTheDocument();
    expect(screen.queryByText('No text detected')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  test('shows No text detected only for successful empty OCR result', async () => {
    mockExtractImageOCR.mockResolvedValueOnce({
      success: true,
      message: 'OK',
      data: {
        image_id: 'img-1',
        text: '',
        lines: [],
        engine_used: 'rapid_ocr',
        cached: false,
      },
    });

    render(<MediaView images={sampleImages} />, {
      preloadedState: {
        images: {
          images: sampleImages,
          currentViewIndex: 0,
        },
      },
    });

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );

    expect(await screen.findByText('No text detected')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /retry/i }),
    ).not.toBeInTheDocument();
  });

  test('disables Lens button when OCR status reports unavailable', async () => {
    mockFetchOCRStatus.mockResolvedValueOnce({
      success: true,
      message: 'OK',
      data: {
        available: false,
        active_engine: null,
        supported_engines: [],
        model_installed: false,
      },
    });

    render(<MediaView images={sampleImages} />, {
      preloadedState: {
        images: {
          images: sampleImages,
          currentViewIndex: 0,
        },
      },
    });

    const lensButton = screen.getByRole('button', {
      name: /lens text selection/i,
    });
    await waitFor(() => {
      expect(lensButton).toBeDisabled();
    });
  });

  test('surfaces backend detail message and aborts in-flight request on close', async () => {
    const consoleErrorSpy = jest
      .spyOn(console, 'error')
      .mockImplementation(() => {});

    const axiosErr = Object.assign(new Error('Request failed'), {
      isAxiosError: true,
      response: {
        status: 400,
        data: { detail: { message: 'No OCR engine is available.' } },
      },
    });
    mockExtractImageOCR.mockRejectedValueOnce(axiosErr);

    render(<MediaView images={sampleImages} />, {
      preloadedState: {
        images: {
          images: sampleImages,
          currentViewIndex: 0,
        },
      },
    });

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );

    expect(
      await screen.findByText('No OCR engine is available.'),
    ).toBeInTheDocument();

    let capturedSignal: AbortSignal | undefined;
    mockExtractImageOCR.mockImplementationOnce((_params, options) => {
      capturedSignal = options?.signal;
      return new Promise(() => {});
    });

    fireEvent.click(screen.getByRole('button', { name: /retry/i }));
    await waitFor(() => {
      expect(capturedSignal).toBeDefined();
    });
    expect(capturedSignal?.aborted).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: /exit lens mode/i }));
    expect(capturedSignal?.aborted).toBe(true);
    consoleErrorSpy.mockRestore();
  });
});
