import { render, screen, fireEvent, waitFor, act } from '@/test-utils';
import { MediaView } from '../MediaView';
import { extractImageOCR, fetchOCRStatus } from '@/api/api-functions/ocr';
import { Image } from '@/types/Media';
import { OCRExtractResponse } from '@/types/ocr';

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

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
  {
    id: 'img-2',
    path: '/photos/menu.png',
    thumbnailPath: '/thumbs/menu.png',
    folder_id: 'folder-1',
    isTagged: true,
    isFavourite: false,
    metadata: {
      name: 'menu.png',
      date_created: '2026-01-02T00:00:00',
      width: 800,
      height: 600,
      file_location: '/photos/menu.png',
      file_size: 2048,
      item_type: 'image/png',
    },
  },
];

const renderMediaView = (
  images: Image[] = [sampleImages[0]],
  initialIndex = 0,
) =>
  render(<MediaView images={images} />, {
    preloadedState: { images: { images, currentViewIndex: initialIndex } },
  });

describe('MediaView OCR Lens error handling', () => {
  beforeEach(() => jest.clearAllMocks());

  test('displays failure message with retry on rejected OCR request and succeeds on retry', async () => {
    const spy = jest.spyOn(console, 'error').mockImplementation(() => {});
    mockExtractImageOCR.mockRejectedValueOnce(new Error('Network error'));
    renderMediaView();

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
    await waitFor(() =>
      expect(screen.getByText('1 block detected')).toBeInTheDocument(),
    );
    expect(mockExtractImageOCR).toHaveBeenCalledTimes(2);
    spy.mockRestore();
  });

  test('displays failure message when OCR response has success: false', async () => {
    mockExtractImageOCR.mockResolvedValueOnce({
      success: false,
      message: 'OCR engine unavailable',
      data: null,
    });
    renderMediaView();
    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );
    expect(
      await screen.findByText('OCR engine unavailable'),
    ).toBeInTheDocument();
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
    renderMediaView();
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
    renderMediaView();
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: /lens text selection/i }),
      ).toBeDisabled(),
    );
  });

  test('surfaces backend detail message and aborts in-flight request on close', async () => {
    const spy = jest.spyOn(console, 'error').mockImplementation(() => {});
    mockExtractImageOCR.mockRejectedValueOnce(
      Object.assign(new Error('Request failed'), {
        isAxiosError: true,
        response: {
          status: 400,
          data: { detail: { message: 'No OCR engine is available.' } },
        },
      }),
    );
    renderMediaView();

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
    await waitFor(() => expect(capturedSignal).toBeDefined());
    expect(capturedSignal?.aborted).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: /exit lens mode/i }));
    expect(capturedSignal?.aborted).toBe(true);
    spy.mockRestore();
  });

  test('ignores Shift+ArrowRight and Shift+ArrowLeft while preserving ordinary arrow navigation', async () => {
    mockExtractImageOCR.mockResolvedValue({
      success: true,
      message: 'OK',
      data: {
        image_id: 'img-1',
        text: 'Receipt Total',
        lines: [
          { text: 'Receipt Total', confidence: 0.99, box: [10, 10, 100, 20] },
        ],
        engine_used: 'rapid_ocr',
        cached: false,
      },
    });
    renderMediaView(sampleImages, 0);

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );
    expect(await screen.findByText('1 block detected')).toBeInTheDocument();
    expect(screen.getByAltText('image-0')).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'ArrowRight', shiftKey: true });
    expect(screen.getByAltText('image-0')).toBeInTheDocument();
    expect(screen.getByText('1 block detected')).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(await screen.findByAltText('image-1')).toBeInTheDocument();
    expect(screen.queryByTestId('ocr-lens-toolbar')).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );
    expect(await screen.findByText('1 block detected')).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'ArrowLeft', shiftKey: true });
    expect(screen.getByAltText('image-1')).toBeInTheDocument();
    expect(screen.getByText('1 block detected')).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(await screen.findByAltText('image-0')).toBeInTheDocument();
    expect(screen.queryByTestId('ocr-lens-toolbar')).not.toBeInTheDocument();
  });

  test('ignores obsolete deferred response after navigating to another image', async () => {
    const firstReq = createDeferred<OCRExtractResponse>();
    const secondReq = createDeferred<OCRExtractResponse>();
    let firstSignal: AbortSignal | undefined;

    mockExtractImageOCR
      .mockImplementationOnce((_params, options) => {
        firstSignal = options?.signal;
        return firstReq.promise;
      })
      .mockImplementationOnce(() => secondReq.promise);

    renderMediaView(sampleImages, 0);

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );
    await waitFor(() => expect(firstSignal).toBeDefined());
    expect(screen.getByText('Scanning image...')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /next image/i }));
    expect(firstSignal?.aborted).toBe(true);
    expect(await screen.findByAltText('image-1')).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );
    expect(screen.getByText('Scanning image...')).toBeInTheDocument();

    await act(async () => {
      firstReq.resolve({
        success: true,
        message: 'OK',
        data: {
          image_id: 'img-1',
          text: 'Stale Line 1\nStale Line 2',
          lines: [
            { text: 'Stale Line 1', confidence: 0.99, box: [10, 10, 80, 20] },
            { text: 'Stale Line 2', confidence: 0.98, box: [10, 40, 80, 20] },
          ],
          engine_used: 'rapid_ocr',
          cached: false,
        },
      });
      await Promise.resolve();
    });

    expect(screen.getByText('Scanning image...')).toBeInTheDocument();
    expect(screen.queryByText('2 blocks detected')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Failed to extract text'),
    ).not.toBeInTheDocument();

    await act(async () => {
      secondReq.resolve({
        success: true,
        message: 'OK',
        data: {
          image_id: 'img-2',
          text: 'Fresh Image 2',
          lines: [
            { text: 'Fresh Image 2', confidence: 0.99, box: [10, 10, 80, 20] },
          ],
          engine_used: 'rapid_ocr',
          cached: false,
        },
      });
      await Promise.resolve();
    });

    expect(await screen.findByText('1 block detected')).toBeInTheDocument();
    expect(screen.queryByText('Scanning image...')).not.toBeInTheDocument();
  });

  test('ignores obsolete deferred response after closing and reopening Lens on same image', async () => {
    const spy = jest.spyOn(console, 'error').mockImplementation(() => {});
    const firstReq = createDeferred<OCRExtractResponse>();
    const secondReq = createDeferred<OCRExtractResponse>();
    let firstSignal: AbortSignal | undefined;

    mockExtractImageOCR
      .mockImplementationOnce((_params, options) => {
        firstSignal = options?.signal;
        return firstReq.promise;
      })
      .mockImplementationOnce(() => secondReq.promise);

    renderMediaView();

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );
    await waitFor(() => expect(firstSignal).toBeDefined());
    expect(screen.getByText('Scanning image...')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /exit lens mode/i }));
    expect(firstSignal?.aborted).toBe(true);

    fireEvent.click(
      screen.getByRole('button', { name: /lens text selection/i }),
    );
    expect(screen.getByText('Scanning image...')).toBeInTheDocument();

    await act(async () => {
      firstReq.reject(
        Object.assign(new Error('Stale failure'), {
          isAxiosError: true,
          response: {
            status: 500,
            data: { detail: { message: 'Stale error from closed request' } },
          },
        }),
      );
      await Promise.resolve();
    });

    expect(screen.getByText('Scanning image...')).toBeInTheDocument();
    expect(
      screen.queryByText('Stale error from closed request'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('Failed to extract text'),
    ).not.toBeInTheDocument();

    await act(async () => {
      secondReq.resolve({
        success: true,
        message: 'OK',
        data: {
          image_id: 'img-1',
          text: 'Reopened Fresh Text',
          lines: [
            {
              text: 'Reopened Fresh Text',
              confidence: 0.99,
              box: [10, 10, 80, 20],
            },
          ],
          engine_used: 'rapid_ocr',
          cached: false,
        },
      });
      await Promise.resolve();
    });

    expect(await screen.findByText('1 block detected')).toBeInTheDocument();
    expect(screen.queryByText('Scanning image...')).not.toBeInTheDocument();
    spy.mockRestore();
  });
});
