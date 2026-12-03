import { render, screen, fireEvent, waitFor } from '@/test-utils';
import { OCRLensOverlay } from '../OCRLensOverlay';
import { OCRLensToolbar } from '../OCRLensToolbar';

describe('OCRLensOverlay and Toolbar', () => {
  const mockWriteText = jest.fn();

  beforeEach(() => {
    jest.clearAllMocks();
    mockWriteText.mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: {
        writeText: mockWriteText,
      },
      configurable: true,
      writable: true,
    });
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

      const mockSelection = {
        toString: () => 'Total: $42.50',
      };
      jest
        .spyOn(window, 'getSelection')
        .mockReturnValue(mockSelection as unknown as Selection);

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

    test('supports selecting multiple lines and copies full multi-line text', async () => {
      const mockCopyLine = jest.fn();
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
          onCopyLine={mockCopyLine}
        />,
      );

      const multiLineText = 'Total: $42.50\nReceipt #1234';
      const mockSelection = {
        toString: () => multiLineText,
      };
      jest
        .spyOn(window, 'getSelection')
        .mockReturnValue(mockSelection as unknown as Selection);

      const overlay = screen.getByTestId('ocr-lens-overlay');
      fireEvent.mouseUp(overlay, { clientX: 250, clientY: 300 });

      const pointerCopyBtn = await screen.findByTestId('ocr-pointer-copy-btn');
      expect(pointerCopyBtn).toBeInTheDocument();

      fireEvent.click(pointerCopyBtn);

      await waitFor(() => {
        expect(mockWriteText).toHaveBeenCalledWith(multiLineText);
      });
      expect(mockCopyLine).toHaveBeenCalledWith(multiLineText);
    });

    test('hides pointer copy button when selection is cleared', async () => {
      render(
        <OCRLensOverlay
          lines={mockLines}
          imageDimensions={{ width: 1000, height: 800 }}
          isActive={true}
        />,
      );

      // First show the button
      jest.spyOn(window, 'getSelection').mockReturnValue({
        toString: () => 'Selected Text',
      } as unknown as Selection);

      const overlay = screen.getByTestId('ocr-lens-overlay');
      fireEvent.mouseUp(overlay, { clientX: 200, clientY: 150 });

      expect(
        await screen.findByTestId('ocr-pointer-copy-btn'),
      ).toBeInTheDocument();

      // Clear selection and fire selectionchange
      jest.spyOn(window, 'getSelection').mockReturnValue({
        toString: () => '',
      } as unknown as Selection);

      fireEvent(document, new Event('selectionchange'));

      expect(
        screen.queryByTestId('ocr-pointer-copy-btn'),
      ).not.toBeInTheDocument();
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
  });
});
