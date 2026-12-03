import React, { useState, useEffect, useCallback, useRef } from 'react';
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

export const OCRLensOverlay: React.FC<OCRLensOverlayProps> = ({
  lines,
  imageDimensions,
  isActive,
  onCopyLine,
}) => {
  const overlayRef = useRef<HTMLDivElement>(null);
  const copyButtonRef = useRef<HTMLButtonElement>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const selectionGenRef = useRef(0);
  const copiedGenRef = useRef<number | null>(null);
  const lastSelectionRef = useRef<SelectionSnapshot | null>(null);
  const [floatingButton, setFloatingButton] =
    useState<FloatingButtonState | null>(null);
  const [isCopied, setIsCopied] = useState(false);
  const [copyError, setCopyError] = useState(false);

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

  useEffect(() => {
    if (!isActive) {
      clearCopyTimer();
      selectionGenRef.current += 1;
      copiedGenRef.current = null;
      lastSelectionRef.current = null;
      setFloatingButton(null);
      setIsCopied(false);
      setCopyError(false);
    }
  }, [isActive, clearCopyTimer]);

  const handleSelectionUpdate = useCallback(
    (clientX?: number, clientY?: number) => {
      const selection = window.getSelection();
      const text = selection?.toString() || '';
      const trimmed = text.trim();

      if (
        !trimmed ||
        !isSelectionInsideOverlay(selection, overlayRef.current)
      ) {
        if (!isCopied) {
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
        isCopied &&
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
          setIsCopied(false);
          setCopyError(false);
        }

        setFloatingButton({
          x: clampedX,
          y: clampedY,
          text: trimmed,
        });
      }
    },
    [isCopied, clearCopyTimer],
  );

  useEffect(() => {
    const handleDocumentSelectionChange = () => {
      const selection = window.getSelection();
      const trimmed = selection?.toString().trim() || '';
      if (
        !trimmed ||
        !isSelectionInsideOverlay(selection, overlayRef.current)
      ) {
        if (!isCopied) {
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
  }, [isCopied, handleSelectionUpdate, clearCopyTimer]);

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
      setIsCopied(true);
      if (onCopyLine) {
        onCopyLine(textToCopy);
      }
      copyTimerRef.current = setTimeout(() => {
        if (selectionGenRef.current !== copyGeneration) {
          return;
        }
        copyTimerRef.current = null;
        copiedGenRef.current = null;
        setIsCopied(false);
        setFloatingButton(null);
      }, 1500);
    } catch (err) {
      console.error('Failed to copy selected text:', err);
      if (selectionGenRef.current !== copyGeneration) {
        return;
      }
      setIsCopied(false);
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
      {lines.map((line, idx) => {
        if (!line.box || line.box.length < 4) {
          return null;
        }

        const [x, y, width, height] = line.box;
        const targetWidth = Math.max(width, 12);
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
