import React from 'react';

import { cn } from '@/lib/utils';

// Pixel wavefront: the 650ms cycle is shorter than the sweep, so two fronts are always in flight.
const DELAYS = Array.from({ length: 9 }, (_, i) => {
  const row = Math.floor(i / 3);
  const col = i % 3;
  return (col + Math.abs(row - 1)) * 90;
});

export const ProcessingLoader: React.FC<{
  label?: string;
  percentage?: number;
  showDetails?: boolean;
  children?: React.ReactNode;
}> = ({ label = 'Processing', percentage, showDetails = true, children }) => (
  <span
    className="flex min-w-0 items-center gap-3"
    role={showDetails ? undefined : 'status'}
    aria-label={showDetails ? undefined : label}
  >
    <span
      aria-hidden="true"
      className="grid shrink-0 grid-cols-[repeat(3,4px)] gap-[1.5px]"
    >
      {DELAYS.map((delay, index) => (
        <span
          key={index}
          className="bg-foreground size-[4px] rounded-[1px]"
          style={{
            opacity: 0.15,
            animation: `pixel-on 650ms ease-in-out ${delay}ms infinite`,
          }}
        />
      ))}
    </span>
    {showDetails && (
      <span className={cn('flex min-w-0 flex-col gap-1', children && 'w-36')}>
        <span
          role="status"
          aria-live="polite"
          aria-atomic="true"
          className="flex items-baseline justify-between gap-2"
        >
          <span
            className="w-fit bg-clip-text text-[13px] font-medium text-transparent"
            style={{
              backgroundImage:
                'linear-gradient(90deg, var(--muted-foreground) 35%, var(--foreground) 50%, var(--muted-foreground) 65%)',
              backgroundSize: '200% 100%',
              animation: 'shimmer-text 1.4s linear infinite',
            }}
          >
            {label}
          </span>
          {percentage !== undefined && (
            <span className="text-muted-foreground text-[13px] font-medium tabular-nums">
              {percentage}%
            </span>
          )}
        </span>
        {children}
      </span>
    )}
  </span>
);
