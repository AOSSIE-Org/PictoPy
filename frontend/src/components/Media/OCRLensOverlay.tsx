import React, {
  useState,
  useEffect,
  useCallback,
  useRef,
  useId,
  useMemo,
} from 'react';
import { createPortal } from 'react-dom';
import { Check, Copy, AlertCircle } from 'lucide-react';
import { OCRTextLine } from '@/types/ocr';

interface OCRLensOverlayProps {
  lines: OCRTextLine[];
  imageDimensions: { width: number; height: number };
  isActive: boolean;
  onCopyLine?: (text: string) => void;
}

interface FloatingButtonState {
  x: number;
  y: number;
  text: string;
}

let measurementCanvas: HTMLCanvasElement | null = null;
let measurementCtx: CanvasRenderingContext2D | null = null;

function estimateTextWidthFallback(text: string, fontSize: number): number {
  let width = 0;
  const narrow = "il1|.,;:!I'`";
  const wide = 'WMmw@#%&';
  for (const ch of text) {
    if (ch === ' ') width += 0.28;
    else if (narrow.includes(ch)) width += 0.28;
    else if (wide.includes(ch)) width += 0.75;
    else if (ch >= 'A' && ch <= 'Z') width += 0.58;
    else if (ch >= '0' && ch <= '9') width += 0.5;
    else width += 0.44;
  }
  return width * fontSize;
}

function getTextWidth(text: string, fontSize: number): number {
  if (typeof document !== 'undefined') {
    try {
      const isJSDOM =
        typeof navigator !== 'undefined' &&
        navigator.userAgent?.includes('jsdom');
      if (!isJSDOM) {
        if (!measurementCanvas) {
          measurementCanvas = document.createElement('canvas');
          measurementCtx = measurementCanvas.getContext('2d');
        }
        if (measurementCtx) {
          measurementCtx.font = `${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
          const measured = measurementCtx.measureText(text).width;
          if (measured > 0) return measured;
        }
      }
    } catch {
      // Fallback
    }
  }
  return estimateTextWidthFallback(text, fontSize);
}

function isSelectionInsideOverlay(
  selection: Selection | null,
  overlayEl: HTMLElement | null,
): boolean {
  if (!selection || !overlayEl || selection.rangeCount === 0) {
    return false;
  }
  const { anchorNode, focusNode } = selection;
  if (anchorNode && focusNode) {
    return overlayEl.contains(anchorNode) && overlayEl.contains(focusNode);
  }
  try {
    const range = selection.getRangeAt(0);
    return (
      overlayEl.contains(range.startContainer) &&
      overlayEl.contains(range.endContainer)
    );
  } catch {
    return false;
  }
}

interface SelectionSnapshot {
  text: string;
  startContainer: Node | null;
  startOffset: number;
  endContainer: Node | null;
  endOffset: number;
}

function getSelectionSnapshot(
  selection: Selection | null,
  text: string,
): SelectionSnapshot {
  if (selection && selection.rangeCount > 0) {
    try {
      const range = selection.getRangeAt(0);
      return {
        text,
        startContainer: range.startContainer,
        startOffset: range.startOffset,
        endContainer: range.endContainer,
        endOffset: range.endOffset,
      };
    } catch {
      // Fall back to text-only snapshot
    }
  }
  return {
    text,
    startContainer: null,
    startOffset: 0,
    endContainer: null,
    endOffset: 0,
  };
}

function isSameSelectionSnapshot(
  a: SelectionSnapshot | null,
  b: SelectionSnapshot,
): boolean {
  if (!a) return false;
  return (
    a.text === b.text &&
    a.startContainer === b.startContainer &&
    a.startOffset === b.startOffset &&
    a.endContainer === b.endContainer &&
    a.endOffset === b.endOffset
  );
}

interface SpotlightBox {
  x: number;
  y: number;
  width: number;
  height: number;
  rx: number;
}

function computeSpotlightBoxes(
  lines: OCRTextLine[],
  imageDimensions: { width: number; height: number },
): SpotlightBox[] {
  if (imageDimensions.width <= 0 || imageDimensions.height <= 0) {
    return [];
  }

  const boxes: SpotlightBox[] = [];
  for (const line of lines) {
    if (!line.box || line.box.length < 4) {
      continue;
    }
    const [rawX, rawY, rawWidth, rawHeight] = line.box;
    if (
      !Number.isFinite(rawX) ||
      !Number.isFinite(rawY) ||
      !Number.isFinite(rawWidth) ||
      !Number.isFinite(rawHeight) ||
      rawWidth <= 0 ||
      rawHeight <= 0
    ) {
      continue;
    }

    // Pad each cutout slightly so text glyphs remain clear of the dimmed edge
    const padX = Math.min(8, Math.max(2, Math.round(rawHeight * 0.1)));
    const padY = Math.min(6, Math.max(1, Math.round(rawHeight * 0.08)));

    const x = Math.max(0, rawX - padX);
    const y = Math.max(0, rawY - padY);
    const right = Math.min(imageDimensions.width, rawX + rawWidth + padX);
    const bottom = Math.min(imageDimensions.height, rawY + rawHeight + padY);
    const width = right - x;
    const height = bottom - y;

    if (width <= 0 || height <= 0) {
      continue;
    }

    const rx = Math.min(6, Math.max(2, Math.round(rawHeight * 0.15)));
    boxes.push({ x, y, width, height, rx });
  }
  return boxes;
}

export const OCRLensOverlay: React.FC<OCRLensOverlayProps> = ({
  lines,
  imageDimensions,
  isActive,
  onCopyLine,
}) => {
  const rawMaskId = useId();
  const maskId = `ocr-spotlight-mask-${rawMaskId.replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const overlayRef = useRef<HTMLDivElement>(null);
  const copyButtonRef = useRef<HTMLButtonElement>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const selectionGenRef = useRef(0);
  const copiedGenRef = useRef<number | null>(null);
  const lastSelectionRef = useRef<SelectionSnapshot | null>(null);
  const [floatingButton, setFloatingButton] =
    useState<FloatingButtonState | null>(null);
  const [isCopied, setIsCopied] = useState(false);
  const isCopiedRef = useRef(false);
  const [copyError, setCopyError] = useState(false);

  const spotlightBoxes = useMemo(
    () => computeSpotlightBoxes(lines, imageDimensions),
    [lines, imageDimensions],
  );

  const clearCopyTimer = useCallback(() => {
    if (copyTimerRef.current) {
      clearTimeout(copyTimerRef.current);
      copyTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      clearCopyTimer();
    };
  }, [clearCopyTimer]);

  const setCopiedState = useCallback((copied: boolean) => {
    isCopiedRef.current = copied;
    setIsCopied(copied);
  }, []);

  useEffect(() => {
    if (!isActive) {
      clearCopyTimer();
      selectionGenRef.current += 1;
      copiedGenRef.current = null;
      lastSelectionRef.current = null;
      setCopiedState(false);
      setFloatingButton(null);
      setCopyError(false);
    }
  }, [isActive, clearCopyTimer, setCopiedState]);

  const handleSelectionUpdate = useCallback(
    (clientX?: number, clientY?: number) => {
      const selection = window.getSelection();
      const text = selection?.toString() || '';
      const trimmed = text.trim();

      if (
        !trimmed ||
        !isSelectionInsideOverlay(selection, overlayRef.current)
      ) {
        if (!isCopiedRef.current) {
          clearCopyTimer();
          selectionGenRef.current += 1;
          copiedGenRef.current = null;
          lastSelectionRef.current = null;
          setFloatingButton(null);
          setCopyError(false);
        }
        return;
      }

      const snapshot = getSelectionSnapshot(selection, trimmed);
      const selectionChanged = !isSameSelectionSnapshot(
        lastSelectionRef.current,
        snapshot,
      );

      // Retain timed dismissal and "Copied!" state when the copied selection has not changed
      if (
        !selectionChanged &&
        isCopiedRef.current &&
        copiedGenRef.current === selectionGenRef.current
      ) {
        return;
      }

      let posX = clientX;
      let posY = clientY;

      // Fallback coordinates if clientX/clientY are not available (e.g. keyboard selection)
      if (posX === undefined || posY === undefined) {
        if (selection && selection.rangeCount > 0) {
          try {
            const range = selection.getRangeAt(0);
            const rect =
              typeof range.getBoundingClientRect === 'function'
                ? range.getBoundingClientRect()
                : (range.commonAncestorContainer instanceof Element
                    ? range.commonAncestorContainer
                    : range.commonAncestorContainer.parentElement
                  )?.getBoundingClientRect();
            if (rect) {
              posX = rect.right;
              posY = rect.top;
            }
          } catch {
            // Ignore range calculation errors
          }
        }
      }

      if (posX !== undefined && posY !== undefined) {
        const clampedX = Math.max(60, Math.min(posX, window.innerWidth - 60));
        const clampedY = Math.max(
          48,
          Math.min(posY - 12, window.innerHeight - 40),
        );

        if (selectionChanged) {
          clearCopyTimer();
          selectionGenRef.current += 1;
          copiedGenRef.current = null;
          lastSelectionRef.current = snapshot;
          setCopiedState(false);
          setCopyError(false);
        }

        setFloatingButton({
          x: clampedX,
          y: clampedY,
          text: trimmed,
        });
      }
    },
    [clearCopyTimer, setCopiedState],
  );

  useEffect(() => {
    const handleDocumentSelectionChange = () => {
      const selection = window.getSelection();
      const trimmed = selection?.toString().trim() || '';
      if (
        !trimmed ||
        !isSelectionInsideOverlay(selection, overlayRef.current)
      ) {
        if (!isCopiedRef.current) {
          clearCopyTimer();
          selectionGenRef.current += 1;
          copiedGenRef.current = null;
          lastSelectionRef.current = null;
          setFloatingButton(null);
          setCopyError(false);
        }
        return;
      }
      handleSelectionUpdate();
    };

    const handleDocumentMouseUp = (e: MouseEvent) => {
      if (
        e.target instanceof Node &&
        copyButtonRef.current?.contains(e.target)
      ) {
        return;
      }
      handleSelectionUpdate(e.clientX, e.clientY);
    };

    document.addEventListener('selectionchange', handleDocumentSelectionChange);
    document.addEventListener('mouseup', handleDocumentMouseUp);
    return () => {
      document.removeEventListener(
        'selectionchange',
        handleDocumentSelectionChange,
      );
      document.removeEventListener('mouseup', handleDocumentMouseUp);
    };
  }, [handleSelectionUpdate, clearCopyTimer]);

  if (!isActive || !lines || lines.length === 0) {
    return null;
  }

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    // Prevent zoomable canvas panning while selecting text in Lens mode
    e.stopPropagation();
  };

  const handleMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    e.stopPropagation();
  };

  const handleOverlayMouseUp = (e: React.MouseEvent<HTMLDivElement>) => {
    handleSelectionUpdate(e.clientX, e.clientY);
  };

  const handleCopySelection = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();

    const textToCopy = floatingButton?.text;
    if (!textToCopy) return;

    const copyGeneration = selectionGenRef.current;
    clearCopyTimer();
    setCopyError(false);

    try {
      await navigator.clipboard.writeText(textToCopy);
      if (selectionGenRef.current !== copyGeneration) {
        return;
      }
      copiedGenRef.current = copyGeneration;
      setCopiedState(true);
      if (onCopyLine) {
        onCopyLine(textToCopy);
      }
      copyTimerRef.current = setTimeout(() => {
        if (selectionGenRef.current !== copyGeneration) {
          return;
        }
        copyTimerRef.current = null;
        copiedGenRef.current = null;
        setCopiedState(false);
        setFloatingButton(null);
      }, 1500);
    } catch (err) {
      console.error('Failed to copy selected text:', err);
      if (selectionGenRef.current !== copyGeneration) {
        return;
      }
      setCopiedState(false);
      setCopyError(true);
    }
  };

  return (
    <div
      ref={overlayRef}
      data-testid="ocr-lens-overlay"
      className="pointer-events-auto absolute inset-0 select-text selection:bg-sky-500/35 selection:text-transparent"
      onPointerDown={handlePointerDown}
      onMouseDown={handleMouseDown}
      onMouseUp={handleOverlayMouseUp}
      style={{
        width: `${imageDimensions.width}px`,
        height: `${imageDimensions.height}px`,
        userSelect: 'text',
      }}
    >
      {/* Darkened backdrop over non-textual areas with clear cutouts for detected text */}
      {spotlightBoxes.length > 0 && (
        <svg
          data-testid="ocr-spotlight-overlay"
          aria-hidden="true"
          className="animate-in fade-in pointer-events-none absolute inset-0 h-full w-full duration-200"
          viewBox={`0 0 ${imageDimensions.width} ${imageDimensions.height}`}
          preserveAspectRatio="none"
        >
          <defs>
            <mask id={maskId}>
              <rect
                x={0}
                y={0}
                width={imageDimensions.width}
                height={imageDimensions.height}
                fill="white"
              />
              {spotlightBoxes.map((box, idx) => (
                <rect
                  key={idx}
                  data-testid={`ocr-spotlight-cutout-${idx}`}
                  x={box.x}
                  y={box.y}
                  width={box.width}
                  height={box.height}
                  rx={box.rx}
                  ry={box.rx}
                  fill="black"
                />
              ))}
            </mask>
          </defs>
          <rect
            data-testid="ocr-spotlight-backdrop"
            x={0}
            y={0}
            width={imageDimensions.width}
            height={imageDimensions.height}
            fill="rgba(0, 0, 0, 0.4)"
            mask={`url(#${maskId})`}
          />
        </svg>
      )}
      {lines.map((line, idx) => {
        if (!line.box || line.box.length < 4) {
          return null;
        }

        const [x, y, width, height] = line.box;
        const targetWidth = Math.max(width, 1);
        let fontSize = Math.max(10, Math.min(Math.round(height * 0.85), 52));

        let measuredWidth = getTextWidth(line.text, fontSize);

        // If text overflows target width at standard height, scale down font size
        if (measuredWidth > targetWidth) {
          const fontScale = targetWidth / measuredWidth;
          fontSize = Math.max(10, Math.floor(fontSize * fontScale));
          measuredWidth = getTextWidth(line.text, fontSize);
        }

        // Scale continuous text run horizontally to match exact bounding box width
        // With normal letterSpacing, browser selection renders as a smooth, continuous solid blue highlight
        const scaleX =
          measuredWidth > 0
            ? Math.round((targetWidth / measuredWidth) * 1000) / 1000
            : 1;

        return (
          <div
            key={idx}
            data-testid={`ocr-line-${idx}`}
            onPointerDown={handlePointerDown}
            onMouseDown={handleMouseDown}
            className="absolute flex cursor-text items-center rounded-xs transition-colors select-text hover:bg-sky-500/10"
            style={{
              left: `${x}px`,
              top: `${y}px`,
              minWidth: `${Math.max(width + 4, 18)}px`,
              width: 'max-content',
              height: `${Math.max(height, 14)}px`,
              userSelect: 'text',
            }}
          >
            {/* Interactive Selectable Text: continuous solid selection highlight scaled to box width */}
            <span
              className="flex h-full w-full min-w-full flex-1 cursor-text items-center overflow-visible px-0 font-sans leading-none font-medium whitespace-nowrap select-text"
              style={{
                fontSize: `${fontSize}px`,
                transform: scaleX !== 1 ? `scaleX(${scaleX})` : undefined,
                transformOrigin: '0 50%',
                letterSpacing: 'normal',
                color: 'transparent',
                userSelect: 'text',
              }}
            >
              {line.text}
            </span>
          </div>
        );
      })}

      {/* Floating Copy Button at Pointer */}
      {floatingButton &&
        typeof document !== 'undefined' &&
        createPortal(
          <button
            ref={copyButtonRef}
            type="button"
            data-testid="ocr-pointer-copy-btn"
            className="animate-in fade-in zoom-in-95 fixed z-50 flex cursor-pointer items-center gap-1.5 rounded-full border border-sky-400/30 bg-neutral-900/95 px-3 py-1.5 text-xs font-medium text-white shadow-2xl backdrop-blur-md transition-transform duration-150 select-none hover:bg-neutral-800 active:scale-95"
            style={{
              left: `${floatingButton.x}px`,
              top: `${floatingButton.y}px`,
              transform: 'translate(-50%, -100%)',
            }}
            onMouseDown={(e) => {
              // Prevent clearing text selection when pressing the copy button
              e.preventDefault();
              e.stopPropagation();
            }}
            onClick={handleCopySelection}
            title={
              copyError
                ? 'Failed to copy. Click to retry.'
                : 'Copy selected text'
            }
          >
            {isCopied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                <span className="text-emerald-400">Copied!</span>
              </>
            ) : copyError ? (
              <>
                <AlertCircle className="h-3.5 w-3.5 text-rose-400" />
                <span className="text-rose-400">Copy failed - Retry</span>
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5 text-sky-400" />
                <span>Copy</span>
              </>
            )}
          </button>,
          document.body,
        )}
    </div>
  );
};
