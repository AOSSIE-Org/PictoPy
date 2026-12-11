import { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useDispatch, useSelector } from 'react-redux';
import { useNavigate } from 'react-router';
import { Button } from '@/components/ui/button';
import {
  Plus,
  RefreshCw,
  ArrowDownAZ,
  CalendarClock,
  History,
  Images,
} from 'lucide-react';
import { AlbumCard } from '@/components/Albums/AlbumCard';
import { CreateAlbumDialog } from '@/components/Albums/CreateAlbumDialog';
import { EditAlbumDialog } from '@/components/Albums/EditAlbumDialog';
import { AlbumPasswordDialog } from '@/components/Albums/AlbumPasswordDialog';
import { DeleteConfirmDialog } from '@/components/Albums/DeleteConfirmDialog';
import { ShareAlbumDialog } from '@/components/Albums/ShareAlbumDialog';
import { EmptyAlbumsState } from '@/components/EmptyStates/EmptyAlbumsState';
import {
  usePictoQuery,
  usePictoMutation,
  type BackendRes,
} from '@/hooks/useQueryExtension';
import {
  getAllAlbums,
  deleteAlbum,
  getShares,
  getAlbumImages,
} from '@/api/api-functions';
import { setAlbums } from '@/features/albumsSlice';
import { selectAlbums } from '@/features/albumSelectors';
import { showInfoDialog } from '@/features/infoDialogSlice';
import { useMutationFeedback } from '@/hooks/useMutationFeedback';
import { usePersistedSort } from '@/hooks/usePersistedSort';
import { stopTunnel } from '@/utils/tunnel';
import { MEDIA_GRID_CLASS } from '@/constants/layout';
import { cn } from '@/lib/utils';
import { Album } from '@/types/Album';
import { Share } from '@/types/Share';
import {
  GallerySortDropdown,
  type SortOption,
} from '@/components/GallerySortDropdown';

const SHARES_POLL_MS = 30_000;

type AlbumSortValue = 'name' | 'photoCount' | 'dateCreated' | 'recentlyUpdated';

const ALBUM_SORT_OPTIONS: SortOption<AlbumSortValue>[] = [
  { value: 'name', label: 'Name (A-Z)', icon: ArrowDownAZ },
  { value: 'photoCount', label: 'Photo Count', icon: Images },
  { value: 'dateCreated', label: 'Date Created', icon: CalendarClock },
  { value: 'recentlyUpdated', label: 'Recently Updated', icon: History },
];

const ALBUM_SORT_STORAGE_KEY = 'pictopy-albums-sort';

// Derived from the options above so a removed sort stops being restorable.
const ALBUM_SORT_VALUES = ALBUM_SORT_OPTIONS.map((option) => option.value);

// SQLite timestamps are zero-padded, so string comparison sorts them correctly.
// Albums predating the column have none: they read as oldest, keeping insert order.
const newestFirst = (a: string | null, b: string | null): number =>
  (b ?? '').localeCompare(a ?? '');

// Mirrors an AlbumCard: the same 4/5 cover as a memory tile, plus the name and
// count bars, so the grid does not jump when the real cards arrive.
const AlbumCardSkeleton: React.FC = () => (
  <div className="animate-pulse" data-testid="album-card-skeleton">
    <div className="bg-muted aspect-4/5 w-full rounded-xl" />
    <div className="space-y-1.5 p-3">
      <div className="bg-muted h-3.5 w-2/3 rounded" />
      <div className="bg-muted h-3 w-1/3 rounded" />
    </div>
  </div>
);

function Albums() {
  const dispatch = useDispatch();
  const navigate = useNavigate();
  const albums = useSelector(selectAlbums);
  const [isCreateDialogOpen, setIsCreateDialogOpen] = useState(false);
  const [isEditDialogOpen, setIsEditDialogOpen] = useState(false);
  const [selectedAlbum, setSelectedAlbum] = useState<Album | null>(null);
  const [albumToAccess, setAlbumToAccess] = useState<Album | null>(null);
  const [isPasswordDialogOpen, setIsPasswordDialogOpen] = useState(false);
  const [passwordPurpose, setPasswordPurpose] = useState<'open' | 'share'>(
    'open',
  );
  const shareAttemptRef = useRef(0);
  const [albumToDelete, setAlbumToDelete] = useState<Album | null>(null);
  const [isDeleteDialogOpen, setIsDeleteDialogOpen] = useState(false);
  const [albumToShare, setAlbumToShare] = useState<Album | null>(null);
  const [isShareDialogOpen, setIsShareDialogOpen] = useState(false);
  const [sortBy, setSortBy] = usePersistedSort<AlbumSortValue>(
    ALBUM_SORT_STORAGE_KEY,
    'name',
    ALBUM_SORT_VALUES,
  );

  const {
    data: albumsData,
    successData,
    isLoading,
    isFetching,
    isSuccess,
    isError,
    refetch,
  } = usePictoQuery({
    queryKey: ['albums'],
    queryFn: () => getAllAlbums(),
  });

  // Shares live in memory in the backend, so this query is the only record of
  // which albums are currently being served.
  const { successData: shares, refetch: refetchShares } = usePictoQuery<
    BackendRes<Share[]>,
    unknown,
    Share[]
  >({
    queryKey: ['shares'],
    queryFn: () => getShares(),
    // Expiry happens in the backend with no event, so poll while something is
    // shared to notice the last one lapsing. Idle once nothing is.
    refetchInterval: (query) =>
      (query.state.data?.data?.length ?? 0) > 0 ? SHARES_POLL_MS : false,
  });

  // One tunnel serves every share, and the dialog only closes it on "Stop
  // sharing". When the last share lapses on its own nothing else would, so
  // the album would stay reachable from the internet.
  useEffect(() => {
    if (shares && shares.length === 0) {
      // Nothing running resolves quietly; a rejection means the ssh process
      // may still be up, and its message carries the PID to kill by hand.
      stopTunnel().catch((cause) =>
        dispatch(
          showInfoDialog({
            title: 'Could not close the internet connection',
            message: String(cause),
            variant: 'error',
          }),
        ),
      );
    }
  }, [shares, dispatch]);

  // Every share an album has, not just its newest: an album can be shared more
  // than once, and each token serves it until it is revoked.
  const sharesByAlbum = new Map<string, Share[]>();
  (shares ?? []).forEach((share) => {
    const existing = sharesByAlbum.get(share.album_id);
    if (existing) {
      existing.push(share);
    } else {
      sharesByAlbum.set(share.album_id, [share]);
    }
  });

  const deleteAlbumMutation = usePictoMutation({
    mutationFn: deleteAlbum,
    autoInvalidateTags: ['albums'],
  });

  const verifySharePasswordMutation = usePictoMutation({
    mutationFn: ({
      album,
      password,
    }: {
      album: Album;
      password: string;
      attempt: number;
    }) => getAlbumImages(album.id, { password }),
    retry: false,
    onSuccess: (_data, { album, attempt }) => {
      if (attempt !== shareAttemptRef.current) return;
      closePasswordDialog();
      setAlbumToShare(album);
      setIsShareDialogOpen(true);
    },
    onError: (error, { attempt }) => {
      if (attempt !== shareAttemptRef.current) return;
      closePasswordDialog();
      const isWrongPassword =
        axios.isAxiosError(error) && error.response?.status === 401;
      dispatch(
        showInfoDialog({
          title: isWrongPassword ? 'Incorrect Password' : 'Error',
          message: isWrongPassword
            ? 'The password is incorrect, so the album was not shared.'
            : 'Could not check the album password. Please try again.',
          variant: 'error',
        }),
      );
    },
  });

  useMutationFeedback(deleteAlbumMutation, {
    loadingMessage: 'Deleting album...',
    successTitle: 'Success',
    successMessage: 'Album deleted successfully!',
    errorTitle: 'Error',
    errorMessage: 'Failed to delete album. Please try again.',
  });

  useEffect(() => {
    if (isError) {
      dispatch(
        showInfoDialog({
          title: 'Error',
          message: 'Failed to load albums. Please try again later.',
          variant: 'error',
        }),
      );
    } else if (isSuccess && albumsData) {
      const responseData = albumsData as any;
      const backendAlbums = (responseData?.albums || []) as any[];
      const albumsList = backendAlbums.map((album: any) => ({
        id: album.album_id,
        name: album.album_name,
        description: album.description || '',
        is_locked: Boolean(album.is_locked),
        cover_image_path: album.cover_image_path,
        image_count: album.image_count || 0,
        created_at: album.created_at ?? null,
        updated_at: album.updated_at ?? null,
      })) as Album[];
      dispatch(setAlbums(albumsList));
    }
  }, [albumsData, successData, isSuccess, isError, dispatch]);

  const handleAlbumClick = (album: Album) => {
    if (album.is_locked) {
      setAlbumToAccess(album);
      setPasswordPurpose('open');
      setIsPasswordDialogOpen(true);
    } else {
      navigate(`/albums/${album.id}`);
    }
  };

  const closePasswordDialog = () => {
    setIsPasswordDialogOpen(false);
    setAlbumToAccess(null);
  };

  const cancelPasswordDialog = () => {
    shareAttemptRef.current += 1;
    verifySharePasswordMutation.reset();
    closePasswordDialog();
  };

  const handlePasswordSubmit = (password: string) => {
    if (!albumToAccess) return;
    if (passwordPurpose === 'share') {
      verifySharePasswordMutation.mutate({
        album: albumToAccess,
        password,
        attempt: ++shareAttemptRef.current,
      });
      return;
    }
    navigate(`/albums/${albumToAccess.id}`, { state: { password } });
  };

  const handleEditAlbum = (album: Album) => {
    setSelectedAlbum(album);
    setIsEditDialogOpen(true);
  };

  const handleShareAlbum = (album: Album) => {
    if (album.is_locked) {
      setAlbumToAccess(album);
      setPasswordPurpose('share');
      setIsPasswordDialogOpen(true);
      return;
    }
    setAlbumToShare(album);
    setIsShareDialogOpen(true);
  };

  const handleDeleteAlbum = (album: Album) => {
    setAlbumToDelete(album);
    setIsDeleteDialogOpen(true);
  };

  const confirmDelete = () => {
    if (!albumToDelete) return;
    const albumId = albumToDelete.id;
    // Close on confirm rather than on success: a failed delete would otherwise
    // leave this dialog stacked underneath the error dialog.
    setIsDeleteDialogOpen(false);
    setAlbumToDelete(null);
    deleteAlbumMutation.mutate(albumId);
  };

  const handleRefresh = async () => {
    const result = await refetch();

    if (result.isError || result.error) {
      dispatch(
        showInfoDialog({
          title: 'Error',
          message: 'Failed to refresh albums. Please try again.',
          variant: 'error',
        }),
      );
    }
  };

  const sortedAlbums = [...albums].sort((a, b) => {
    if (sortBy === 'name') {
      return a.name.localeCompare(b.name);
    } else if (sortBy === 'photoCount') {
      return b.image_count - a.image_count;
    } else if (sortBy === 'dateCreated') {
      return newestFirst(a.created_at, b.created_at);
    } else if (sortBy === 'recentlyUpdated') {
      return newestFirst(a.updated_at, b.updated_at);
    }
    return 0;
  });

  return (
    <div className="flex h-full flex-col">
      <div className="mt-1 mb-6 flex items-center justify-between">
        <h1 className="text-2xl font-bold">Albums</h1>
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            size="sm"
            onClick={handleRefresh}
            disabled={isFetching}
          >
            <RefreshCw
              className={`mr-2 h-4 w-4 ${isFetching ? 'animate-spin' : ''}`}
            />
            {isFetching ? 'Refreshing…' : 'Refresh'}
          </Button>
          <GallerySortDropdown
            value={sortBy}
            onValueChange={setSortBy}
            options={ALBUM_SORT_OPTIONS}
          />
          <Button size="sm" onClick={() => setIsCreateDialogOpen(true)}>
            <Plus className="mr-2 h-4 w-4" />
            Create Album
          </Button>
        </div>
      </div>
      <div className="flex-1 overflow-y-auto">
        {isLoading ? (
          <div className={cn(MEDIA_GRID_CLASS, 'pb-6')}>
            {Array.from({ length: 10 }).map((_, index) => (
              <AlbumCardSkeleton key={index} />
            ))}
          </div>
        ) : albums.length === 0 ? (
          <EmptyAlbumsState />
        ) : (
          <div className={cn(MEDIA_GRID_CLASS, 'pb-6')}>
            {sortedAlbums.map((album) => (
              <AlbumCard
                key={album.id}
                album={album}
                onClick={() => handleAlbumClick(album)}
                onEdit={() => handleEditAlbum(album)}
                onDelete={() => handleDeleteAlbum(album)}
                onShare={() => handleShareAlbum(album)}
                isSharing={sharesByAlbum.has(album.id)}
              />
            ))}
          </div>
        )}
      </div>
      {/* Dialogs */}
      <CreateAlbumDialog
        isOpen={isCreateDialogOpen}
        onClose={() => setIsCreateDialogOpen(false)}
        onSuccess={refetch}
      />
      <EditAlbumDialog
        album={selectedAlbum}
        isOpen={isEditDialogOpen}
        onClose={() => {
          setIsEditDialogOpen(false);
          setSelectedAlbum(null);
        }}
        onSuccess={refetch}
      />
      <AlbumPasswordDialog
        // Remounts per album, clearing the password field
        key={albumToAccess?.id ?? 'closed'}
        isOpen={isPasswordDialogOpen}
        onClose={cancelPasswordDialog}
        onSubmit={handlePasswordSubmit}
        albumName={albumToAccess?.name || ''}
        isPending={
          passwordPurpose === 'share' && verifySharePasswordMutation.isPending
        }
      />
      <ShareAlbumDialog
        album={albumToShare}
        shares={albumToShare ? (sharesByAlbum.get(albumToShare.id) ?? []) : []}
        isOpen={isShareDialogOpen}
        onClose={() => {
          setIsShareDialogOpen(false);
          setAlbumToShare(null);
        }}
        onChanged={refetchShares}
      />
      <DeleteConfirmDialog
        isOpen={isDeleteDialogOpen}
        onClose={() => {
          setIsDeleteDialogOpen(false);
          setAlbumToDelete(null);
        }}
        onConfirm={confirmDelete}
        albumName={albumToDelete?.name || ''}
      />
    </div>
  );
}

export default Albums;
