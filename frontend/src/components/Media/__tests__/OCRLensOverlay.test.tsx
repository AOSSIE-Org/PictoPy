import React from 'react';
import { render, screen, fireEvent, waitFor, act } from '@/test-utils';
import { OCRLensOverlay } from '../OCRLensOverlay';
import { OCRLensToolbar } from '../OCRLensToolbar';

function selectTextRange(
  startNode: Node,
  endNode: Node = startNode,
): Selection {
  const selection = window.getSelection();
  if (!selection) throw new Error('Selection API is not available');
  const range = document.createRange();
  range.setStart(startNode, 0);
  range.setEnd(
    endNode,
    endNode.nodeType === Node.TEXT_NODE
      ? (endNode.textContent?.length ?? 0)
      : endNode.childNodes.length,
  );
  selection.removeAllRanges();
  selection.addRange(range);
  return selection;
}

const mockLines = [
  { text: 'Total: $42.50', confidence: 0.98, box: [100, 200, 150, 40] },
  { text: 'Receipt #1234', confidence: 0.95, box: [100, 260, 180, 40] },
];

const renderOverlay = (
  props: Partial<React.ComponentProps<typeof OCRLensOverlay>> = {},
) =>
  render(
    <OCRLensOverlay
      lines={mockLines}
      imageDimensions={{ width: 1000, height: 800 }}
      isActive={true}
      {...props}
    />,
  );

const renderToolbar = (
  props: Partial<React.ComponentProps<typeof OCRLensToolbar>> = {},
) =>
  render(
    <OCRLensToolbar
      isLoading={false}
      lineCount={2}
      fullText="Sample Text"
      onCloseLens={jest.fn()}
      {...props}
    />,
  );

describe('OCRLensOverlay and Toolbar', () => {
  const mockWriteText = jest.fn();

  beforeEach(() => {
    jest.clearAllMocks();
    window.getSelection()?.removeAllRanges();
    mockWriteText.mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: mockWriteText },
      configurable: true,
      writable: true,
    });
  });

  afterEach(() => {
    window.getSelection()?.removeAllRanges();
  });

  describe('OCRLensOverlay', () => {
    test('does not render when inactive', () => {
      renderOverlay({ isActive: false });
      expect(screen.queryByTestId('ocr-lens-overlay')).not.toBeInTheDocument();
    });

    test('renders selectable text without rectangular boxes or borders', () => {
      renderOverlay();
      expect(screen.getByTestId('ocr-lens-overlay')).toBeInTheDocument();
      expect(screen.getByText('Total: $42.50')).toBeInTheDocument();
      expect(screen.getByText('Receipt #1234')).toBeInTheDocument();
      const line0 = screen.getByTestId('ocr-line-0');
      expect(line0).not.toHaveClass('border');
      expect(line0).not.toHaveClass('bg-white');
      const span = line0.querySelector('span');
      expect(span).toHaveStyle({ color: 'transparent' });
      expect(span).toHaveClass('overflow-visible');
    });

    test('shows copy button at pointer when selecting text and copies on click', async () => {
      const mockCopyLine = jest.fn();
      renderOverlay({ onCopyLine: mockCopyLine });
      selectTextRange(screen.getByText('Total: $42.50').firstChild!);
      fireEvent.mouseUp(screen.getByTestId('ocr-lens-overlay'), {
        clientX: 200,
        clientY: 150,
      });

      const btn = await screen.findByTestId('ocr-pointer-copy-btn');
      expect(btn).toHaveTextContent('Copy');
      fireEvent.click(btn);

      await waitFor(() =>
        expect(mockWriteText).toHaveBeenCalledWith('Total: $42.50'),
      );
      expect(mockCopyLine).toHaveBeenCalledWith('Total: $42.50');
      expect(await screen.findByText('Copied!')).toBeInTheDocument();
    });

    test('supports selecting multiple lines and copies rendered multi-line text', async () => {
      const mockCopyLine = jest.fn();
      renderOverlay({ onCopyLine: mockCopyLine });
      const selection = selectTextRange(
        screen.getByText('Total: $42.50').firstChild!,
        screen.getByText('Receipt #1234').firstChild!,
      );
      const expected = selection.toString().trim();
      expect(expected).toContain('Total: $42.50');
      expect(expected).toContain('Receipt #1234');

      fireEvent.mouseUp(screen.getByTestId('ocr-lens-overlay'), {
        clientX: 250,
        clientY: 300,
      });
      fireEvent.click(await screen.findByTestId('ocr-pointer-copy-btn'));
      await waitFor(() => expect(mockWriteText).toHaveBeenCalledWith(expected));
      expect(mockCopyLine).toHaveBeenCalledWith(expected);
    });

    test('hides pointer copy button when selection is cleared or outside overlay', async () => {
      render(
        <div>
          <p data-testid="outside-text">Outside panel text</p>
          <OCRLensOverlay
            lines={mockLines}
            imageDimensions={{ width: 1000, height: 800 }}
            isActive={true}
          />
        </div>,
      );
      const selection = selectTextRange(
        screen.getByText('Total: $42.50').firstChild!,
      );
      fireEvent.mouseUp(screen.getByTestId('ocr-lens-overlay'), {
        clientX: 200,
        clientY: 150,
      });
      expect(
        await screen.findByTestId('ocr-pointer-copy-btn'),
      ).toBeInTheDocument();

      selection.removeAllRanges();
      fireEvent(document, new Event('selectionchange'));
      expect(
        screen.queryByTestId('ocr-pointer-copy-btn'),
      ).not.toBeInTheDocument();

      selectTextRange(screen.getByText('Outside panel text').firstChild!);
      fireEvent.mouseUp(document, { clientX: 100, clientY: 100 });
      expect(
        screen.queryByTestId('ocr-pointer-copy-btn'),
      ).not.toBeInTheDocument();
    });

    test('shows copy button on keyboard selectionchange inside overlay without mouseup', async () => {
      renderOverlay();
      selectTextRange(screen.getByText('Total: $42.50').firstChild!);
      fireEvent(document, new Event('selectionchange'));
      expect(
        await screen.findByTestId('ocr-pointer-copy-btn'),
      ).toHaveTextContent('Copy');
    });

    test('shows failure feedback and preserves selection for retry when clipboard write fails', async () => {
      const spy = jest.spyOn(console, 'error').mockImplementation(() => {});
      mockWriteText.mockRejectedValueOnce(new Error('Clipboard denied'));
      renderOverlay();
      selectTextRange(screen.getByText('Total: $42.50').firstChild!);
      fireEvent.mouseUp(screen.getByTestId('ocr-lens-overlay'), {
        clientX: 200,
        clientY: 150,
      });

      fireEvent.click(await screen.findByTestId('ocr-pointer-copy-btn'));
      expect(
        await screen.findByText('Copy failed - Retry'),
      ).toBeInTheDocument();
      expect(screen.queryByText('Copied!')).not.toBeInTheDocument();

      mockWriteText.mockResolvedValueOnce(undefined);
      fireEvent.click(screen.getByTestId('ocr-pointer-copy-btn'));
      expect(await screen.findByText('Copied!')).toBeInTheDocument();
      expect(mockWriteText).toHaveBeenLastCalledWith('Total: $42.50');
      spy.mockRestore();
    });

    test('new selection cancels prior copy dismissal timer while unchanged selection still dismisses', async () => {
      jest.useFakeTimers();
      try {
        renderOverlay();
        const overlay = screen.getByTestId('ocr-lens-overlay');
        selectTextRange(screen.getByText('Total: $42.50').firstChild!);
        fireEvent.mouseUp(overlay, { clientX: 200, clientY: 150 });
        fireEvent.click(await screen.findByTestId('ocr-pointer-copy-btn'));
        expect(await screen.findByText('Copied!')).toBeInTheDocument();

        fireEvent(document, new Event('selectionchange'));
        act(() => jest.advanceTimersByTime(1000));
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copied!',
        );

        selectTextRange(screen.getByText('Receipt #1234').firstChild!);
        fireEvent.mouseUp(overlay, { clientX: 220, clientY: 260 });
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );
        act(() => jest.advanceTimersByTime(1000));
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );

        fireEvent.click(screen.getByTestId('ocr-pointer-copy-btn'));
        await waitFor(() =>
          expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
            'Copied!',
          ),
        );
        act(() => jest.advanceTimersByTime(1500));
        await waitFor(() =>
          expect(
            screen.queryByTestId('ocr-pointer-copy-btn'),
          ).not.toBeInTheDocument(),
        );
      } finally {
        jest.useRealTimers();
      }
    });

    test('stale clipboard resolution from earlier selection does not update or dismiss newer selection', async () => {
      jest.useFakeTimers();
      let resolveFirst!: () => void;
      mockWriteText.mockReturnValueOnce(
        new Promise<void>((resolve) => {
          resolveFirst = resolve;
        }),
      );
      const mockCopyLine = jest.fn();
      try {
        renderOverlay({ onCopyLine: mockCopyLine });
        const overlay = screen.getByTestId('ocr-lens-overlay');
        selectTextRange(screen.getByText('Total: $42.50').firstChild!);
        fireEvent.mouseUp(overlay, { clientX: 200, clientY: 150 });
        fireEvent.click(await screen.findByTestId('ocr-pointer-copy-btn'));

        selectTextRange(screen.getByText('Receipt #1234').firstChild!);
        fireEvent.mouseUp(overlay, { clientX: 220, clientY: 260 });
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );

        await act(async () => {
          resolveFirst();
          await Promise.resolve();
          await Promise.resolve();
        });
        expect(mockCopyLine).not.toHaveBeenCalled();
        act(() => jest.advanceTimersByTime(2000));
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );
      } finally {
        jest.useRealTimers();
      }
    });

    test('scales font size and continuous horizontal text without clipping', () => {
      renderOverlay({
        lines: [
          {
            text: 'Supercalifragilisticexpialidocious Long Sentence',
            confidence: 0.99,
            box: [50, 100, 80, 24],
          },
        ],
      });
      const line0 = screen.getByTestId('ocr-line-0');
      expect(line0).toHaveStyle({ minWidth: '84px', width: 'max-content' });
      const span = line0.querySelector('span');
      expect(span).toHaveClass(
        'overflow-visible',
        'w-full',
        'min-w-full',
        'px-0',
      );
      expect(span).not.toHaveClass('overflow-hidden', 'text-ellipsis');
      expect(span?.style.letterSpacing).toBe('normal');
      expect(span?.style.transform).toMatch(/^scaleX\(/);
    });

    test('renders darkened spotlight cutouts, clamps to image bounds, and omits when boxless', () => {
      const { rerender } = renderOverlay();
      const spotlight = screen.getByTestId('ocr-spotlight-overlay');
      expect(spotlight).toHaveAttribute('viewBox', '0 0 1000 800');
      const backdrop = screen.getByTestId('ocr-spotlight-backdrop');
      expect(backdrop).toHaveAttribute('fill', 'rgba(0, 0, 0, 0.4)');
      const maskId = backdrop.getAttribute('mask')!.slice(5, -1);
      expect(
        spotlight.querySelector(`mask[id="${maskId}"]`),
      ).toBeInTheDocument();

      const cutout0 = screen.getByTestId('ocr-spotlight-cutout-0');
      expect(cutout0).toHaveAttribute('fill', 'black');
      expect(Number(cutout0.getAttribute('width'))).toBeGreaterThanOrEqual(150);

      rerender(
        <OCRLensOverlay
          lines={[{ text: 'Edge', confidence: 0.95, box: [0, 0, 1000, 800] }]}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );
      const edgeCutout = screen.getByTestId('ocr-spotlight-cutout-0');
      expect(Number(edgeCutout.getAttribute('width'))).toBe(1000);
      expect(Number(edgeCutout.getAttribute('height'))).toBe(800);

      rerender(
        <OCRLensOverlay
          lines={[
            { text: 'No box', confidence: 0.9, box: null },
            { text: 'Empty', confidence: 0.9, box: [10, 10, 0, 20] },
          ]}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );
      expect(
        screen.queryByTestId('ocr-spotlight-overlay'),
      ).not.toBeInTheDocument();
    });

    test('propagates background pointerdown and wheel events to viewport while stopping text-line pointerdown', () => {
      const onParentPointerDown = jest.fn();
      const onParentWheel = jest.fn();

      render(
        <div
          data-testid="zoom-viewport-mock"
          onPointerDown={onParentPointerDown}
          onWheel={onParentWheel}
        >
          <OCRLensOverlay
            lines={mockLines}
            imageDimensions={{ width: 1000, height: 800 }}
            isActive={true}
          />
        </div>,
      );

      fireEvent.pointerDown(screen.getByTestId('ocr-line-0'));
      expect(onParentPointerDown).not.toHaveBeenCalled();

      fireEvent.pointerDown(screen.getByTestId('ocr-lens-overlay'));
      expect(onParentPointerDown).toHaveBeenCalledTimes(1);

      fireEvent.wheel(screen.getByTestId('ocr-lens-overlay'), { deltaY: -100 });
      expect(onParentWheel).toHaveBeenCalledTimes(1);
    });

    test('stops pointerdown propagation on floating Copy button while still copying selection', async () => {
      const onParentPointerDown = jest.fn();
      const mockCopyLine = jest.fn();

      render(
        <div
          data-testid="zoom-viewport-mock"
          onPointerDown={onParentPointerDown}
        >
          <OCRLensOverlay
            lines={mockLines}
            imageDimensions={{ width: 1000, height: 800 }}
            isActive={true}
            onCopyLine={mockCopyLine}
          />
        </div>,
      );

      selectTextRange(screen.getByText('Total: $42.50').firstChild!);
      fireEvent.mouseUp(screen.getByTestId('ocr-lens-overlay'), {
        clientX: 200,
        clientY: 150,
      });

      const btn = await screen.findByTestId('ocr-pointer-copy-btn');
      fireEvent.pointerDown(btn);
      expect(onParentPointerDown).not.toHaveBeenCalled();

      fireEvent.click(btn);
      await waitFor(() =>
        expect(mockWriteText).toHaveBeenCalledWith('Total: $42.50'),
      );
      expect(mockCopyLine).toHaveBeenCalledWith('Total: $42.50');
    });

    test('measures text width using Inter 500 font matching the rendered span', () => {
      const originalCreateElement = document.createElement.bind(document);
      const mockCtx = {
        font: '',
        measureText: jest.fn(() => ({ width: 120 })),
      };
      const uaSpy = jest
        .spyOn(navigator, 'userAgent', 'get')
        .mockReturnValue('Mozilla/5.0 Chrome/120.0');
      const createSpy = jest
        .spyOn(document, 'createElement')
        .mockImplementation(((tagName: string) => {
          if (tagName === 'canvas') {
            return {
              getContext: () => mockCtx,
            } as unknown as HTMLCanvasElement;
          }
          return originalCreateElement(tagName);
        }) as typeof document.createElement);

      try {
        renderOverlay({
          lines: [
            {
              text: 'Measured Line',
              confidence: 0.99,
              box: [10, 20, 240, 20],
            },
          ],
        });
        expect(mockCtx.font).toBe('500 17px Inter, sans-serif');
        expect(mockCtx.measureText).toHaveBeenCalledWith('Measured Line');
      } finally {
        uaSpy.mockRestore();
        createSpy.mockRestore();
      }
    });
  });

  describe('OCRLensToolbar', () => {
    test('shows scanning indicator, block count, copy all, and close action', async () => {
      const onClose = jest.fn();
      const { rerender } = renderToolbar({
        isLoading: true,
        lineCount: 0,
        fullText: '',
        onCloseLens: onClose,
      });
      expect(screen.getByText('Scanning image...')).toBeInTheDocument();

      rerender(
        <OCRLensToolbar
          isLoading={false}
          lineCount={3}
          fullText={'Line 1\nLine 2\nLine 3'}
          onCloseLens={onClose}
        />,
      );
      expect(screen.getByText('3 blocks detected')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /copy all/i }));
      await waitFor(() =>
        expect(mockWriteText).toHaveBeenCalledWith('Line 1\nLine 2\nLine 3'),
      );
      expect(await screen.findByText('Copied!')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /exit lens mode/i }));
      expect(onClose).toHaveBeenCalled();
    });

    test('positions toolbar above zoom controls based on showThumbnails', () => {
      const { rerender } = renderToolbar({ showThumbnails: false });
      const toolbar = screen.getByTestId('ocr-lens-toolbar');
      expect(toolbar).toHaveClass('bottom-28');
      rerender(
        <OCRLensToolbar
          isLoading={false}
          lineCount={2}
          fullText="Sample Text"
          onCloseLens={jest.fn()}
          showThumbnails={true}
        />,
      );
      expect(toolbar).toHaveClass('bottom-48');
    });

    test('shows error with retry, reserves No text detected for empty success, and retries failed Copy All', async () => {
      const spy = jest.spyOn(console, 'error').mockImplementation(() => {});
      const onRetry = jest.fn();
      const { rerender } = renderToolbar({
        lineCount: 0,
        fullText: '',
        error: 'Failed to extract text',
        onRetry,
      });
      expect(screen.getByText('Failed to extract text')).toBeInTheDocument();
      expect(screen.queryByText('No text detected')).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /retry/i }));
      expect(onRetry).toHaveBeenCalledTimes(1);

      rerender(
        <OCRLensToolbar
          isLoading={false}
          lineCount={0}
          fullText=""
          error={null}
          onCloseLens={jest.fn()}
        />,
      );
      expect(screen.getByText('No text detected')).toBeInTheDocument();

      mockWriteText.mockRejectedValueOnce(new Error('Clipboard failed'));
      rerender(
        <OCRLensToolbar
          isLoading={false}
          lineCount={2}
          fullText={'Line 1\nLine 2'}
          onCloseLens={jest.fn()}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: /copy all/i }));
      expect(await screen.findByText('Copy failed')).toBeInTheDocument();
      mockWriteText.mockResolvedValueOnce(undefined);
      fireEvent.click(screen.getByRole('button', { name: /copy failed/i }));
      expect(await screen.findByText('Copied!')).toBeInTheDocument();
      spy.mockRestore();
    });
  });
});
