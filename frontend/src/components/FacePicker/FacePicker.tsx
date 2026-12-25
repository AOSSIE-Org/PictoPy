import { useState } from 'react';
import { ScanFace } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { MatchModeToggle } from '@/components/MatchModeToggle';
import { FaceCrop } from '@/components/FacePicker/FaceCrop';
import { cn } from '@/lib/utils';
import { MAX_SELECTED_FACES, skippedFacesText } from '@/utils/faceSearch';
import type { DetectedFace } from '@/api/api-functions/face_clusters';
import type { FaceMatchMode } from '@/types/Media';

interface FacePickerProps {
  imageSrc: string;
  faces: DetectedFace[];
  /** Size of the image the boxes are measured in, not the displayed size. */
  imageWidth: number;
  imageHeight: number;
  facesSkipped: number;
  onSearch: (indices: number[], matchMode: FaceMatchMode) => void;
}

// Past this many faces the numbers on the photo would cover the faces.
const MAX_NUMBERED_BOXES = 20;

const toPercent = (value: number, total: number) => `${(value / total) * 100}%`;

const centreX = (face: DetectedFace) => face.bbox.x + face.bbox.width / 2;
const centreY = (face: DetectedFace) => face.bbox.y + face.bbox.height / 2;

/** Rows top to bottom, each row left to right, as a person would read it. */
function inReadingOrder(faces: DetectedFace[]): DetectedFace[] {
  const rows: DetectedFace[][] = [];
  for (const face of [...faces].sort((a, b) => centreY(a) - centreY(b))) {
    const row = rows[rows.length - 1];
    // Same row while the face sits within half a face height of the row's first.
    if (
      row &&
      Math.abs(centreY(face) - centreY(row[0])) < row[0].bbox.height / 2
    ) {
      row.push(face);
    } else {
      rows.push([face]);
    }
  }
  return rows.flatMap((row) => row.sort((a, b) => centreX(a) - centreX(b)));
}

interface FaceNumberProps {
  value: number;
  isSelected: boolean;
  className: string;
}

/** The number that ties a box on the photo to its close-up below. */
function FaceNumber({ value, isSelected, className }: FaceNumberProps) {
  return (
    <span
      className={cn(
        'absolute flex h-5 w-5 items-center justify-center rounded-full text-[10px] font-bold',
        isSelected
          ? 'bg-primary text-primary-foreground'
          : 'bg-background text-foreground border',
        className,
      )}
    >
      {value}
    </span>
  );
}

/** Lets the user pick which of the faces in a photo to search with. */
export function FacePicker({
  imageSrc,
  faces,
  imageWidth,
  imageHeight,
  facesSkipped,
  onSearch,
}: FacePickerProps) {
  const [selected, setSelected] = useState<number[]>([]);
  const [matchMode, setMatchMode] = useState<FaceMatchMode>('match_any');
  const [imageFailed, setImageFailed] = useState(false);

  const atLimit = selected.length >= MAX_SELECTED_FACES;

  const isCrowded = faces.length > MAX_NUMBERED_BOXES;

  // The detector lists faces by confidence, which looks random on screen, so
  // the numbers on the boxes follow reading order. The backend still gets the
  // detector's own index.
  const orderedFaces = inReadingOrder(faces);

  const stateOf = (face: DetectedFace) => {
    const isSelected = selected.includes(face.index);
    return { isSelected, isBlocked: atLimit && !isSelected };
  };

  const toggle = (index: number) =>
    setSelected((previous) =>
      previous.includes(index)
        ? previous.filter((i) => i !== index)
        : previous.length >= MAX_SELECTED_FACES
          ? previous
          : [...previous, index],
    );

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4">
      <div>
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <ScanFace className="h-5 w-5" />
          Who do you want to find?
        </h2>
        <p className="text-muted-foreground text-sm">
          {faces.length} faces were found in this photo. Select one or more to
          search for.{' '}
          {facesSkipped > 0 && <span>{skippedFacesText(facesSkipped)}</span>}
        </p>
      </div>

      {imageFailed ? (
        <p className="text-muted-foreground py-8 text-center text-sm">
          This photo could not be shown.
        </p>
      ) : (
        <>
          <div className="relative mx-auto w-fit">
            <img
              src={imageSrc}
              alt="Photo to search with"
              draggable={false}
              onError={() => setImageFailed(true)}
              className="block max-h-[38vh] w-auto max-w-full rounded-lg"
            />
            {orderedFaces.map((face, position) => {
              const { isSelected, isBlocked } = stateOf(face);
              return (
                <button
                  key={face.index}
                  type="button"
                  aria-pressed={isSelected}
                  aria-label={`Face ${position + 1}`}
                  disabled={isBlocked}
                  onClick={() => toggle(face.index)}
                  style={{
                    left: toPercent(face.bbox.x, imageWidth),
                    top: toPercent(face.bbox.y, imageHeight),
                    width: toPercent(face.bbox.width, imageWidth),
                    height: toPercent(face.bbox.height, imageHeight),
                  }}
                  className={cn(
                    'group absolute transition-colors',
                    isCrowded ? 'rounded-xs border' : 'rounded-md border-2',
                    'focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none',
                    isSelected
                      ? 'border-primary bg-primary/25'
                      : 'hover:border-primary hover:bg-primary/10 border-white/90',
                    // Once someone is picked, grey out the faces left out.
                    selected.length > 0 && !isSelected && 'bg-black/50',
                    isBlocked && 'cursor-not-allowed opacity-40',
                  )}
                >
                  <FaceNumber
                    value={position + 1}
                    isSelected={isSelected}
                    className={cn(
                      '-top-2.5 -left-2.5',
                      isCrowded &&
                        !isSelected &&
                        'hidden group-hover:z-10 group-hover:flex group-focus-visible:flex',
                    )}
                  />
                </button>
              );
            })}
          </div>

          {/* In a big group photo the boxes get too small to see or hit, so the
            same faces are listed close up. Keyboards and screen readers already
            have the boxes. */}
          <div
            aria-hidden="true"
            className="flex flex-wrap justify-center gap-2"
          >
            {orderedFaces.map((face, position) => {
              const { isSelected, isBlocked } = stateOf(face);
              return (
                <button
                  key={face.index}
                  type="button"
                  tabIndex={-1}
                  disabled={isBlocked}
                  onClick={() => toggle(face.index)}
                  className={cn(
                    'relative rounded-full ring-2 transition',
                    isSelected
                      ? 'ring-primary'
                      : 'ring-border hover:ring-primary',
                    selected.length > 0 && !isSelected && 'opacity-60',
                    isBlocked && 'cursor-not-allowed opacity-40',
                  )}
                >
                  <FaceCrop
                    src={imageSrc}
                    face={face}
                    imageWidth={imageWidth}
                    imageHeight={imageHeight}
                    className="block h-14 w-14"
                  />
                  <FaceNumber
                    value={position + 1}
                    isSelected={isSelected}
                    className="-top-1 -left-1"
                  />
                </button>
              );
            })}
          </div>
        </>
      )}

      {/* Stays in view, however many faces there are to scroll through. One row
          where it fits, so that on a laptop it does not cover the close-ups. */}
      <div className="bg-background sticky bottom-0 flex flex-wrap items-center gap-x-4 gap-y-2 py-2">
        {selected.length >= 2 && (
          <div className="min-w-0 grow basis-80">
            <MatchModeToggle value={matchMode} onChange={setMatchMode} />
          </div>
        )}
        <span className="text-muted-foreground text-xs">
          {atLimit
            ? `You can pick up to ${MAX_SELECTED_FACES} faces at a time.`
            : `${selected.length} selected`}
        </span>
        <Button
          className="ml-auto"
          disabled={selected.length === 0}
          onClick={() =>
            onSearch(
              [...selected].sort((a, b) => a - b),
              matchMode,
            )
          }
        >
          Search{selected.length > 0 ? ` (${selected.length})` : ''}
        </Button>
      </div>
    </div>
  );
}
