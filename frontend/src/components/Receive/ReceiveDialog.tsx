import React from 'react';
import { Loader2 } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Progress } from '@/components/ui/progress';
import { useReceiveSession } from '@/hooks/useReceiveSession';
import { cn } from '@/lib/utils';
import {
  ReceiveFailReason,
  ReceiveFile,
  ReceiveFileState,
  ReceiveSession,
  ReceiveState,
} from '@/types/Receive';
import { ConnectPhone } from './ConnectPhone';

interface ReceiveDialogProps {
  isOpen: boolean;
  onClose: () => void;
}

const SEND_THE_REST =
  'What has arrived is safe. To get the rest, start again. Nothing is sent twice.';

type Ending = Exclude<
  ReceiveState,
  'waiting_for_phone' | 'phone_connected' | 'awaiting_accept' | 'receiving'
>;

const ENDINGS: Record<Ending, { title: string; hint: string }> = {
  completed: {
    title: 'All done',
    hint: 'New photos and videos show up in your library in a moment.',
  },
  declined: { title: 'You declined', hint: 'Nothing was saved.' },
  stopped: { title: 'Receiving stopped', hint: SEND_THE_REST },
  cancelled: { title: 'The phone stopped sending', hint: SEND_THE_REST },
  disk_full: {
    title: 'This computer is full',
    hint: `Free up some space first. ${SEND_THE_REST}`,
  },
  expired: {
    title: 'PictoPy stopped waiting',
    hint: `Nothing happened for a long time. ${SEND_THE_REST}`,
  },
  wrong_code: {
    title: 'Too many wrong codes',
    hint: 'Start again to get a new QR code and a new code.',
  },
};

const REASONS: Record<ReceiveFailReason, string> = {
  unsupported: "PictoPy can't open this type of file",
  empty: 'The file is empty',
  too_large: 'The file is too large',
  not_accepted: 'More than you accepted',
  no_space: 'Not enough space on this computer',
  not_media: "The file can't be opened",
  too_many_pixels: 'Too many megapixels for PictoPy',
  damaged: 'Damaged on the way',
  cannot_save: "This computer couldn't save it",
  interrupted: 'Not sent completely',
};

// Of a thousand photos that fail for one reason, a few names are enough.
const NAMES_SHOWN = 3;

const formatCount = (count: number): string =>
  count === 1 ? '1 file' : `${count.toLocaleString()} files`;

const formatSize = (bytes: number): string =>
  bytes >= 1024 ** 3
    ? `${(bytes / 1024 ** 3).toFixed(1)} GB`
    : `${(bytes / 1024 ** 2).toFixed(1)} MB`;

/** In megabits, like the phone shows it and like the speed of any network. */
const formatSpeed = (bitsPerSecond: number): string => {
  const megabits = bitsPerSecond / 1_000_000;
  return `${megabits < 10 ? megabits.toFixed(1) : Math.round(megabits)} Mbps`;
};

const isActive = ({ state }: ReceiveFile): boolean =>
  state === 'uploading' || state === 'saving';

const ReceiveProgress: React.FC<{ session: ReceiveSession }> = ({
  session: { files, file_count, total_bytes, bits_per_second },
}) => {
  const total = total_bytes ?? 0;
  const received = files.reduce(
    (sum, file) => sum + (file.state === 'failed' ? file.size : file.received),
    0,
  );
  const finished = files.filter((file) => !isActive(file)).length;

  return (
    <div className="grid gap-3 text-sm">
      <Progress
        value={total && (received / total) * 100}
        className="bg-muted"
        aria-label="Received so far"
      />
      <p>
        {finished.toLocaleString()} of {formatCount(file_count ?? 0)} ·{' '}
        {formatSize(received)} of {formatSize(total)}
        {bits_per_second >= 100_000 && ` · ${formatSpeed(bits_per_second)}`}
      </p>
      {/* As high as the three files a phone sends at once, so that nothing
          below jumps. */}
      <ul className="text-muted-foreground grid min-h-17 content-start gap-1">
        {files.map(
          (file, index) =>
            isActive(file) && (
              <li key={index} className="flex justify-between gap-3">
                <span className="truncate">{file.name}</span>
                <span className="shrink-0">
                  {file.state === 'saving'
                    ? 'Saving'
                    : `${Math.floor((file.received / file.size) * 100)}%`}
                </span>
              </li>
            ),
        )}
      </ul>
    </div>
  );
};

const ReceiveSummary: React.FC<{ files: ReceiveFile[] }> = ({ files }) => {
  const count = (state: ReceiveFileState) =>
    files.filter((file) => file.state === state).length;
  const parts = [
    { count: count('saved'), label: 'received' },
    { count: count('duplicate'), label: 'already in PictoPy' },
    { count: count('failed'), label: 'failed' },
  ].filter((part) => part.count > 0);

  const namesByReason = new Map<string, string[]>();
  for (const { state, reason, name } of files) {
    if (state !== 'failed') continue;
    const text = REASONS[reason ?? 'cannot_save'];
    const names = namesByReason.get(text) ?? [];
    names.push(name);
    namesByReason.set(text, names);
  }

  if (parts.length === 0) return null;
  return (
    <div className="grid gap-3 text-sm">
      <p className="text-base font-medium">
        {parts
          .map((part) => `${part.count.toLocaleString()} ${part.label}`)
          .join(' · ')}
      </p>
      {namesByReason.size > 0 && (
        <ul className="bg-muted grid gap-2 rounded-md p-3">
          {[...namesByReason].map(([reason, names]) => (
            <li key={reason}>
              <p>{reason}</p>
              <p className="text-muted-foreground break-words">
                {names.slice(0, NAMES_SHOWN).join(', ')}
                {names.length > NAMES_SHOWN &&
                  ` and ${(names.length - NAMES_SHOWN).toLocaleString()} more`}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};

interface StepProps {
  title: string;
  description: string;
  children?: React.ReactNode;
  buttons?: React.ReactNode;
}

const Step: React.FC<StepProps> = ({
  title,
  description,
  children,
  buttons,
}) => (
  <>
    <DialogHeader aria-live="polite">
      <DialogTitle>{title}</DialogTitle>
      <DialogDescription>{description}</DialogDescription>
    </DialogHeader>
    {children}
    {buttons && <DialogFooter>{buttons}</DialogFooter>}
  </>
);

const Spinner = () => (
  <Loader2 className="text-primary mx-auto my-8 h-8 w-8 animate-spin" />
);

// Closing ends the session, and the dialog must not show that while it fades out.
const KeptWhileClosing = React.memo(
  ({ children }: { isOpen: boolean; children: React.ReactNode }) => children,
  (_previous, next) => !next.isOpen,
);

export const ReceiveDialog: React.FC<ReceiveDialogProps> = ({
  isOpen,
  onClose,
}) => {
  const receive = useReceiveSession(isOpen);
  const { session, isBusy } = receive;
  const device = session?.device_name ?? 'Your phone';

  const stopButton = (
    <Button
      type="button"
      variant="outline"
      className="text-destructive"
      onClick={receive.stop}
      disabled={isBusy}
    >
      Stop
    </Button>
  );

  const renderStep = () => {
    if (receive.startError) {
      return (
        <Step
          title="Could not start receiving"
          description={receive.startError}
          buttons={
            <Button type="button" onClick={receive.start}>
              Try again
            </Button>
          }
        />
      );
    }
    if (!session || receive.isStarting) {
      return (
        <Step
          title="Receive from phone"
          description="Getting a QR code ready for your phone."
        >
          <Spinner />
        </Step>
      );
    }
    if (receive.isLost) {
      return (
        <Step
          title="Lost the connection to PictoPy's backend"
          description="Trying again. If this message stays, restart PictoPy. Everything with a ✓ on your phone is safe."
        >
          <Spinner />
        </Step>
      );
    }

    switch (session.state) {
      case 'waiting_for_phone':
        return (
          <Step
            title="Receive from phone"
            description="Send photos and videos over your own Wi-Fi. Your phone needs no app, and nothing goes through the internet."
          >
            <ConnectPhone key={session.id} session={session} />
          </Step>
        );
      case 'phone_connected':
        return (
          <Step
            title={`${device} is connected`}
            description="Choose the photos and videos on your phone."
            buttons={stopButton}
          />
        );
      case 'awaiting_accept':
        return (
          <Step
            title={`${device} wants to send ${formatCount(session.file_count ?? 0)}`}
            description={`${formatSize(session.total_bytes ?? 0)} in total. They go into your PictoShare folder.`}
            buttons={
              <>
                <Button
                  type="button"
                  variant="outline"
                  onClick={receive.decline}
                  disabled={isBusy}
                >
                  Decline
                </Button>
                <Button
                  type="button"
                  onClick={receive.accept}
                  disabled={isBusy}
                >
                  Accept
                </Button>
              </>
            }
          />
        );
      case 'receiving':
        return (
          <Step
            title={
              session.is_paused
                ? `Paused, waiting for ${device}`
                : `Receiving from ${device}`
            }
            description={
              session.is_paused
                ? 'It continues by itself once the phone is unlocked and back on the Wi-Fi. If this computer changed its network, stop and start again.'
                : 'You can close this window. Keep the computer awake until everything has arrived.'
            }
            buttons={stopButton}
          >
            <ReceiveProgress session={session} />
          </Step>
        );
      default: {
        const { title, hint } = ENDINGS[session.state];
        return (
          <Step
            title={title}
            description={hint}
            buttons={
              <>
                {/* First, because this is where Decline was: a double click
                    there must not start again. */}
                <Button type="button" variant="outline" onClick={onClose}>
                  Close
                </Button>
                <Button type="button" onClick={receive.start}>
                  {session.state === 'completed'
                    ? 'Receive more'
                    : 'Start again'}
                </Button>
              </>
            }
          >
            <ReceiveSummary files={session.files} />
          </Step>
        );
      }
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={onClose}>
      <KeptWhileClosing isOpen={isOpen}>
        <DialogContent
          // Clicking back into PictoPy after using the phone must not end it.
          onInteractOutside={(event) => event.preventDefault()}
          className={cn(
            // Gone before its background, which could otherwise end up in
            // front of it when it is opened again right away.
            'max-h-[90vh] overflow-y-auto data-[state=closed]:duration-100',
            session?.state === 'waiting_for_phone'
              ? 'sm:max-w-2xl'
              : 'sm:max-w-md',
          )}
        >
          {renderStep()}
        </DialogContent>
      </KeptWhileClosing>
    </Dialog>
  );
};
