import React, { useState, useRef, useEffect } from 'react';
import {
  ScanText,
  Copy,
  Check,
  X,
  Loader2,
  AlertCircle,
  RotateCcw,
} from 'lucide-react';
import { Button } from '@/components/ui/button';

interface OCRLensToolbarProps {
  isLoading: boolean;
  lineCount: number;
  fullText: string;
  onCloseLens: () => void;
  showThumbnails?: boolean;
  error?: string | null;
  onRetry?: () => void;
}

export const OCRLensToolbar: React.FC<OCRLensToolbarProps> = ({
  isLoading,
  lineCount,
  fullText,
  onCloseLens,
  showThumbnails = false,
  error = null,
  onRetry,
}) => {
  const [copiedAll, setCopiedAll] = useState(false);
  const [copyError, setCopyError] = useState(false);
  const feedbackTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (feedbackTimerRef.current) {
        clearTimeout(feedbackTimerRef.current);
      }
    };
  }, []);

  const handleCopyAll = async () => {
    if (!fullText) return;
    if (feedbackTimerRef.current) {
      clearTimeout(feedbackTimerRef.current);
    }
    setCopyError(false);
    try {
      await navigator.clipboard.writeText(fullText);
      setCopiedAll(true);
      feedbackTimerRef.current = setTimeout(() => setCopiedAll(false), 2000);
    } catch (err) {
      console.error('Failed to copy all text:', err);
      setCopiedAll(false);
      setCopyError(true);
      feedbackTimerRef.current = setTimeout(() => setCopyError(false), 2500);
    }
  };

  return (
    <div
      data-testid="ocr-lens-toolbar"
      className={`bg-background/90 animate-in fade-in slide-in-from-bottom-3 absolute ${
        showThumbnails ? 'bottom-48' : 'bottom-28'
      } left-1/2 z-40 flex -translate-x-1/2 items-center gap-2 rounded-full border px-3.5 py-1.5 shadow-xl backdrop-blur-md transition-all duration-300`}
    >
      {/* Lens Badge */}
      <div className="flex items-center gap-1.5 border-r pr-2 text-xs font-medium">
        {isLoading ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-500" />
        ) : (
          <ScanText className="h-3.5 w-3.5 text-sky-500" />
        )}
        <span className="text-foreground">Lens</span>
      </div>

      {/* Detection status */}
      <span
        className={`px-1 text-xs ${
          !isLoading && error
            ? 'text-destructive flex items-center gap-1'
            : 'text-muted-foreground'
        }`}
      >
        {isLoading ? (
          'Scanning image...'
        ) : error ? (
          <>
            <AlertCircle className="h-3.5 w-3.5 shrink-0" />
            <span>{error}</span>
          </>
        ) : lineCount > 0 ? (
          `${lineCount} ${lineCount === 1 ? 'block' : 'blocks'} detected`
        ) : (
          'No text detected'
        )}
      </span>

      {/* Retry Extraction Button */}
      {!isLoading && error && onRetry && (
        <Button
          size="sm"
          variant="secondary"
          className="h-7 gap-1.5 rounded-full px-3 text-xs"
          onClick={onRetry}
          title="Retry text extraction"
        >
          <RotateCcw className="h-3 w-3" />
          Retry
        </Button>
      )}

      {/* Copy All Button */}
      {!isLoading && !error && lineCount > 0 && (
        <Button
          size="sm"
          variant={
            copiedAll ? 'default' : copyError ? 'destructive' : 'secondary'
          }
          className={`h-7 gap-1.5 rounded-full px-3 text-xs transition-colors ${
            copiedAll ? 'bg-emerald-600 text-white hover:bg-emerald-700' : ''
          }`}
          onClick={handleCopyAll}
          title={
            copyError
              ? 'Failed to copy text. Click to retry.'
              : 'Copy all detected text from photo'
          }
        >
          {copiedAll ? (
            <>
              <Check className="h-3 w-3" />
              Copied!
            </>
          ) : copyError ? (
            <>
              <AlertCircle className="h-3 w-3" />
              Copy failed
            </>
          ) : (
            <>
              <Copy className="h-3 w-3" />
              Copy All
            </>
          )}
        </Button>
      )}

      {/* Close Lens */}
      <Button
        size="icon"
        variant="ghost"
        className="text-muted-foreground hover:text-foreground ml-1 h-6 w-6 rounded-full"
        onClick={onCloseLens}
        title="Exit Lens mode"
        aria-label="Exit Lens mode"
      >
        <X className="h-3 w-3" />
      </Button>
    </div>
  );
};
