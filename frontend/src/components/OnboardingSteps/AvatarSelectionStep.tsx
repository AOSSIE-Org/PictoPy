import React, { useState, useEffect } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import {
  setAvatar,
  setName,
  markCompleted,
} from '../../features/onboardingSlice';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardHeader,
  CardContent,
  CardDescription,
  CardTitle,
  CardFooter,
} from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Pencil } from 'lucide-react';
import { avatars } from '@/constants/avatars';
import { AppFeatures } from '@/components/OnboardingSteps/AppFeatures';
import { RootState } from '@/app/store';
import { AvatarCropDialog } from '@/components/Dialog/avatarCropDialog';
import { pickImageFile } from '@/utils/PFPutils/pickImagePFP';
import { showGlobalAlert } from '@/features/globalAlertSlice';

interface AvatarNameSelectionStepProps {
  stepIndex: number;
  totalSteps: number;
  currentStepDisplayIndex: number;
}

export const AvatarSelectionStep: React.FC<AvatarNameSelectionStepProps> = ({
  stepIndex,
  totalSteps,
  currentStepDisplayIndex,
}) => {
  const dispatch = useDispatch();

  const [name, setLocalName] = useState(localStorage.getItem('name') || '');
  const [selectedAvatar, setLocalAvatar] = useState(
    localStorage.getItem('avatar') || avatars[0],
  );
  const isEditing = useSelector(
    (state: RootState) => state.onboarding.isEditing,
  );
  const [longWordError, setLongWordError] = useState(false);
  const [rawImage, setRawImage] = useState<string | null>(null);
  const [cropDialogOpen, setCropDialogOpen] = useState(false);

  useEffect(() => {
    if (
      localStorage.getItem('name') &&
      localStorage.getItem('avatar') &&
      !isEditing
    ) {
      dispatch(markCompleted(stepIndex));
    }
  }, []);

  const handleAvatarSelect = (avatar: string) => {
    setLocalAvatar(avatar);
  };

  const handleUploadClick = async () => {
    try {
      const dataUrl = await pickImageFile();
      if (!dataUrl) return;
      setRawImage(dataUrl);
      setCropDialogOpen(true);
    } catch (error) {
      console.error('Failed to read selected image:', error);
      dispatch(
        showGlobalAlert({
          title: 'Upload failed',
          message: 'Could not read the selected image. Please try again.',
        }),
      );
    }
  };

  const handleCropped = (dataUrl: string) => {
    setLocalAvatar(dataUrl);
    setRawImage(null);
  };

  const handleNameChange = (value: string) => {
    const words = value.split(' ');
    const hasLongWord = words.some((word) => word.length > 30);
    if (hasLongWord) {
      setLongWordError(true);
      return;
    }
    setLongWordError(false);
    setLocalName(value);
  };

  const handleNextClick = () => {
    dispatch(setName(name));
    dispatch(setAvatar(selectedAvatar));
    localStorage.setItem('name', name);
    localStorage.setItem('avatar', selectedAvatar);
    dispatch(markCompleted(stepIndex));
  };

  if (
    localStorage.getItem('name') &&
    localStorage.getItem('avatar') &&
    !isEditing
  ) {
    return null;
  }
  const progressPercent = Math.round(
    ((currentStepDisplayIndex + 1) / totalSteps) * 100,
  );

  return (
    <>
      <Card className="flex max-h-full w-1/2 flex-col gap-3 border p-4">
        <CardHeader className="p-3">
          <div className="text-muted-foreground mb-1 flex justify-between text-xs">
            <span>
              Step {currentStepDisplayIndex + 1} of {totalSteps}
            </span>
            <span>{progressPercent}%</span>
          </div>
          <div className="bg-muted mb-4 h-2 w-full rounded-full">
            <div
              className="bg-primary h-full rounded-full transition-all duration-300"
              style={{ width: `${progressPercent}%` }}
            />
          </div>

          <CardTitle className="text-xl font-semibold">
            Welcome to PictoPy
          </CardTitle>
          <CardDescription className="mt-2 text-base">
            Let's get to know you a little better
          </CardDescription>
        </CardHeader>

        {/* Use part of the footer gap to keep zoomed avatars clear of the scroll edge. */}
        <CardContent className="-mb-1 flex-1 space-y-2 overflow-y-auto p-1 px-2 [-ms-overflow-style:none] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {/* Avatar + Name row */}
          <div className="bg-muted/50 border-border grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 rounded-lg border px-3 py-2">
            <div className="relative col-start-1 row-start-2 w-14">
              <button
                type="button"
                onClick={handleUploadClick}
                aria-label="Change profile avatar"
                className="group absolute top-1/2 left-0 inline-flex h-14 w-14 -translate-y-1/2 items-center justify-center rounded-full"
              >
                {selectedAvatar ? (
                  <img
                    src={selectedAvatar}
                    alt="Current avatar"
                    className="h-14 w-14 rounded-full object-cover ring-2 ring-blue-500"
                  />
                ) : (
                  <div className="bg-muted flex h-14 w-14 items-center justify-center rounded-full ring-2 ring-blue-500">
                    <span className="text-muted-foreground text-[9px] font-medium tracking-wide uppercase select-none">
                      Preview
                    </span>
                  </div>
                )}
                <span className="border-background absolute right-0 bottom-0 flex h-5 w-5 items-center justify-center rounded-full border-2 bg-blue-500 text-white transition-transform group-hover:scale-105">
                  <Pencil className="h-3 w-3" aria-hidden="true" />
                </span>
              </button>
            </div>

            <Label
              htmlFor="name"
              className="text-muted-foreground col-start-2 row-start-1 mb-1 block text-xs font-medium tracking-wide"
            >
              Your Name
            </Label>
            <Input
              id="name"
              aria-invalid={longWordError}
              aria-describedby={
                longWordError ? 'name-length-warning' : undefined
              }
              placeholder="Enter your name"
              value={name}
              onChange={(e) => handleNameChange(e.target.value)}
              className="placeholder:text-md text-foreground placeholder:text-muted-foreground col-start-2 row-start-2 h-11 border-0 bg-transparent py-0 pr-0 pl-2 text-lg font-normal tracking-tight shadow-none placeholder:font-normal placeholder:tracking-normal focus-visible:ring-0"
            />
            {/* Keep a line available for validation so the avatar picker stays in place. */}
            <p
              id="name-length-warning"
              aria-live="polite"
              className="col-start-2 row-start-3 mt-1 min-h-4 text-xs text-red-500"
            >
              {longWordError && 'A single word cannot exceed 30 characters.'}
            </p>
          </div>

          {/* Avatar Grid */}
          <div>
            <div className="mb-2 pl-2">
              <Label className="text-sm">Choose Your Avatar</Label>
            </div>
            <div className="flex flex-wrap justify-center gap-x-6 gap-y-2">
              {avatars.map((avatar) => {
                const isSelected = selectedAvatar === avatar;
                return (
                  <button
                    type="button"
                    key={avatar}
                    onClick={() => handleAvatarSelect(avatar)}
                    className={`bg-background relative inline-flex h-15 w-15 cursor-pointer items-center justify-center rounded-full transition-all duration-300 hover:z-10 motion-safe:hover:scale-110 ${
                      isSelected
                        ? 'border-primary ring-primary ring-offset-background ring-2 ring-offset-2'
                        : 'border-muted'
                    }`}
                  >
                    <img
                      src={avatar}
                      alt="Avatar"
                      className={`h-15 w-15 rounded-full object-cover transition-all duration-300 ${
                        isSelected ? 'scale-105' : ''
                      }`}
                    />
                  </button>
                );
              })}
            </div>
          </div>
        </CardContent>

        <CardFooter className="flex justify-end p-3">
          <Button
            className="cursor-pointer px-4 py-1 text-sm"
            onClick={handleNextClick}
            disabled={!name || !selectedAvatar || longWordError}
          >
            Next
          </Button>
        </CardFooter>
      </Card>

      <AppFeatures />

      <AvatarCropDialog
        open={cropDialogOpen}
        onOpenChange={setCropDialogOpen}
        imageSrc={rawImage}
        onCropped={handleCropped}
      />
    </>
  );
};
