import userEvent from '@testing-library/user-event';
import { act, render, screen, waitFor } from '@/test-utils';
import { createShare, getShares, revokeShare } from '@/api/api-functions';
import { openUrl } from '@tauri-apps/plugin-opener';
import { startTunnel, stopTunnel, tunnelStatus } from '@/utils/tunnel';
import { Album } from '@/types/Album';
import { Share } from '@/types/Share';
import { ShareAlbumDialog } from '../ShareAlbumDialog';

jest.mock('@/api/api-functions', () => ({
  createShare: jest.fn(),
  revokeShare: jest.fn(),
  getShares: jest.fn(),
}));

jest.mock('@tauri-apps/plugin-opener', () => ({
  openUrl: jest.fn(),
}));

jest.mock('@/utils/tunnel', () => ({
  startTunnel: jest.fn(),
  stopTunnel: jest.fn(),
  tunnelStatus: jest.fn(),
}));

const mockCreateShare = createShare as jest.Mock;
const mockRevokeShare = revokeShare as jest.Mock;
const mockGetShares = getShares as jest.Mock;
const mockStartTunnel = startTunnel as jest.Mock;
const mockStopTunnel = stopTunnel as jest.Mock;
const mockTunnelStatus = tunnelStatus as jest.Mock;
const mockOpenUrl = openUrl as jest.Mock;

const internetToggle = () => screen.getByRole('radio', { name: /internet/i });

const album: Album = {
  id: 'a1',
  name: 'Trip to Goa',
  description: '',
  is_locked: false,
  image_count: 2,
  created_at: null,
  updated_at: null,
};

const share: Share = {
  token: 'tok-1',
  album_id: 'a1',
  album_name: 'Trip to Goa',
  image_count: 2,
  port: 52125,
  created_at: '2026-08-07T10:00:00+00:00',
  expires_at: null,
  is_protected: false,
  urls: [
    {
      interface: 'Wi-Fi',
      ip: '192.168.1.5',
      url: 'http://192.168.1.5:52125/s/tok-1',
    },
    {
      interface: 'Ethernet',
      ip: '10.0.0.4',
      url: 'http://10.0.0.4:52125/s/tok-1',
    },
  ],
};

const renderDialog = (existing: Share[] = [], onChanged = jest.fn()) =>
  render(
    <ShareAlbumDialog
      album={album}
      shares={existing}
      isOpen={true}
      onClose={jest.fn()}
      onChanged={onChanged}
    />,
  );

describe('ShareAlbumDialog', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockCreateShare.mockResolvedValue({ success: true, data: share });
    mockRevokeShare.mockResolvedValue({ success: true });
    mockGetShares.mockResolvedValue({ success: true, data: [] });
    mockStartTunnel.mockResolvedValue('https://abc123.lhr.life');
    mockStopTunnel.mockResolvedValue(undefined);
    mockTunnelStatus.mockResolvedValue(null);
    mockOpenUrl.mockResolvedValue(undefined);
  });

  describe('internet mode', () => {
    it('shares on the local network unless asked otherwise', async () => {
      const user = userEvent.setup();
      renderDialog();

      await user.click(screen.getByRole('button', { name: /start sharing/i }));

      await waitFor(() => expect(mockCreateShare).toHaveBeenCalled());
      expect(mockStartTunnel).not.toHaveBeenCalled();
    });

    it('asks for a password by default once the link leaves the network', async () => {
      const user = userEvent.setup();
      renderDialog();

      expect(
        screen.getByRole('switch', { name: /require a password/i }),
      ).not.toBeChecked();

      await user.click(internetToggle());

      expect(
        screen.getByRole('switch', { name: /require a password/i }),
      ).toBeChecked();
      expect(screen.getByText(/link leaves your network/i)).toBeInTheDocument();
      expect(
        screen.getByText(/fetch links automatically/i),
      ).toBeInTheDocument();
    });

    it('opens a tunnel and shows only that address', async () => {
      const user = userEvent.setup();
      renderDialog();

      await user.click(internetToggle());
      await user.click(
        screen.getByRole('switch', { name: /require a password/i }),
      );
      await user.click(screen.getByRole('button', { name: /start sharing/i }));

      await waitFor(() => expect(mockStartTunnel).toHaveBeenCalledWith(52125));
      expect(await screen.findByLabelText('Link')).toHaveValue(
        'https://abc123.lhr.life/s/tok-1',
      );
      // The LAN addresses would only work inside the house, so offering them
      // alongside the link the user asked for would be misleading.
      expect(screen.queryByText('192.168.1.5')).not.toBeInTheDocument();
    });

    it('undoes the share when no tunnel can be opened', async () => {
      const user = userEvent.setup();
      mockStartTunnel.mockRejectedValue('no provider answered.');
      renderDialog();

      await user.click(internetToggle());
      await user.click(
        screen.getByRole('switch', { name: /require a password/i }),
      );
      await user.click(screen.getByRole('button', { name: /start sharing/i }));

      expect(
        await screen.findByText(/could not open a connection/i),
      ).toBeInTheDocument();
      // Leaving a share the user did not get would be worse than none at all.
      await waitFor(() =>
        expect(mockRevokeShare).toHaveBeenCalledWith('tok-1'),
      );
      expect(screen.queryByLabelText('Link')).not.toBeInTheDocument();
    });

    it('points the help button at whichever mode is selected', async () => {
      const user = userEvent.setup();
      renderDialog();

      await user.click(
        screen.getByRole('button', { name: /how sharing works/i }),
      );
      expect(mockOpenUrl).toHaveBeenLastCalledWith(
        'https://aossie-org.github.io/PictoPy/overview/sharing-albums/',
      );

      await user.click(internetToggle());
      await user.click(
        screen.getByRole('button', { name: /how sharing works/i }),
      );
      // Someone weighing up internet mode should land on what it costs.
      expect(mockOpenUrl).toHaveBeenLastCalledWith(
        'https://aossie-org.github.io/PictoPy/overview/sharing-albums/#internet-mode',
      );
    });

    describe('existing tunnel restoration', () => {
      it('automatically selects internet mode when an existing tunnel is detected', async () => {
        mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
        renderDialog([]);

        await waitFor(() =>
          expect(internetToggle()).toHaveAttribute('aria-checked', 'true'),
        );
        expect(
          screen.getByText(/the link leaves your network/i),
        ).toBeInTheDocument();
      });

      it('automatically enables password protection and displays the password input', async () => {
        mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
        renderDialog([]);

        await waitFor(() =>
          expect(
            screen.getByRole('switch', { name: /require a password/i }),
          ).toBeChecked(),
        );
        expect(screen.getByLabelText('Password')).toBeInTheDocument();
      });

      it('submits the entered password to the sharing API', async () => {
        const user = userEvent.setup();
        mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
        renderDialog([]);

        await waitFor(() =>
          expect(screen.getByLabelText('Password')).toBeInTheDocument(),
        );

        await user.type(screen.getByLabelText('Password'), 'tunnel-secret-123');
        await user.click(
          screen.getByRole('button', { name: /start sharing/i }),
        );

        await waitFor(() => expect(mockCreateShare).toHaveBeenCalled());
        expect(mockCreateShare).toHaveBeenCalledWith('a1', {
          expires_in_minutes: 1440,
          password: 'tunnel-secret-123',
        });
      });

      it('prevents submission when password protection is active and no password was provided', async () => {
        const user = userEvent.setup();
        mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
        renderDialog([]);

        await waitFor(() =>
          expect(screen.getByLabelText('Password')).toBeInTheDocument(),
        );

        await user.click(
          screen.getByRole('button', { name: /start sharing/i }),
        );

        expect(
          await screen.findByText(/at least 4 characters/i),
        ).toBeInTheDocument();
        expect(mockCreateShare).not.toHaveBeenCalled();
      });

      it('preserves local sharing compatibility when switching back to local mode', async () => {
        const user = userEvent.setup();
        mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
        renderDialog([]);

        await waitFor(() =>
          expect(internetToggle()).toHaveAttribute('aria-checked', 'true'),
        );

        await user.click(screen.getByRole('radio', { name: /this network/i }));
        expect(
          screen.getByRole('switch', { name: /require a password/i }),
        ).not.toBeChecked();
        expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();

        await user.click(
          screen.getByRole('button', { name: /start sharing/i }),
        );

        await waitFor(() => expect(mockCreateShare).toHaveBeenCalled());
        expect(mockCreateShare).toHaveBeenCalledWith('a1', {
          expires_in_minutes: 1440,
        });
        expect(mockStartTunnel).not.toHaveBeenCalled();
      });

      it('maintains normal sharing behaviour when no existing tunnel is found', async () => {
        mockTunnelStatus.mockResolvedValue(null);
        renderDialog([]);

        expect(
          screen.getByRole('radio', { name: /this network/i }),
        ).toHaveAttribute('aria-checked', 'true');
        expect(internetToggle()).toHaveAttribute('aria-checked', 'false');
        expect(
          screen.getByRole('switch', { name: /require a password/i }),
        ).not.toBeChecked();
        expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
      });
    });

    // Failing quietly would leave nothing on screen and no way to reach the
    // page, which is how a missing capability presented in the running app.
    it('hands over the address when the browser cannot be opened', async () => {
      const user = userEvent.setup();
      mockOpenUrl.mockRejectedValue(new Error('opener.open_url not allowed'));
      const { store } = renderDialog();

      await user.click(
        screen.getByRole('button', { name: /how sharing works/i }),
      );

      await waitFor(() =>
        expect(store.getState().infoDialog.isOpen).toBe(true),
      );
      expect(store.getState().infoDialog.message).toContain(
        'https://aossie-org.github.io/PictoPy/overview/sharing-albums/',
      );
    });

    it('does not claim the album was withdrawn when undoing it failed', async () => {
      const user = userEvent.setup();
      mockStartTunnel.mockRejectedValue('no provider answered.');
      mockRevokeShare.mockRejectedValue(new Error('backend unreachable'));
      renderDialog();

      await user.click(internetToggle());
      await user.click(
        screen.getByRole('switch', { name: /require a password/i }),
      );
      await user.click(screen.getByRole('button', { name: /start sharing/i }));

      // The share is live on the local network; saying otherwise would send the
      // user away believing nothing is being served.
      expect(
        await screen.findByText(/still being shared on this network/i),
      ).toBeInTheDocument();
    });

    it('restores internet mode when a tunnel is already running', async () => {
      const user = userEvent.setup();
      mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
      renderDialog([share]);

      await waitFor(() =>
        expect(screen.getByLabelText('Link')).toHaveValue(
          'https://abc123.lhr.life/s/tok-1',
        ),
      );
      await user.click(
        screen.getByRole('button', { name: /how sharing works/i }),
      );

      // Showing an internet link while the help explains local sharing would
      // describe the wrong thing entirely.
      expect(mockOpenUrl).toHaveBeenLastCalledWith(
        'https://aossie-org.github.io/PictoPy/overview/sharing-albums/#internet-mode',
      );
    });

    it('reports a tunnel that would not close', async () => {
      const user = userEvent.setup();
      mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
      // The wording the Rust command actually produces on a failed kill.
      mockStopTunnel.mockRejectedValue(
        new Error(
          'could not stop the tunnel (ssh pid 900 may still be running): access denied',
        ),
      );
      const { store } = renderDialog([share]);

      await user.click(screen.getByRole('button', { name: /stop sharing/i }));

      // usePictoMutation retries twice with a delay before it reports failure.
      await waitFor(
        () => expect(store.getState().infoDialog.variant).toBe('error'),
        { timeout: 5000 },
      );
      expect(store.getState().infoDialog.message).toMatch(
        /may still be running/i,
      );
    });

    // The status lookup fired on open can resolve after a tunnel has been
    // opened. Applying its stale answer would drop the address just obtained
    // and quietly fall back to the local ones.
    it('keeps a new tunnel when a slow status lookup answers late', async () => {
      const user = userEvent.setup();
      let settleStatus: (value: string | null) => void = () => undefined;
      mockTunnelStatus.mockReturnValueOnce(
        new Promise<string | null>((resolve) => {
          settleStatus = resolve;
        }),
      );
      renderDialog();

      await user.click(internetToggle());
      await user.click(
        screen.getByRole('switch', { name: /require a password/i }),
      );
      await user.click(screen.getByRole('button', { name: /start sharing/i }));
      await waitFor(() => expect(mockStartTunnel).toHaveBeenCalled());

      await screen.findByLabelText('Link');
      settleStatus(null);
      // Flush the stale answer through before asserting, or this passes simply
      // by looking too early.
      await act(async () => undefined);

      expect(screen.getByLabelText('Link')).toHaveValue(
        'https://abc123.lhr.life/s/tok-1',
      );
    });

    it('closes the tunnel when the share is stopped', async () => {
      const user = userEvent.setup();
      mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
      renderDialog([share]);

      await waitFor(() =>
        expect(screen.getByLabelText('Link')).toHaveValue(
          'https://abc123.lhr.life/s/tok-1',
        ),
      );
      await user.click(screen.getByRole('button', { name: /stop sharing/i }));

      await waitFor(() => expect(mockStopTunnel).toHaveBeenCalled());
    });
  });

  it('shares without a password by default', async () => {
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('button', { name: /start sharing/i }));

    await waitFor(() => expect(mockCreateShare).toHaveBeenCalled());
    expect(mockCreateShare).toHaveBeenCalledWith('a1', {
      expires_in_minutes: 1440,
    });
  });

  it('sends the password when one is asked for', async () => {
    const user = userEvent.setup();
    renderDialog();

    await user.click(
      screen.getByRole('switch', { name: /require a password/i }),
    );
    await user.type(screen.getByLabelText('Password'), ' beach-house ');
    await user.click(screen.getByRole('button', { name: /start sharing/i }));

    await waitFor(() => expect(mockCreateShare).toHaveBeenCalled());
    expect(mockCreateShare).toHaveBeenCalledWith('a1', {
      expires_in_minutes: 1440,
      password: ' beach-house ',
    });
  });

  it('refuses a password the backend would reject', async () => {
    const user = userEvent.setup();
    renderDialog();

    await user.click(
      screen.getByRole('switch', { name: /require a password/i }),
    );
    await user.type(screen.getByLabelText('Password'), 'ab');
    await user.click(screen.getByRole('button', { name: /start sharing/i }));

    expect(
      await screen.findByText(/at least 4 characters/i),
    ).toBeInTheDocument();
    expect(mockCreateShare).not.toHaveBeenCalled();
  });

  it('drops the expiry when the share should last until stopped', async () => {
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('radio', { name: /until i stop it/i }));
    await user.click(screen.getByRole('button', { name: /start sharing/i }));

    await waitFor(() => expect(mockCreateShare).toHaveBeenCalledWith('a1', {}));
  });

  it('shows the link once the share exists', async () => {
    renderDialog([share]);

    expect(screen.getByLabelText('Link')).toHaveValue(
      'http://192.168.1.5:52125/s/tok-1',
    );
  });

  it('switches the link to another address', async () => {
    const user = userEvent.setup();
    renderDialog([share]);

    await user.click(screen.getByRole('button', { name: /ethernet/i }));

    expect(screen.getByLabelText('Link')).toHaveValue(
      'http://10.0.0.4:52125/s/tok-1',
    );
  });

  it('says so when the machine has no network address', () => {
    renderDialog([{ ...share, urls: [] }]);

    expect(
      screen.getByText(/no local network address was found/i),
    ).toBeInTheDocument();
  });

  it('revokes the share and tells the parent', async () => {
    const user = userEvent.setup();
    const onChanged = jest.fn();
    renderDialog([share], onChanged);

    await user.click(screen.getByRole('button', { name: /stop sharing/i }));

    await waitFor(() => expect(mockRevokeShare).toHaveBeenCalledWith('tok-1'));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it('refreshes the share list when opened, in case one expired meanwhile', () => {
    const onChanged = jest.fn();
    renderDialog([share], onChanged);

    expect(onChanged).toHaveBeenCalled();
  });

  // An expired share is already gone from the backend, so revoking it 404s.
  // That must not stop the tunnel from closing or the dialog from reporting
  // failure.
  it('treats a share that already expired as stopped and still closes the tunnel', async () => {
    const user = userEvent.setup();
    mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
    mockRevokeShare.mockRejectedValue(
      Object.assign(new Error('Not Found'), {
        isAxiosError: true,
        response: { status: 404 },
      }),
    );
    renderDialog([share]);

    await user.click(screen.getByRole('button', { name: /stop sharing/i }));

    await waitFor(() => expect(mockStopTunnel).toHaveBeenCalled());
  });

  it('still reports a revoke that failed for another reason', async () => {
    const user = userEvent.setup();
    // 409 because the mutation retries any other failure, and those retries
    // would leak into the next test's call counts.
    mockRevokeShare.mockRejectedValue(
      Object.assign(new Error('boom'), {
        isAxiosError: true,
        response: { status: 409 },
      }),
    );
    const { store } = renderDialog([share]);

    await user.click(screen.getByRole('button', { name: /stop sharing/i }));

    await waitFor(() => expect(mockRevokeShare).toHaveBeenCalled());
    await waitFor(() =>
      expect(store.getState().infoDialog).toMatchObject({
        isOpen: true,
        title: 'Error',
        variant: 'error',
      }),
    );
    expect(mockStopTunnel).not.toHaveBeenCalled();
  });

  // One tunnel serves every album, so another album's live share keeps it up.
  it('leaves the tunnel open while another album is still shared', async () => {
    const user = userEvent.setup();
    mockTunnelStatus.mockResolvedValue('https://abc123.lhr.life');
    mockGetShares.mockResolvedValue({
      success: true,
      data: [{ ...share, token: 'other', album_id: 'album-2' }],
    });
    renderDialog([share]);

    await user.click(screen.getByRole('button', { name: /stop sharing/i }));

    await waitFor(() => expect(mockRevokeShare).toHaveBeenCalledWith('tok-1'));
    await waitFor(() => expect(mockGetShares).toHaveBeenCalled());
    expect(mockStopTunnel).not.toHaveBeenCalled();
  });

  // Creating a share leaves earlier ones valid, so stopping has to take down
  // every token or the album stays reachable after the UI says it stopped.
  it('stops every share the album has, not just the newest', async () => {
    const user = userEvent.setup();
    const older: Share = { ...share, token: 'tok-0' };
    renderDialog([share, older]);

    await user.click(screen.getByRole('button', { name: /stop sharing/i }));

    await waitFor(() => expect(mockRevokeShare).toHaveBeenCalledTimes(2));
    expect(mockRevokeShare).toHaveBeenCalledWith('tok-1');
    expect(mockRevokeShare).toHaveBeenCalledWith('tok-0');
  });

  it('stops the share it just created along with any earlier one', async () => {
    const user = userEvent.setup();
    const older: Share = { ...share, token: 'tok-0' };
    mockCreateShare.mockResolvedValue({
      success: true,
      data: { ...share, token: 'tok-new' },
    });
    const { rerender } = renderDialog([]);

    await user.click(screen.getByRole('button', { name: /start sharing/i }));
    await screen.findByLabelText('Link');

    // What the parent does after the refetch: it hands down the shares the
    // backend knows about, which need not yet include the one just made.
    rerender(
      <ShareAlbumDialog
        album={album}
        shares={[older]}
        isOpen={true}
        onClose={jest.fn()}
        onChanged={jest.fn()}
      />,
    );

    await user.click(screen.getByRole('button', { name: /stop sharing/i }));

    await waitFor(() => expect(mockRevokeShare).toHaveBeenCalledTimes(2));
    expect(mockRevokeShare).toHaveBeenCalledWith('tok-new');
    expect(mockRevokeShare).toHaveBeenCalledWith('tok-0');
  });
});
