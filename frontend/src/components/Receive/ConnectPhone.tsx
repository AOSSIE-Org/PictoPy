import React, { useEffect, useState } from 'react';
import { QRCodeSVG } from 'qrcode.react';
import { openUrl } from '@tauri-apps/plugin-opener';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { ReceiveSession } from '@/types/Receive';

const TIPS_AFTER_MS = 20_000;
const DOCS_URL =
  'https://aossie-org.github.io/PictoPy/overview/receiving-photos/';

interface ConnectPhoneProps {
  session: ReceiveSession;
}

/** Give it the session's id as its key, so every session starts afresh. */
export const ConnectPhone: React.FC<ConnectPhoneProps> = ({ session }) => {
  const [chosenIp, setChosenIp] = useState(session.urls[0]?.ip);
  const [isSlow, setIsSlow] = useState(false);
  const [hasNoBrowser, setHasNoBrowser] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setIsSlow(true), TIPS_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);

  const address =
    session.urls.find(({ ip }) => ip === chosenIp) ?? session.urls[0];

  if (!address) {
    return (
      <p className="py-6 text-sm" role="alert">
        This computer isn't connected to a network. Connect it to the Wi-Fi that
        your phone uses, and a QR code appears here.
      </p>
    );
  }

  return (
    <div className="grid gap-6 py-2 text-sm">
      {chosenIp !== undefined && address.ip !== chosenIp && (
        <p className="bg-muted rounded-md p-3 font-medium" role="alert">
          Your network changed. Scan this new QR code.
        </p>
      )}

      <div className="grid gap-6 sm:grid-cols-[auto_minmax(0,1fr)]">
        {/* Always on white: a QR code needs the light quiet zone to stay
            scannable in dark mode. */}
        <div className="mx-auto h-fit rounded-xl bg-white p-3 shadow-sm">
          <QRCodeSVG value={address.url} size={200} title="QR code" />
        </div>

        <ol className="grid h-fit list-decimal gap-4 pl-5">
          <li>Scan the QR code with your phone's camera.</li>
          <li>Open the link that your phone shows.</li>
          <li>
            Enter this code:
            <p
              className="mt-1 font-mono text-3xl font-semibold tracking-[0.4em]"
              data-testid="receive-code"
            >
              {session.code}
            </p>
          </li>
        </ol>
      </div>

      {session.urls.length > 1 && (
        <div className="grid gap-2">
          <p className="text-muted-foreground">
            This computer has more than one address. If your phone can't open
            the first, try another.
          </p>
          <div className="grid max-h-40 gap-1.5 overflow-y-auto pr-1">
            {session.urls.map((entry) => (
              <button
                key={entry.url}
                type="button"
                aria-pressed={entry.ip === address.ip}
                onClick={() => setChosenIp(entry.ip)}
                className={cn(
                  'flex w-full items-center justify-between rounded-md border px-3 py-2 text-left',
                  entry.ip === address.ip
                    ? 'border-primary bg-primary/5'
                    : 'border-border hover:bg-muted',
                )}
              >
                <span className="truncate font-medium">{entry.interface}</span>
                <span className="text-muted-foreground ml-3 shrink-0 font-mono text-xs">
                  {entry.ip}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {isSlow && (
        <div className="bg-muted grid gap-2 rounded-md p-3" role="status">
          <p className="font-medium">Can't connect?</p>
          <ul className="text-muted-foreground grid list-disc gap-1 pl-5">
            <li>
              Use the same Wi-Fi on both devices. Guest and public Wi-Fi often
              keep devices apart, and then your phone's hotspot works.
            </li>
            <li>
              Let PictoPy through the firewall. Windows and macOS ask you once:
              choose Allow. On Linux, open TCP port {new URL(address.url).port}.
            </li>
            <li>Turn off any VPN, on the phone and on this computer.</li>
            <li>
              If the page opened inside another app, open it in Safari or Chrome
              instead.
            </li>
          </ul>
          {hasNoBrowser ? (
            <p className="break-all">More help: {DOCS_URL}</p>
          ) : (
            <Button
              type="button"
              variant="link"
              className="h-auto w-fit p-0"
              onClick={() =>
                openUrl(DOCS_URL).catch(() => setHasNoBrowser(true))
              }
            >
              More help
            </Button>
          )}
        </div>
      )}
    </div>
  );
};
