/** The first four are live, the others say how a session ended. */
export type ReceiveState =
  | 'waiting_for_phone'
  | 'phone_connected'
  | 'awaiting_accept'
  | 'receiving'
  | 'completed'
  | 'declined'
  | 'stopped'
  | 'cancelled'
  | 'disk_full'
  | 'expired'
  | 'wrong_code';

export type ReceiveFileState =
  | 'uploading'
  | 'saving'
  | 'saved'
  | 'duplicate'
  | 'failed';

export type ReceiveFailReason =
  | 'unsupported'
  | 'empty'
  | 'too_large'
  | 'not_accepted'
  | 'no_space'
  | 'not_media'
  | 'too_many_pixels'
  | 'damaged'
  | 'cannot_save'
  | 'interrupted';

/** One address for the QR code. The backend lists these best first. */
export interface ReceiveUrl {
  interface: string;
  ip: string;
  url: string;
}

export interface ReceiveFile {
  name: string;
  size: number;
  received: number;
  state: ReceiveFileState;
  /** Only for a file that failed. */
  reason: ReceiveFailReason | null;
}

/** Mirrors `ReceiveSessionData` in backend/app/routes/receive.py. */
export interface ReceiveSession {
  id: string;
  state: ReceiveState;
  /** The phone went quiet during a transfer. It can still come back. */
  is_paused: boolean;
  /** Only while waiting for a phone, like the addresses. */
  code: string | null;
  urls: ReceiveUrl[];
  device_name: string | null;
  /** What the phone wants to send, known from its request on. */
  file_count: number | null;
  total_bytes: number | null;
  /** The average of the last few seconds, 0 when nothing arrives. */
  bits_per_second: number;
  files: ReceiveFile[];
  /** Every session with a file that is still being saved, also an earlier one. */
  saving_sessions: string[];
}
