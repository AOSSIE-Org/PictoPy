import React from 'react';
import { Loader2 } from 'lucide-react';
import { Progress } from '@/components/ui/progress';
import { useSidebar } from '@/components/ui/sidebar';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip';
import { useLibraryProcessingStatus } from '@/hooks/useLibraryProcessingStatus';

// Shown in the sidebar across routes while library tagging or indexing is active.
export const BackgroundTaskStatusBar: React.FC = () => {
  const { phase, percentage, semanticAvailable } = useLibraryProcessingStatus();
  const { state, isMobile } = useSidebar();

  if (phase === 'idle') return null;

  const step = (n: number) => (semanticAvailable ? `Step ${n} of 2: ` : '');
  const label =
    phase === 'tagging'
      ? `${step(1)}Tagging photos...`
      : 'Step 2 of 2: Indexing folders...';
  const roundedPercentage = Math.floor(percentage);

  if (state === 'collapsed' && !isMobile) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <div
            role="status"
            aria-live="polite"
            aria-label={`${label} ${roundedPercentage}%`}
            tabIndex={0}
            className="bg-muted mx-auto flex size-8 flex-col items-center justify-center rounded-md p-1"
          >
            <Loader2 className="text-primary h-3.5 w-3.5 shrink-0 animate-spin" />
            <span className="text-muted-foreground text-[9px] leading-none tabular-nums">
              {roundedPercentage}%
            </span>
          </div>
        </TooltipTrigger>
        <TooltipContent side="right">
          {label} ({roundedPercentage}%)
        </TooltipContent>
      </Tooltip>
    );
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className="bg-muted w-full rounded-md p-2 text-left"
    >
      <div className="flex items-center gap-2">
        <Loader2 className="text-primary h-4 w-4 shrink-0 animate-spin" />
        <span className="min-w-0 flex-1 truncate text-xs">{label}</span>
        <span className="text-muted-foreground text-xs tabular-nums">
          {roundedPercentage}%
        </span>
      </div>
      <Progress
        value={percentage}
        className="bg-background mt-2 h-1"
        indicatorClassName="bg-blue-500"
      />
    </div>
  );
};
