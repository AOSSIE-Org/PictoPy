import { render, screen, waitFor } from '@/test-utils';
import userEvent from '@testing-library/user-event';
import { act } from '@testing-library/react';

import UserPreferencesCard from '../UserPreferencesCard';
import type { MemoriesPreferences } from '@/api/api-functions/user_preferences';
import type { FaceScanStatus } from '@/api/api-functions/videos';
import {
  isPermissionGranted,
  requestPermission,
} from '@tauri-apps/plugin-notification';

const mockIsPermissionGranted = jest.mocked(isPermissionGranted);
const mockRequestPermission = jest.mocked(requestPermission);

const mockUpdateMemoriesPreferences = jest.fn().mockResolvedValue(undefined);
const mockToggleVideoFaceDetection = jest.fn().mockResolvedValue(undefined);
const mockStartVideoFaceScan = jest.fn();
const mockGetVideoFaceScanStatus = jest.fn();
let mockVideoFaceDetection = false;
let mockMemories: MemoriesPreferences;
let mockIsUpdating = false;

const scanStatus = (
  status: Omit<FaceScanStatus, 'running' | 'failed'> & Partial<FaceScanStatus>,
) => ({
  success: true,
  message: 'ok',
  data: { running: false, failed: false, ...status },
});

jest.mock('@/api/api-functions', () => ({
  purgeVideoFrameCache: jest.fn().mockResolvedValue({ bytes_reclaimed: 0 }),
  startVideoFaceScan: () => mockStartVideoFaceScan(),
  getVideoFaceScanStatus: () => mockGetVideoFaceScanStatus(),
}));

jest.mock('@/hooks/useUserPreferences', () => ({
  useUserPreferences: () => ({
    preferences: {
      YOLO_model_size: 'nano',
      GPU_Acceleration: false,
      Video_Frame_Interval: 5,
      Video_Face_Detection: mockVideoFaceDetection,
      memories: mockMemories,
    },
    memoriesPreferences: mockMemories,
    isLoading: false,
    updateYoloModelSize: jest.fn().mockResolvedValue(undefined),
    toggleGpuAcceleration: jest.fn().mockResolvedValue(undefined),
    updateVideoFrameInterval: jest.fn().mockResolvedValue(undefined),
    toggleVideoFaceDetection: mockToggleVideoFaceDetection,
    updateMemoriesPreferences: mockUpdateMemoriesPreferences,
    refetch: jest.fn().mockResolvedValue(undefined),
    isUpdating: mockIsUpdating,
  }),
}));

const memoriesWith = (
  overrides: Partial<MemoriesPreferences> = {},
): MemoriesPreferences => ({
  enabled: true,
  notifications_enabled: false,
  story_music_enabled: false,
  slide_duration_seconds: 5,
  min_images: 5,
  max_images: 30,
  weights: {
    favourite: 0.22,
    known_people: 0.2,
    event_strength: 0.18,
    face_presence: 0.12,
    semantic_confidence: 0.1,
    gps_novelty: 0.1,
    in_album: 0.08,
  },
  ...overrides,
});

/** Expand the collapsible group; its controls are not mounted until then. */
const openPanel = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(
    screen.getByRole('button', { name: /Control how memories are generated/i }),
  );
};

const trigger = (id: string) =>
  document.getElementById(id) as HTMLButtonElement;

const choose = async (
  user: ReturnType<typeof userEvent.setup>,
  id: string,
  option: RegExp,
) => {
  await user.click(trigger(id));
  await user.click(screen.getByRole('menuitem', { name: option }));
};

beforeEach(() => {
  mockUpdateMemoriesPreferences.mockClear();
  mockIsPermissionGranted.mockReset().mockResolvedValue(true);
  mockRequestPermission.mockReset().mockResolvedValue('granted');
  mockMemories = memoriesWith();
  mockIsUpdating = false;
  mockVideoFaceDetection = false;
  mockStartVideoFaceScan
    .mockReset()
    .mockResolvedValue(scanStatus({ total: 9, scanned: 0, pending: 9 }));
  mockGetVideoFaceScanStatus
    .mockReset()
    .mockResolvedValue(scanStatus({ total: 9, scanned: 0, pending: 9 }));
});

describe('UserPreferencesCard memories panel', () => {
  it('sends the toggles as patches', async () => {
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await user.click(
      screen.getByRole('switch', { name: /Generate Memories/i }),
    );
    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      enabled: false,
    });
  });

  it('locks notifications behind the generate toggle', async () => {
    mockMemories = memoriesWith({ enabled: false });
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    // Alerting about memories that are never generated is a dead control.
    expect(
      screen.getByRole('switch', { name: /Desktop Notifications/i }),
    ).toBeDisabled();
  });

  it('asks the OS for permission when notifications are turned on', async () => {
    mockIsPermissionGranted.mockResolvedValue(false);
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await user.click(
      screen.getByRole('switch', { name: /Desktop Notifications/i }),
    );

    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      notifications_enabled: true,
    });
    expect(mockRequestPermission).toHaveBeenCalled();
  });

  it('does not ask again once permission is held', async () => {
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await user.click(
      screen.getByRole('switch', { name: /Desktop Notifications/i }),
    );

    expect(mockIsPermissionGranted).toHaveBeenCalled();
    expect(mockRequestPermission).not.toHaveBeenCalled();
  });

  it('turns notifications off without touching the OS', async () => {
    mockMemories = memoriesWith({ notifications_enabled: true });
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await user.click(
      screen.getByRole('switch', { name: /Desktop Notifications/i }),
    );

    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      notifications_enabled: false,
    });
    expect(mockIsPermissionGranted).not.toHaveBeenCalled();
  });

  // A refused or unavailable prompt is the OS having the last word, not a
  // reason to lose the preference the user just set.
  it('keeps the preference when the permission call fails', async () => {
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    mockIsPermissionGranted.mockRejectedValue(new Error('unavailable'));
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await user.click(
      screen.getByRole('switch', { name: /Desktop Notifications/i }),
    );

    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      notifications_enabled: true,
    });
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });

  it('keeps the preference when the prompt itself is refused', async () => {
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    mockIsPermissionGranted.mockResolvedValue(false);
    mockRequestPermission.mockRejectedValue(new Error('refused'));
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await user.click(
      screen.getByRole('switch', { name: /Desktop Notifications/i }),
    );

    expect(mockRequestPermission).toHaveBeenCalled();
    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      notifications_enabled: true,
    });
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });

  it('raises the maximum when a larger minimum is chosen', async () => {
    // Reachable only from values the old sliders allowed; the dropdown
    // options alone cannot put min above max.
    mockMemories = memoriesWith({ min_images: 2, max_images: 5 });
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await choose(user, 'memories-min', /^8 photos$/);

    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      min_images: 8,
      max_images: 8,
    });
  });

  it('lowers the minimum when a smaller maximum is chosen', async () => {
    mockMemories = memoriesWith({ min_images: 40, max_images: 50 });
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await choose(user, 'memories-max', /^20 photos$/);

    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      max_images: 20,
      min_images: 20,
    });
  });

  it('leaves a valid pair alone', async () => {
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await choose(user, 'memories-min', /^3 photos$/);

    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      min_images: 3,
      max_images: 30,
    });
  });

  it('shows a stored value that is not one of the options', async () => {
    mockMemories = memoriesWith({
      slide_duration_seconds: 12,
      min_images: 40,
      max_images: 50,
    });
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    expect(trigger('memories-duration')).toHaveTextContent('12s');
    expect(trigger('memories-min')).toHaveTextContent('40 photos');
    expect(trigger('memories-max')).toHaveTextContent('50 photos');
  });

  it('sends the chosen slide duration', async () => {
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    await choose(user, 'memories-duration', /^7 seconds$/);

    expect(mockUpdateMemoriesPreferences).toHaveBeenCalledWith({
      slide_duration_seconds: 7,
    });
  });

  it('disables every control while a save is pending', async () => {
    mockIsUpdating = true;
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openPanel(user);

    expect(
      screen.getByRole('switch', { name: /Generate Memories/i }),
    ).toBeDisabled();
    expect(
      screen.getByRole('switch', { name: /Desktop Notifications/i }),
    ).toBeDisabled();
    expect(trigger('memories-duration')).toBeDisabled();
    expect(trigger('memories-min')).toBeDisabled();
    expect(trigger('memories-max')).toBeDisabled();
  });
});

describe('UserPreferencesCard video face detection', () => {
  const openVideoPanel = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(
      screen.getByRole('button', { name: /Control how videos are sampled/i }),
    );
  };

  it('turns finding people in videos on from the video settings', async () => {
    mockVideoFaceDetection = false;
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openVideoPanel(user);

    const toggle = screen.getByRole('switch', {
      name: /Find People in Videos/i,
    });
    expect(toggle).not.toBeChecked();

    await user.click(toggle);
    expect(mockToggleVideoFaceDetection).toHaveBeenCalled();
  });

  it('reflects the stored preference', async () => {
    mockVideoFaceDetection = true;
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openVideoPanel(user);

    expect(
      screen.getByRole('switch', { name: /Find People in Videos/i }),
    ).toBeChecked();
  });

  it('offers to scan existing videos only once the switch is on', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<UserPreferencesCard />);
    await openVideoPanel(user);

    // With the switch off there is nothing the scan could add.
    expect(
      screen.queryByRole('button', { name: /Scan videos/i }),
    ).not.toBeInTheDocument();

    mockVideoFaceDetection = true;
    rerender(<UserPreferencesCard />);

    expect(
      await screen.findByRole('button', { name: /Scan videos/i }),
    ).toBeInTheDocument();
  });

  it('waits to be asked rather than claiming it is already scanning', async () => {
    // Unscanned videos are the normal state before the user asks for a scan,
    // so a backlog on its own must not read as work in progress.
    mockVideoFaceDetection = true;
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openVideoPanel(user);

    expect(
      await screen.findByRole('button', { name: /Scan videos/i }),
    ).toBeEnabled();
    expect(await screen.findByText(/9 video\(s\)/i)).toBeInTheDocument();
  });

  it('starts a scan and reports how far it has got', async () => {
    mockVideoFaceDetection = true;
    mockGetVideoFaceScanStatus
      .mockResolvedValueOnce(scanStatus({ total: 9, scanned: 0, pending: 9 }))
      .mockResolvedValue(
        scanStatus({ total: 9, scanned: 4, pending: 5, running: true }),
      );
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openVideoPanel(user);

    await user.click(
      await screen.findByRole('button', { name: /Scan videos/i }),
    );

    expect(mockStartVideoFaceScan).toHaveBeenCalled();
    expect(await screen.findByText(/4 of 9 done/i)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /Scanning/i })).toBeDisabled(),
    );
  });

  it('offers a retry when the scan died part-way', async () => {
    // A crashed worker must not leave the card polling with a dead button
    mockVideoFaceDetection = true;
    mockGetVideoFaceScanStatus.mockResolvedValue(
      scanStatus({ total: 9, scanned: 4, pending: 5, failed: true }),
    );
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openVideoPanel(user);

    expect(
      await screen.findByRole('button', { name: /Retry scan/i }),
    ).toBeEnabled();
    expect(screen.getByText(/stopped with an error/i)).toBeInTheDocument();
  });

  it('says so when every video has been scanned', async () => {
    mockVideoFaceDetection = true;
    mockGetVideoFaceScanStatus.mockResolvedValue(
      scanStatus({ total: 9, scanned: 9, pending: 0 }),
    );
    const user = userEvent.setup();
    render(<UserPreferencesCard />);
    await openVideoPanel(user);

    expect(
      await screen.findByRole('button', { name: /All scanned/i }),
    ).toBeDisabled();
  });
});

describe('UserPreferencesCard AI tag subfolders', () => {
  beforeEach(() => localStorage.clear());

  // The card fetches model status on mount; settle it inside act.
  const renderCard = () =>
    act(async () => {
      render(<UserPreferencesCard />);
    });

  it('is on by default and sits below Delete Subfolders', async () => {
    await renderCard();

    const toggle = screen.getByRole('switch', { name: 'AI Tag Subfolders' });
    expect(toggle).toBeChecked();

    const labels = screen.getAllByText(
      /^(Delete From Computer|Delete Subfolders|AI Tag Subfolders)$/,
    );
    expect(labels.map((l) => l.textContent)).toEqual([
      'Delete From Computer',
      'Delete Subfolders',
      'AI Tag Subfolders',
    ]);
  });

  it('reflects and saves the setting', async () => {
    const user = userEvent.setup();
    await renderCard();

    await user.click(screen.getByRole('switch', { name: 'AI Tag Subfolders' }));

    expect(
      screen.getByRole('switch', { name: 'AI Tag Subfolders' }),
    ).not.toBeChecked();
    expect(localStorage.getItem('pictopy:aiTagSubfolders')).toBe('false');
  });

  it('restores the AI-tagging dialog after "Don\'t show again"', async () => {
    localStorage.setItem('pictopy:skipFolderAITaggingConfirmation', 'true');
    const user = userEvent.setup();
    await renderCard();

    await user.click(screen.getByRole('switch', { name: 'AI Tag Subfolders' }));

    expect(
      localStorage.getItem('pictopy:skipFolderAITaggingConfirmation'),
    ).toBeNull();
  });
});

describe('UserPreferencesCard delete subfolders', () => {
  beforeEach(() => localStorage.clear());

  // The card fetches model status on mount; settle it inside act.
  const renderCard = () =>
    act(async () => {
      render(<UserPreferencesCard />);
    });

  it('is off by default and sits below Delete From Computer', async () => {
    await renderCard();

    const toggle = screen.getByRole('switch', { name: 'Delete Subfolders' });
    expect(toggle).not.toBeChecked();

    const labels = screen.getAllByText(
      /^(Delete From Computer|Delete Subfolders)$/,
    );
    expect(labels.map((l) => l.textContent)).toEqual([
      'Delete From Computer',
      'Delete Subfolders',
    ]);
  });

  it('reflects and saves the setting', async () => {
    const user = userEvent.setup();
    await renderCard();

    await user.click(screen.getByRole('switch', { name: 'Delete Subfolders' }));

    expect(
      screen.getByRole('switch', { name: 'Delete Subfolders' }),
    ).toBeChecked();
    expect(localStorage.getItem('pictopy:deleteSubfolders')).toBe('true');
  });

  it('restores the folder-delete dialog after "Don\'t show again"', async () => {
    localStorage.setItem('pictopy:skipFolderDeleteConfirmation', 'false');
    const user = userEvent.setup();
    await renderCard();

    await user.click(screen.getByRole('switch', { name: 'Delete Subfolders' }));

    expect(
      localStorage.getItem('pictopy:skipFolderDeleteConfirmation'),
    ).toBeNull();
  });
});
