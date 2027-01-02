# State Management with Redux

This guide outlines the Redux-based state management system used in PictoPy, focusing on Redux slices and store configuration.

## New to Redux?

Redux keeps shared app state in one place, called the **store**. Components never change the store directly. Instead they **dispatch** an **action**, a plain object describing what happened (for example "these images were loaded"). A **reducer** takes the current state and that action and returns the next state. Every component that reads that part of the store then re-renders with the new value.

```mermaid
flowchart LR
    C[Component] -- "dispatch(setImages(images))" --> A[Action]
    A --> R[Reducer]
    R -- returns next state --> S[(Store)]
    S -- "useAppSelector(...)" --> C
```

Redux Toolkit removes most of the boilerplate. `createSlice` generates the action creators and the reducer from one object, and reducers can be written as if they mutate state: Immer turns those writes into immutable updates.

In PictoPy, Redux holds **client and UI state** (what is open, what is selected) and **data that several screens share**. Many screens fetch data with React Query and then copy the result into Redux, for example images, videos, albums, folders and face clusters, and components read it from there. Newer features such as memories keep server data only in React Query and use Redux just for UI state. Receiving photos from a phone doesn't use Redux at all: the session belongs to one dialog, which asks the backend for it once a second (see [Receive Dialog](receiving-photos.md)).

## Overview

Our application uses Redux Toolkit for state management, which provides:

- **Redux slices** for feature-based state organization
- **Immutable state updates** with Immer
- **TypeScript integration** for type safety

The Redux store serves as the single source of truth for application state that needs to be shared across multiple components.

## Store Structure

The store is made of eleven slices, each defined in `frontend/src/features/`. The heading of each section below gives its key in the store.

### 1. Images Slice (`images`)

Manages the image list and the image viewer.

**State Structure:**

```typescript
interface ImageState {
  images: Image[];
  currentViewIndex: number;
}
```

**Key Actions:**

- `setImages` - Replaces the images array
- `setCurrentViewIndex` - Sets the currently viewed image index (`-1` means the viewer is closed)
- `closeImageView` - Closes the image viewer
- `updateImageFavoriteStatus` - Toggles the favourite flag of an image by ID
- `removeImages` - Removes images by IDs
- `clearImages` - Clears all image data

### 2. Videos Slice (`videos`)

Manages the video list and the video viewer. It mirrors the images slice.

**State Structure:**

```typescript
interface VideoState {
  videos: Video[];
  currentViewIndex: number;
}
```

**Key Actions:**

- `setVideos` - Replaces the videos array
- `setCurrentViewIndex` - Sets the currently viewed video index (`-1` means the viewer is closed)
- `closeVideoView` - Closes the video viewer
- `updateVideoFavoriteStatus` - Toggles the favourite flag of a video by ID
- `clearVideos` - Clears all video data

### 3. Folders Slice (`folders`)

Manages folders and their AI tagging progress.

**State Structure:**

```typescript
interface FolderState {
  folders: FolderDetails[];
  taggingStatus: Record<string, FolderTaggingInfo>;
  lastUpdatedAt?: number;
}
```

**Key Actions:**

- `setFolders` - Replaces the folders array
- `addFolder` - Adds a new folder or updates an existing one
- `updateFolder` - Modifies an existing folder
- `removeFolders` - Removes folders by IDs
- `clearFolders` - Clears all folder data
- `setTaggingStatus` - Stores tagging progress per folder
- `clearTaggingStatus` - Clears tagging progress

### 4. Albums Slice (`albums`)

Manages the album list, the open album and its images.

**State Structure:**

```typescript
interface AlbumsState {
  albums: Album[];
  selectedAlbum: Album | null;
  albumImages: Image[];
}
```

**Key Actions:**

- `setAlbums` - Replaces the albums array
- `addAlbum` - Adds an album
- `updateAlbumInList` - Replaces an album in the list by ID
- `removeAlbum` - Removes an album by ID, and clears the selection if it was open
- `setSelectedAlbum` - Sets the open album, or `null`
- `setAlbumImages` - Replaces the open album's images
- `addImageToAlbum` - Adds an image to the open album and increments its `image_count`
- `removeImageFromAlbumState` - Removes an image from the open album and decrements its `image_count`
- `clearAlbumImages` - Clears the open album's images
- `clearAlbums` - Clears all album data

### 5. Face Clusters Slice (`faceClusters`)

Handles face recognition clusters and naming.

**State Structure:**

```typescript
interface FaceClustersState {
  clusters: Cluster[];
}
```

**Key Actions:**

- `setClusters` - Updates the clusters array
- `updateClusterName` - Updates a cluster's name

### 6. Memories Slice (`memories`)

Holds the story viewer's UI state only. Memory data itself is fetched and cached with React Query.

**State Structure:**

```typescript
interface MemoriesState {
  activeMemoryId: string | null;
  slideIndex: number;
  isPlaying: boolean;
  isMuted: boolean;
  slideDurationMs: number;
}
```

**Key Actions:**

- `openMemory` - Opens a memory by ID, starting at the first slide and playing
- `closeMemory` - Closes the story viewer
- `setSlideIndex` - Jumps to a slide (never below `0`)
- `setPlaying` / `togglePlaying` - Controls playback
- `setMuted` / `toggleMuted` - Controls audio; the viewer starts muted
- `setSlideDuration` - Sets how long each slide shows, in milliseconds (at least `1000`)
- `resetMemories` - Restores the initial state

The slice file also exports its own selectors, such as `selectActiveMemoryId` and `selectIsPlaying`.

### 7. Search Slice (`search`)

Holds the image used for a search by image.

**State Structure:**

```typescript
interface SearchState {
  queryImage?: string;
}
```

**Key Actions:**

- `startSearch` - Sets the query image
- `clearSearch` - Clears the query image

### 8. Onboarding Slice (`onboarding`)

Manages the user onboarding process and user profile.

**State Structure:**

```typescript
interface OnboardingState {
  currentStepIndex: number;
  currentStepName: OnboardingStepName;
  stepStatus: boolean[];
  avatar: string | null;
  name: string;
  isEditing: boolean;
}
```

**Key Actions:**

- `setAvatar` - Sets user avatar
- `setName` - Sets user name
- `setIsEditing` - Sets whether the profile is being edited
- `markCompleted` - Marks an onboarding step as completed
- `previousStep` - Goes back to the previous onboarding step

### 9. Loader Slice (`loader`)

Manages loading states across the application.

**State Structure:**

```typescript
interface LoaderState {
  loading: boolean;
  message: string;
}
```

**Key Actions:**

- `showLoader` - Shows loading state with message
- `hideLoader` - Hides loading state

### 10. Info Dialog Slice (`infoDialog`)

Manages information dialog display and content.

**State Structure:**

```typescript
interface InfoDialogProps {
  isOpen: boolean;
  title: string;
  message: string;
  variant: InfoDialogVariant;
  showCloseButton: boolean;
}
```

**Key Actions:**

- `showInfoDialog` - Shows information dialog with content
- `hideInfoDialog` - Hides information dialog

### 11. Global Alert Slice (`globalAlert`)

Manages an app-wide alert with a title and message.

**State Structure:**

```typescript
interface GlobalAlertState {
  isOpen: boolean;
  title: string;
  message: string;
}
```

**Key Actions:**

- `showGlobalAlert` - Shows the alert with a title and message
- `hideGlobalAlert` - Hides the alert and clears its content

## Redux Toolkit Configuration

### Store Setup

The store is defined in `frontend/src/app/store.ts`. The slice reducers are combined into an exported `rootReducer`, which tests can reuse to build a fresh store.

```typescript
import { configureStore, combineReducers } from "@reduxjs/toolkit";
import loaderReducer from "@/features/loaderSlice";
import onboardingReducer from "@/features/onboardingSlice";
import searchReducer from "@/features/searchSlice";
import imageReducer from "@/features/imageSlice";
import videoReducer from "@/features/videoSlice";
import faceClustersReducer from "@/features/faceClustersSlice";
import infoDialogReducer from "@/features/infoDialogSlice";
import globalAlertReducer from "@/features/globalAlertSlice";
import folderReducer from "@/features/folderSlice";
import albumsReducer from "@/features/albumsSlice";
import memoriesReducer from "@/features/memoriesSlice";

export const rootReducer = combineReducers({
  loader: loaderReducer,
  onboarding: onboardingReducer,
  images: imageReducer,
  videos: videoReducer,
  faceClusters: faceClustersReducer,
  infoDialog: infoDialogReducer,
  globalAlert: globalAlertReducer,
  folders: folderReducer,
  search: searchReducer,
  albums: albumsReducer,
  memories: memoriesReducer,
});

export const store = configureStore({
  reducer: rootReducer,
});

export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
```

## Usage in Components

### Typed Hooks

Use the typed hooks from `frontend/src/store/hooks.ts` instead of plain `useDispatch` and `useSelector`, so state and dispatch are typed without extra annotations:

```typescript
import { useDispatch, useSelector } from "react-redux";
import type { TypedUseSelectorHook } from "react-redux";
import type { RootState, AppDispatch } from "../app/store";

export const useAppDispatch: () => AppDispatch = useDispatch;
export const useAppSelector: TypedUseSelectorHook<RootState> = useSelector;
```

### Connecting Components

```typescript
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import { setCurrentViewIndex } from "@/features/imageSlice";
import { selectImages, selectCurrentViewIndex } from "@/features/imageSelectors";

const ImageViewer = () => {
  const dispatch = useAppDispatch();
  const images = useAppSelector(selectImages);
  const currentViewIndex = useAppSelector(selectCurrentViewIndex);
  const { loading, message } = useAppSelector((state) => state.loader);

  const handleNextImage = () => {
    if (currentViewIndex < images.length - 1) {
      dispatch(setCurrentViewIndex(currentViewIndex + 1));
    }
  };

  // Component logic...
};
```

## Best Practices

1. **Keep slices focused** - Each slice should manage a specific domain of your application
2. **Know where server data lives** - Images, videos, albums, folders and face clusters are fetched with React Query and then copied into Redux, which the screens read from, so keep those `dispatch` calls. For new server data that only one feature needs, prefer React Query alone, as memories and receiving photos do
3. **Use selectors** - Create reusable selectors for state derivations instead of repeating them in components

## Selectors

Selector files live next to the slices in `frontend/src/features/`:

- `albumSelectors.ts` - Album selectors
- `folderSelectors.ts` - Folder selectors
- `imageSelectors.ts` - Image selectors
- `onboardingSelectors.ts` - Onboarding selectors
- `videoSelectors.ts` - Video selectors

`memoriesSlice.ts` exports its selectors from the slice file itself.

Derived selectors are memoized with `createSelector`. Example selector usage:

```typescript
import { useAppSelector } from "@/store/hooks";
import { selectFolderById } from "@/features/folderSelectors";

const folder = useAppSelector((state) => selectFolderById(state, folderId));
```
