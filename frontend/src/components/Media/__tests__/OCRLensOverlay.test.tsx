import { render, screen, fireEvent, waitFor, act } from '@/test-utils';
import { OCRLensOverlay } from '../OCRLensOverlay';
import { OCRLensToolbar } from '../OCRLensToolbar';

function selectTextRange(
  startNode: Node,
  endNode: Node = startNode,
): Selection {
  const selection = window.getSelection();
  if (!selection) {
    throw new Error('Selection API is not available');
  }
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

describe('OCRLensOverlay and Toolbar', () => {
  const mockWriteText = jest.fn();

  beforeEach(() => {
    jest.clearAllMocks();
    window.getSelection()?.removeAllRanges();
    mockWriteText.mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: {
        writeText: mockWriteText,
      },
      configurable: true,
      writable: true,
    });
  });

  afterEach(() => {
    window.getSelection()?.removeAllRanges();
  });

  describe('OCRLensOverlay', () => {
    const mockLines = [
      {
        text: 'Total: $42.50',
        confidence: 0.98,
        box: [100, 200, 150, 40],
      },
      {
        text: 'Receipt #1234',
        confidence: 0.95,
        box: [100, 260, 180, 40],
      },
    ];

    test('does not render when inactive', () => {
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={false}
        />,
      );

      expect(screen.queryByTestId('ocr-lens-overlay')).not.toBeInTheDocument();
    });

    test('renders selectable text without rectangular boxes or borders', () => {
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      expect(screen.getByTestId('ocr-lens-overlay')).toBeInTheDocument();
      expect(screen.getByText('Total: $42.50')).toBeInTheDocument();
      expect(screen.getByText('Receipt #1234')).toBeInTheDocument();

      const line0 = screen.getByTestId('ocr-line-0');
      expect(line0).not.toHaveClass('border');
      expect(line0).not.toHaveClass('bg-white');

      const textSpan = line0.querySelector('span');
      expect(textSpan).toHaveStyle({ color: 'transparent' });
      expect(textSpan).toHaveClass('overflow-visible');
    });

    test('shows copy button at pointer when selecting text and copies on click', async () => {
      const mockCopyLine = jest.fn();
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
          onCopyLine={mockCopyLine}
        />,
      );

      const line0TextNode = screen.getByText('Total: $42.50').firstChild!;
      selectTextRange(line0TextNode);

      const overlay = screen.getByTestId('ocr-lens-overlay');
      fireEvent.mouseUp(overlay, { clientX: 200, clientY: 150 });

      const pointerCopyBtn = await screen.findByTestId('ocr-pointer-copy-btn');
      expect(pointerCopyBtn).toBeInTheDocument();
      expect(pointerCopyBtn).toHaveTextContent('Copy');

      fireEvent.click(pointerCopyBtn);

      await waitFor(() => {
        expect(mockWriteText).toHaveBeenCalledWith('Total: $42.50');
      });
      expect(mockCopyLine).toHaveBeenCalledWith('Total: $42.50');
      expect(await screen.findByText('Copied!')).toBeInTheDocument();
    });

    test('supports selecting multiple lines and copies rendered multi-line text', async () => {
      const mockCopyLine = jest.fn();
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
          onCopyLine={mockCopyLine}
        />,
      );

      const startNode = screen.getByText('Total: $42.50').firstChild!;
      const endNode = screen.getByText('Receipt #1234').firstChild!;
      const selection = selectTextRange(startNode, endNode);
      const expectedText = selection.toString().trim();
      expect(expectedText).toContain('Total: $42.50');
      expect(expectedText).toContain('Receipt #1234');

      const overlay = screen.getByTestId('ocr-lens-overlay');
      fireEvent.mouseUp(overlay, { clientX: 250, clientY: 300 });

      const pointerCopyBtn = await screen.findByTestId('ocr-pointer-copy-btn');
      expect(pointerCopyBtn).toBeInTheDocument();

      fireEvent.click(pointerCopyBtn);

      await waitFor(() => {
        expect(mockWriteText).toHaveBeenCalledWith(expectedText);
      });
      expect(mockCopyLine).toHaveBeenCalledWith(expectedText);
    });

    test('hides pointer copy button when selection is cleared', async () => {
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      const line0TextNode = screen.getByText('Total: $42.50').firstChild!;
      const selection = selectTextRange(line0TextNode);

      const overlay = screen.getByTestId('ocr-lens-overlay');
      fireEvent.mouseUp(overlay, { clientX: 200, clientY: 150 });

      expect(
        await screen.findByTestId('ocr-pointer-copy-btn'),
      ).toBeInTheDocument();

      selection.removeAllRanges();
      fireEvent(document, new Event('selectionchange'));

      expect(
        screen.queryByTestId('ocr-pointer-copy-btn'),
      ).not.toBeInTheDocument();
    });

    test('ignores selections outside the OCR overlay and hides copy button', async () => {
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

      const line0TextNode = screen.getByText('Total: $42.50').firstChild!;
      selectTextRange(line0TextNode);
      fireEvent.mouseUp(screen.getByTestId('ocr-lens-overlay'), {
        clientX: 200,
        clientY: 150,
      });
      expect(
        await screen.findByTestId('ocr-pointer-copy-btn'),
      ).toBeInTheDocument();

      const outsideNode = screen.getByTestId('outside-text').firstChild!;
      selectTextRange(outsideNode);
      fireEvent.mouseUp(document, { clientX: 100, clientY: 100 });

      expect(
        screen.queryByTestId('ocr-pointer-copy-btn'),
      ).not.toBeInTheDocument();
    });

    test('shows copy button on keyboard selectionchange inside overlay without mouseup', async () => {
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      const line0TextNode = screen.getByText('Total: $42.50').firstChild!;
      selectTextRange(line0TextNode);
      fireEvent(document, new Event('selectionchange'));

      const pointerCopyBtn = await screen.findByTestId('ocr-pointer-copy-btn');
      expect(pointerCopyBtn).toBeInTheDocument();
      expect(pointerCopyBtn).toHaveTextContent('Copy');
    });

    test('shows failure feedback and preserves selection for retry when clipboard write fails', async () => {
      const consoleErrorSpy = jest
        .spyOn(console, 'error')
        .mockImplementation(() => {});
      mockWriteText.mockRejectedValueOnce(new Error('Clipboard denied'));

      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      const line0TextNode = screen.getByText('Total: $42.50').firstChild!;
      selectTextRange(line0TextNode);
      fireEvent.mouseUp(screen.getByTestId('ocr-lens-overlay'), {
        clientX: 200,
        clientY: 150,
      });

      const pointerCopyBtn = await screen.findByTestId('ocr-pointer-copy-btn');
      fireEvent.click(pointerCopyBtn);

      expect(
        await screen.findByText('Copy failed - Retry'),
      ).toBeInTheDocument();
      expect(screen.queryByText('Copied!')).not.toBeInTheDocument();

      mockWriteText.mockResolvedValueOnce(undefined);
      fireEvent.click(screen.getByTestId('ocr-pointer-copy-btn'));
      expect(await screen.findByText('Copied!')).toBeInTheDocument();
      expect(mockWriteText).toHaveBeenLastCalledWith('Total: $42.50');

      consoleErrorSpy.mockRestore();
    });

    test('new selection cancels prior copy dismissal timer while unchanged selection still dismisses', async () => {
      jest.useFakeTimers();
      try {
        render(
          <OCRLensOverlay
            lines={mockLines}
            imageDimensions={{ width: 1000, height: 800 }}
            isActive={true}
          />,
        );

        const overlay = screen.getByTestId('ocr-lens-overlay');
        const line0Node = screen.getByText('Total: $42.50').firstChild!;
        const line1Node = screen.getByText('Receipt #1234').firstChild!;

        selectTextRange(line0Node);
        fireEvent.mouseUp(overlay, { clientX: 200, clientY: 150 });
        fireEvent.click(await screen.findByTestId('ocr-pointer-copy-btn'));
        expect(await screen.findByText('Copied!')).toBeInTheDocument();

        // Spurious selectionchange with the same selection retains timed dismissal
        fireEvent(document, new Event('selectionchange'));
        act(() => {
          jest.advanceTimersByTime(1000);
        });
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copied!',
        );

        // Selecting new text before 1500ms cancels the prior timer
        selectTextRange(line1Node);
        fireEvent.mouseUp(overlay, { clientX: 220, clientY: 260 });
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );

        act(() => {
          jest.advanceTimersByTime(1000);
        });
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );

        // Copying the new selection dismisses after 1500ms when unchanged
        fireEvent.click(screen.getByTestId('ocr-pointer-copy-btn'));
        await waitFor(() => {
          expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
            'Copied!',
          );
        });
        act(() => {
          jest.advanceTimersByTime(1500);
        });
        await waitFor(() => {
          expect(
            screen.queryByTestId('ocr-pointer-copy-btn'),
          ).not.toBeInTheDocument();
        });
      } finally {
        jest.useRealTimers();
      }
    });

    test('stale clipboard resolution from earlier selection does not update or dismiss newer selection', async () => {
      jest.useFakeTimers();
      let resolveFirstCopy!: () => void;
      const firstCopyPromise = new Promise<void>((resolve) => {
        resolveFirstCopy = resolve;
      });
      mockWriteText.mockReturnValueOnce(firstCopyPromise);
      const mockCopyLine = jest.fn();

      try {
        render(
          <OCRLensOverlay
            lines={mockLines}
            imageDimensions={{ width: 1000, height: 800 }}
            isActive={true}
            onCopyLine={mockCopyLine}
          />,
        );

        const overlay = screen.getByTestId('ocr-lens-overlay');
        selectTextRange(screen.getByText('Total: $42.50').firstChild!);
        fireEvent.mouseUp(overlay, { clientX: 200, clientY: 150 });
        fireEvent.click(await screen.findByTestId('ocr-pointer-copy-btn'));

        // User selects new text while first clipboard write is still pending
        selectTextRange(screen.getByText('Receipt #1234').firstChild!);
        fireEvent.mouseUp(overlay, { clientX: 220, clientY: 260 });
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );

        // Resolve the stale clipboard promise from the first selection
        await act(async () => {
          resolveFirstCopy();
          await Promise.resolve();
          await Promise.resolve();
        });

        expect(mockCopyLine).not.toHaveBeenCalled();
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );

        act(() => {
          jest.advanceTimersByTime(2000);
        });
        expect(screen.getByTestId('ocr-pointer-copy-btn')).toHaveTextContent(
          'Copy',
        );
      } finally {
        jest.useRealTimers();
      }
    });

    test('scales font size adaptively and prevents clipping on dense lines', () => {
      const denseLines = [
        {
          text: 'Supercalifragilisticexpialidocious Long Sentence',
          confidence: 0.99,
          box: [50, 100, 80, 24],
        },
      ];

      render(
        <OCRLensOverlay
          lines={denseLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      const lineEl = screen.getByTestId('ocr-line-0');
      expect(lineEl).toHaveStyle({
        minWidth: '84px',
        width: 'max-content',
      });

      const textSpan = lineEl.querySelector('span');
      expect(textSpan).toBeInTheDocument();
      expect(textSpan).toHaveClass('overflow-visible');
      expect(textSpan).not.toHaveClass('overflow-hidden');
      expect(textSpan).not.toHaveClass('text-ellipsis');
    });

    test('scales continuous text horizontally to form an unbroken solid blue selection line across the block', () => {
      const spacedLines = [
        {
          text: 'Total $42.50',
          confidence: 0.98,
          box: [100, 200, 300, 30],
        },
      ];

      render(
        <OCRLensOverlay
          lines={spacedLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      const lineEl = screen.getByTestId('ocr-line-0');
      const textSpan = lineEl.querySelector('span');
      expect(textSpan).toBeInTheDocument();
      expect(textSpan).toHaveClass('w-full');
      expect(textSpan).toHaveClass('min-w-full');
      expect(textSpan).toHaveClass('px-0');
      // Continuous text run with normal letterSpacing ensures an unbroken solid blue selection
      expect(textSpan?.style.letterSpacing).toBe('normal');
      expect(textSpan?.style.transform).toMatch(/^scaleX\(/);
    });

    test('renders darkened overlay on non-textual areas with clear cutouts for detected text regions', () => {
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      const spotlight = screen.getByTestId('ocr-spotlight-overlay');
      expect(spotlight).toBeInTheDocument();
      expect(spotlight).toHaveClass('pointer-events-none');
      expect(spotlight).toHaveAttribute('viewBox', '0 0 1000 800');

      const backdrop = screen.getByTestId('ocr-spotlight-backdrop');
      expect(backdrop).toHaveAttribute('fill', 'rgba(0, 0, 0, 0.4)');
      expect(backdrop).toHaveAttribute('width', '1000');
      expect(backdrop).toHaveAttribute('height', '800');

      const maskAttr = backdrop.getAttribute('mask');
      expect(maskAttr).toMatch(/^url\(#.+\)$/);
      const maskId = maskAttr!.slice(5, -1);
      const maskEl = spotlight.querySelector(`mask[id="${maskId}"]`);
      expect(maskEl).toBeInTheDocument();

      const cutout0 = screen.getByTestId('ocr-spotlight-cutout-0');
      const cutout1 = screen.getByTestId('ocr-spotlight-cutout-1');
      expect(cutout0).toHaveAttribute('fill', 'black');
      expect(cutout1).toHaveAttribute('fill', 'black');

      // Cutouts cover the detected text boxes (with subtle padding)
      expect(Number(cutout0.getAttribute('x'))).toBeLessThanOrEqual(100);
      expect(Number(cutout0.getAttribute('y'))).toBeLessThanOrEqual(200);
      expect(Number(cutout0.getAttribute('width'))).toBeGreaterThanOrEqual(150);
      expect(Number(cutout0.getAttribute('height'))).toBeGreaterThanOrEqual(40);
    });

    test('omits darkened spotlight overlay when lines lack valid bounding boxes', () => {
      const boxlessLines = [
        { text: 'No box', confidence: 0.9, box: null },
        { text: 'Empty box', confidence: 0.9, box: [10, 10, 0, 20] },
      ];

      render(
        <OCRLensOverlay
          lines={boxlessLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      expect(screen.getByTestId('ocr-lens-overlay')).toBeInTheDocument();
      expect(
        screen.queryByTestId('ocr-spotlight-overlay'),
      ).not.toBeInTheDocument();
    });

    test('clamps spotlight cutouts to image boundaries', () => {
      const edgeLines = [
        { text: 'Edge text', confidence: 0.95, box: [0, 0, 1000, 800] },
      ];

      render(
        <OCRLensOverlay
          lines={edgeLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      const cutout = screen.getByTestId('ocr-spotlight-cutout-0');
      expect(Number(cutout.getAttribute('x'))).toBe(0);
      expect(Number(cutout.getAttribute('y'))).toBe(0);
      expect(Number(cutout.getAttribute('width'))).toBe(1000);
      expect(Number(cutout.getAttribute('height'))).toBe(800);
    });
  });

  describe('OCRLensToolbar', () => {
    test('shows scanning indicator when loading', () => {
      render(
        <OCRLensToolbar
          isLoading={true}
          lineCount={0}
          fullText=""
          onCloseLens={jest.fn()}
        />,
      );

      expect(screen.getByText('Scanning image...')).toBeInTheDocument();
      expect(screen.getByText('Lens')).toBeInTheDocument();
    });

    test('shows block count and allows copying all text', async () => {
      render(
        <OCRLensToolbar
          isLoading={false}
          lineCount={3}
          fullText={'Line 1\nLine 2\nLine 3'}
          onCloseLens={jest.fn()}
        />,
      );

      expect(screen.getByText('3 blocks detected')).toBeInTheDocument();

      const copyAllBtn = screen.getByRole('button', { name: /copy all/i });
      fireEvent.click(copyAllBtn);

      await waitFor(() => {
        expect(mockWriteText).toHaveBeenCalledWith('Line 1\nLine 2\nLine 3');
      });
      expect(await screen.findByText('Copied!')).toBeInTheDocument();
    });

    test('does not show full text button and triggers onCloseLens callback', () => {
      const onClose = jest.fn();

      render(
        <OCRLensToolbar
          isLoading={false}
          lineCount={2}
          fullText="Sample Text"
          onCloseLens={onClose}
          showThumbnails={false}
        />,
      );

      expect(
        screen.queryByRole('button', { name: /full text/i }),
      ).not.toBeInTheDocument();

      const closeBtn = screen.getByRole('button', {
        name: /exit lens mode/i,
      });
      fireEvent.click(closeBtn);
      expect(onClose).toHaveBeenCalled();
    });

    test('positions toolbar above zoom controls based on showThumbnails', () => {
      const { rerender } = render(
        <OCRLensToolbar
          isLoading={false}
          lineCount={2}
          fullText="Sample Text"
          onCloseLens={jest.fn()}
          showThumbnails={false}
        />,
      );

      const toolbar = screen.getByTestId('ocr-lens-toolbar');
      expect(toolbar).toHaveClass('bottom-28');
      expect(toolbar).not.toHaveClass('bottom-20');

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

    test('shows error message with retry action and reserves No text detected for empty success', () => {
      const onRetry = jest.fn();
      const { rerender } = render(
        <OCRLensToolbar
          isLoading={false}
          lineCount={0}
          fullText=""
          error="Failed to extract text"
          onRetry={onRetry}
          onCloseLens={jest.fn()}
        />,
      );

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
          onRetry={onRetry}
          onCloseLens={jest.fn()}
        />,
      );
      expect(screen.getByText('No text detected')).toBeInTheDocument();
    });

    test('shows failure feedback and remains retryable when Copy All fails', async () => {
      const consoleErrorSpy = jest
        .spyOn(console, 'error')
        .mockImplementation(() => {});
      mockWriteText.mockRejectedValueOnce(new Error('Clipboard failed'));

      render(
        <OCRLensToolbar
          isLoading={false}
          lineCount={2}
          fullText={'Line 1\nLine 2'}
          onCloseLens={jest.fn()}
        />,
      );

      fireEvent.click(screen.getByRole('button', { name: /copy all/i }));
      expect(await screen.findByText('Copy failed')).toBeInTheDocument();
      expect(screen.queryByText('Copied!')).not.toBeInTheDocument();

      mockWriteText.mockResolvedValueOnce(undefined);
      fireEvent.click(screen.getByRole('button', { name: /copy failed/i }));
      expect(await screen.findByText('Copied!')).toBeInTheDocument();

      consoleErrorSpy.mockRestore();
    });
  });
});
