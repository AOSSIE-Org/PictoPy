import axios from 'axios';
import { usePictoQuery } from '@/hooks/useQueryExtension';
import { fetchVideoCodec } from '@/api/api-functions/videos';

// Keyed by the codec tags files carry; HEVC and H.264 each have several.
const CODEC_NAMES: Record<string, string> = {
  hevc: 'HEVC (H.265)',
  hvc1: 'HEVC (H.265)',
  hev1: 'HEVC (H.265)',
  h264: 'H.264',
  avc1: 'H.264',
  av01: 'AV1',
  vp09: 'VP9',
  vp90: 'VP9',
};

interface VideoErrorDetailsProps {
  videoId: string;
}

/** Explains why a video failed. Mount it only once playback has failed. */
export function VideoErrorDetails({ videoId }: VideoErrorDetailsProps) {
  const { data, error, isLoading } = usePictoQuery({
    queryKey: ['video-codec', videoId],
    queryFn: () => fetchVideoCodec(videoId),
    retry: false,
    // A reconnected drive changes the answer, so never reuse an old one.
    gcTime: 0,
  });

  if (isLoading) return null;

  if (axios.isAxiosError(error) && error.response?.status === 404) {
    return (
      <>
        The file isn't available: it may have been moved, or be on a drive that
        isn't connected.
      </>
    );
  }

  const codec = data?.data?.codec;
  if (!codec) {
    return (
      <>The file may be damaged, or use a codec this system cannot decode.</>
    );
  }

  return (
    <>
      It uses the {CODEC_NAMES[codec] ?? codec.toUpperCase()} codec, which this
      system may not be able to decode. Installing support for that codec, or
      opening the file in another player, may help.
    </>
  );
}
