import userEvent from '@testing-library/user-event';
import { act, render, screen, within } from '@/test-utils';
import {
  acceptReceiveSession,
  createReceiveSession,
  declineReceiveSession,
  getReceiveSession,
  stopReceiveSession,
} from '@/api/api-functions';
import { openUrl } from '@tauri-apps/plugin-opener';
import {
  ReceiveFailReason,
  ReceiveFile,
  ReceiveSession,
  ReceiveState,
} from '@/types/Receive';
import { ReceiveDialog } from '../ReceiveDialog';

jest.mock('@/api/api-functions', () => ({
  acceptReceiveSession: jest.fn(),
  createReceiveSession: jest.fn(),
  declineReceiveSession: jest.fn(),
  getReceiveSession: jest.fn(),
  stopReceiveSession: jest.fn(),
}));

jest.mock('@tauri-apps/plugin-opener', () => ({
  openUrl: jest.fn(),
}));

const mockCreate = jest.mocked(createReceiveSession);
const mockGet = jest.mocked(getReceiveSession);
const mockAccept = jest.mocked(acceptReceiveSession);
const mockDecline = jest.mocked(declineReceiveSession);
const mockStop = jest.mocked(stopReceiveSession);
const mockOpenUrl = jest.mocked(openUrl);

const MB = 1024 * 1024;

const session = (changes: Partial<ReceiveSession> = {}): ReceiveSession => ({
  id: 's1',
  state: 'waiting_for_phone',
  expires_at: '2026-12-31T10:00:00+00:00',
  is_paused: false,
  code: '4821',
  urls: [
    {
      interface: 'Wi-Fi',
      ip: '192.168.1.5',
      url: 'http://192.168.1.5:52130/r/#tok',
    },
  ],
  device_name: null,
  file_count: null,
  total_bytes: null,
  bits_per_second: 0,
  files: [],
  ...changes,
});

const file = (
  name: string,
  changes: Partial<ReceiveFile> = {},
): ReceiveFile => ({
  name,
  size: 2 * MB,
  received: 2 * MB,
  state: 'saved',
  reason: null,
  ...changes,
});

const connected = (
  state: ReceiveState,
  changes: Partial<ReceiveSession> = {},
) =>
  session({
    state,
    code: null,
    urls: [],
    device_name: 'Pixel 8',
    file_count: 21,
    total_bytes: 84 * MB,
    ...changes,
  });

const answer = (data: ReceiveSession) => ({ success: true, data });

const wait = (ms: number) =>
  act(async () => {
    await jest.advanceTimersByTimeAsync(ms);
  });

/** Opens the dialog on a session that is in the given state. */
const open = async (data: ReceiveSession) => {
  mockCreate.mockResolvedValue(answer(data));
  mockGet.mockResolvedValue(answer(data));
  const onClose = jest.fn();
  const utils = render(<ReceiveDialog isOpen={true} onClose={onClose} />);
  await wait(10);
  return { ...utils, onClose };
};

/** What the backend says from now on. */
const change = async (data: ReceiveSession) => {
  mockGet.mockResolvedValue(answer(data));
  await wait(1010);
};

const click = async (name: string) => {
  const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
  await user.click(screen.getByRole('button', { name }));
  await wait(10);
};

const heading = () => screen.getByRole('heading').textContent;
const qrCode = () => screen.getByTitle('QR code').parentElement?.outerHTML;

beforeEach(() => {
  jest.useFakeTimers();
  for (const mock of [mockCreate, mockGet, mockAccept, mockDecline, mockStop]) {
    mock.mockReset();
  }
  // Closing the dialog, also at the end of a test, stops the session.
  mockStop.mockResolvedValue(answer(connected('stopped')));
  mockOpenUrl.mockReset().mockResolvedValue(undefined);
});

afterEach(() => {
  jest.useRealTimers();
});

describe('ReceiveDialog', () => {
  it('shows nothing and asks nothing while it is closed', async () => {
    render(<ReceiveDialog isOpen={false} onClose={jest.fn()} />);
    await wait(3000);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockCreate).not.toHaveBeenCalled();
  });

  it('leads from the QR code to the summary', async () => {
    await open(session());
    expect(heading()).toBe('Receive from phone');
    expect(screen.getByTitle('QR code')).toBeInTheDocument();
    expect(screen.getByText('4821')).toBeInTheDocument();
    expect(screen.queryByText(/more than one address/)).not.toBeInTheDocument();

    await change(connected('phone_connected'));
    expect(heading()).toBe('Pixel 8 is connected');

    await change(connected('awaiting_accept'));
    expect(heading()).toBe('Pixel 8 wants to send 21 files');
    expect(screen.getByText(/84\.0 MB in total/)).toBeInTheDocument();

    const receiving = connected('receiving');
    mockAccept.mockResolvedValue(answer(receiving));
    mockGet.mockResolvedValue(answer(receiving));
    await click('Accept');
    expect(mockAccept).toHaveBeenCalledWith('s1');
    expect(heading()).toBe('Receiving from Pixel 8');

    await change(connected('completed', { files: [file('IMG_1.jpg')] }));
    expect(heading()).toBe('All done');
    expect(screen.getByText('1 received')).toBeInTheDocument();
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Receive more' }),
    ).toBeInTheDocument();
  });

  it('asks about a single large file', async () => {
    await open(
      connected('awaiting_accept', { file_count: 1, total_bytes: 1024 * MB }),
    );
    expect(heading()).toBe('Pixel 8 wants to send 1 file');
    expect(screen.getByText(/^1\.0 GB in total/)).toBeInTheDocument();
  });

  describe('while waiting for a phone', () => {
    it('explains what to do, and mentions no warning', async () => {
      await open(session());
      expect(
        screen.getAllByRole('listitem').map((step) => step.textContent),
      ).toEqual([
        "Scan the QR code with your phone's camera.",
        'Open the link that your phone shows.',
        'Enter this code:4821',
      ]);
    });

    it('helps after 20 seconds, with the port for the firewall', async () => {
      await open(session());
      await wait(19_000);
      expect(screen.queryByText("Can't connect?")).not.toBeInTheDocument();

      await wait(1500);
      const tips = within(screen.getByRole('status'));
      expect(tips.getByText(/hotspot/)).toBeInTheDocument();
      expect(tips.getByText(/TCP port 52130/)).toBeInTheDocument();

      await click('More help');
      expect(mockOpenUrl).toHaveBeenCalledWith(
        expect.stringContaining('/receiving-photos/'),
      );
    });

    it('hands over the address of the help if no browser opens', async () => {
      await open(session());
      await wait(20_500);
      mockOpenUrl.mockRejectedValue(new Error('no browser'));
      await click('More help');
      expect(screen.getByText(/https:.*receiving-photos/)).toBeVisible();
    });

    it('lets the user try another address', async () => {
      const wifi = session().urls[0];
      const cable = {
        interface: 'Ethernet',
        ip: '10.0.0.4',
        url: 'http://10.0.0.4:52130/r/#tok',
      };
      await open(session({ urls: [wifi, cable] }));
      const first = qrCode();
      expect(
        screen.getByRole('button', { name: /Wi-Fi/, pressed: true }),
      ).toBeInTheDocument();

      await click('Ethernet 10.0.0.4');
      expect(qrCode()).not.toBe(first);
      expect(
        screen.getByRole('button', { name: /Ethernet/, pressed: true }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', { name: /Wi-Fi/, pressed: false }),
      ).toBeInTheDocument();
      expect(
        screen.queryByText(/Your network changed/),
      ).not.toBeInTheDocument();
    });

    it('shows a new QR code when the network changed', async () => {
      await open(session());
      const before = qrCode();
      const urls = [
        {
          interface: 'Wi-Fi',
          ip: '10.1.1.7',
          url: 'http://10.1.1.7:52130/r/#tok',
        },
      ];
      await change(session({ urls }));
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Your network changed. Scan this new QR code.',
      );
      expect(qrCode()).not.toBe(before);
    });

    it('says so when there is no network, and goes on once there is', async () => {
      await open(session({ urls: [] }));
      expect(screen.getByRole('alert')).toHaveTextContent(/isn't connected/);
      expect(screen.queryByTitle('QR code')).not.toBeInTheDocument();

      await change(session());
      expect(screen.getByTitle('QR code')).toBeInTheDocument();
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
  });

  it('turns the phone away', async () => {
    mockDecline.mockResolvedValue(answer(connected('declined')));
    await open(connected('awaiting_accept'));
    await click('Decline');
    expect(mockDecline).toHaveBeenCalledWith('s1');
    expect(heading()).toBe('You declined');
    expect(screen.getByText('Nothing was saved.')).toBeInTheDocument();
    // Where Decline was, for whoever clicks twice.
    expect(screen.getAllByRole('button')[0]).toHaveTextContent('Close');
  });

  describe('while files arrive', () => {
    const files = [
      file('IMG_1.jpg'),
      file('IMG_2.jpg', { state: 'duplicate' }),
      file('notes.txt', {
        state: 'failed',
        received: 0,
        reason: 'unsupported',
      }),
      file('clip.mp4', {
        size: 40 * MB,
        received: 10 * MB,
        state: 'uploading',
      }),
      file('big.mov', { size: 20 * MB, received: 20 * MB, state: 'saving' }),
    ];

    it('shows how far it is, and what is on its way', async () => {
      await open(connected('receiving', { files, total_bytes: 72 * MB }));
      expect(
        screen.getByText('3 of 21 files · 36.0 MB of 72.0 MB'),
      ).toBeInTheDocument();
      expect(screen.getByRole('progressbar').firstElementChild).toHaveStyle({
        transform: 'translateX(-50%)',
      });
      const rows = screen.getAllByRole('listitem');
      expect(rows.map((row) => row.textContent)).toEqual([
        'clip.mp425%',
        'big.movSaving',
      ]);
    });

    it.each([
      [0, ''],
      [50_000, ''],
      [4_260_000, ' · 4.3 Mbps'],
      [87_600_000, ' · 88 Mbps'],
    ])('shows %d bits per second as "%s"', async (bits_per_second, shown) => {
      const total_bytes = 72 * MB;
      await open(
        connected('receiving', { files, total_bytes, bits_per_second }),
      );
      expect(screen.getByText(/of 21 files/)).toHaveTextContent(
        new RegExp(`of 72\\.0 MB${shown}$`),
      );
    });

    it('says when the phone went quiet', async () => {
      await open(connected('receiving', { files, is_paused: true }));
      expect(heading()).toBe('Paused, waiting for Pixel 8');
    });

    it('can be stopped, and keeps what arrived', async () => {
      mockStop.mockResolvedValue(answer(connected('stopped', { files })));
      await open(connected('receiving', { files }));
      await click('Stop');
      expect(mockStop).toHaveBeenCalledWith('s1');
      expect(heading()).toBe('Receiving stopped');
      expect(screen.getByText(/is safe/)).toBeInTheDocument();
    });

    it('says when the backend is gone, and goes on when it is back', async () => {
      await open(connected('receiving', { files }));
      mockGet.mockRejectedValue(new Error('Network Error'));
      await wait(1010);
      expect(heading()).toBe("Lost the connection to PictoPy's backend");

      await change(connected('receiving', { files }));
      expect(heading()).toBe('Receiving from Pixel 8');
    });
  });

  describe('at the end', () => {
    it('sums up what happened, with a reason for every failure', async () => {
      const failed = (reason: ReceiveFailReason) => (name: string) =>
        file(name, { state: 'failed', reason });
      await open(
        connected('completed', {
          files: [
            file('IMG_1.jpg'),
            file('IMG_2.jpg'),
            file('IMG_3.jpg', { state: 'duplicate' }),
            ...['a.heic', 'b.heic', 'c.heic', 'd.heic', 'e.heic'].map(
              failed('unsupported'),
            ),
            ...['f.jpg', 'g.jpg', 'h.jpg'].map(failed('damaged')),
          ],
        }),
      );
      expect(
        screen.getByText('2 received · 1 already in PictoPy · 8 failed'),
      ).toBeInTheDocument();
      expect(
        screen.getAllByRole('listitem').map((row) => row.textContent),
      ).toEqual([
        "PictoPy can't open this type of filea.heic, b.heic, c.heic and 2 more",
        'Damaged on the wayf.jpg, g.jpg, h.jpg',
      ]);
    });

    it.each([
      ['stopped', 'Receiving stopped'],
      ['cancelled', 'The phone stopped sending'],
      ['disk_full', 'This computer is full'],
      ['expired', 'PictoPy stopped waiting'],
      ['wrong_code', 'Too many wrong codes'],
    ] as const)('says why it ended: %s', async (state, title) => {
      await open(connected(state));
      expect(heading()).toBe(title);
    });

    it('starts again with one click', async () => {
      await open(connected('wrong_code'));
      const next = session({ id: 's2', code: '1093' });
      mockCreate.mockResolvedValue(answer(next));
      mockGet.mockResolvedValue(answer(next));
      await click('Start again');
      expect(screen.getByText('1093')).toBeInTheDocument();
    });

    it('closes', async () => {
      const { onClose } = await open(connected('completed'));
      await userEvent
        .setup({ advanceTimers: jest.advanceTimersByTime })
        .click(screen.getByText('Close', { selector: 'button' }));
      expect(onClose).toHaveBeenCalled();
    });
  });

  it('keeps what it shows while it fades out', async () => {
    // There are no animations here, and without one it would be gone at once.
    const { getComputedStyle } = window;
    const styles = jest
      .spyOn(window, 'getComputedStyle')
      .mockImplementation((element) =>
        Object.defineProperty(getComputedStyle(element), 'animationName', {
          get: () => element.getAttribute('data-state'),
        }),
      );
    const { rerender } = await open(session());
    rerender(<ReceiveDialog isOpen={false} onClose={jest.fn()} />);
    await wait(100);
    styles.mockRestore();

    expect(mockStop).toHaveBeenCalledWith('s1');
    expect(screen.getByTitle('QR code')).toBeInTheDocument();
    expect(screen.getByRole('dialog')).toHaveClass('sm:max-w-2xl');
  });

  it('says why it could not start, and tries again', async () => {
    mockCreate.mockRejectedValue({
      isAxiosError: true,
      response: { data: { detail: { message: 'The folder is read-only' } } },
    });
    render(<ReceiveDialog isOpen={true} onClose={jest.fn()} />);
    await wait(10);
    expect(screen.getByText('The folder is read-only')).toBeInTheDocument();

    mockCreate.mockResolvedValue(answer(session()));
    await click('Try again');
    expect(screen.getByText('4821')).toBeInTheDocument();
  });

  it('stays open when the user clicks next to it', async () => {
    const { onClose } = await open(session());
    const overlay = document.querySelector('[data-slot="dialog-overlay"]');
    await userEvent
      .setup({ advanceTimers: jest.advanceTimersByTime, pointerEventsCheck: 0 })
      .click(overlay ?? document.body);
    expect(onClose).not.toHaveBeenCalled();
  });
});
