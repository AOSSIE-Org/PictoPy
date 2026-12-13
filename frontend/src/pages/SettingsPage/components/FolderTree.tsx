import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronRight, Trash2 } from 'lucide-react';

import { ProcessingLoader } from '@/components/Loader/ProcessingLoader';
import { Progress } from '@/components/ui/progress';
import { Switch } from '@/components/ui/switch';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { FolderDetails, isIndexingPending } from '@/types/Folder';
import { FolderTaggingInfo } from '@/types/FolderStatus';
import {
  buildFolderTree,
  flattenFolderTree,
  FolderTreeNode,
} from '@/utils/folderTree';

interface FolderTreeProps {
  folders: FolderDetails[];
  onDelete: (folderIds: string[]) => void;
  onSetAITagging: (folderIds: string[], enabled: boolean) => void;
  actionsPending: boolean;
  taggingStatus?: Record<string, FolderTaggingInfo>;
}

interface RowClickEvent {
  shiftKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
}

interface ContextMenuState {
  x: number;
  y: number;
  folderIds: string[];
  folderName: string;
}

const folderName = (path: string) => {
  const segments = path.split(/[\\/]/).filter(Boolean);
  return segments[segments.length - 1] ?? path;
};

const FolderTree: React.FC<FolderTreeProps> = ({
  folders,
  onDelete,
  onSetAITagging,
  actionsPending,
  taggingStatus = {},
}) => {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [anchor, setAnchor] = useState<string | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [menu, setMenu] = useState<ContextMenuState | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const menuTriggerRef = useRef<HTMLElement | null>(null);

  const tree = useMemo(() => buildFolderTree(folders), [folders]);
  const rows = useMemo(
    () => flattenFolderTree(tree, collapsed),
    [tree, collapsed],
  );

  useEffect(() => {
    const knownIds = new Set(folders.map((folder) => folder.folder_id));
    setSelected((previous) => {
      if ([...previous].every((id) => knownIds.has(id))) {
        return previous;
      }
      return new Set([...previous].filter((id) => knownIds.has(id)));
    });
    setCurrent((previous) =>
      previous && knownIds.has(previous) ? previous : null,
    );
  }, [folders]);

  useEffect(() => {
    const clearOutside = (event: PointerEvent) => {
      if (containerRef.current?.contains(event.target as Node)) {
        return;
      }
      setSelected(new Set());
      setCurrent(null);
    };
    document.addEventListener('pointerdown', clearOutside);
    return () => document.removeEventListener('pointerdown', clearOutside);
  }, []);

  useEffect(() => {
    if (!menu) {
      return;
    }
    const menuItems = () =>
      Array.from(
        menuRef.current?.querySelectorAll<HTMLElement>(
          '[role="menuitem"]:not([disabled])',
        ) ?? [],
      );
    (menuItems()[0] ?? menuRef.current)?.focus();

    const close = () => setMenu(null);
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
        return;
      }
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
        return;
      }
      const items = menuItems();
      if (items.length === 0) {
        return;
      }
      event.preventDefault();
      if (event.key === 'Home') {
        items[0].focus();
        return;
      }
      if (event.key === 'End') {
        items[items.length - 1].focus();
        return;
      }
      const current = items.indexOf(document.activeElement as HTMLElement);
      const step = event.key === 'ArrowDown' ? 1 : -1;
      const next =
        current === -1
          ? step === 1
            ? 0
            : items.length - 1
          : (current + step + items.length) % items.length;
      items[next].focus();
    };
    window.addEventListener('pointerdown', close);
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('scroll', close, true);
    return () => {
      window.removeEventListener('pointerdown', close);
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('scroll', close, true);
      const trigger = menuTriggerRef.current;
      if (trigger?.isConnected) {
        trigger.focus();
      }
    };
  }, [menu]);

  const toggleCollapsed = (folderId: string) => {
    setCollapsed((previous) => {
      const next = new Set(previous);
      if (next.has(folderId)) {
        next.delete(folderId);
      } else {
        next.add(folderId);
      }
      return next;
    });
  };

  const rangeSelection = (fromId: string, toId: string) => {
    const from = rows.findIndex((row) => row.node.folder.folder_id === fromId);
    const to = rows.findIndex((row) => row.node.folder.folder_id === toId);
    if (from === -1 || to === -1) {
      return null;
    }
    const [start, end] = from < to ? [from, to] : [to, from];
    return new Set(
      rows.slice(start, end + 1).map((row) => row.node.folder.folder_id),
    );
  };

  const handleRowClick = (
    event: RowClickEvent,
    folder: FolderDetails,
    hasChildren: boolean,
  ): void => {
    if (event.shiftKey && anchor) {
      const range = rangeSelection(anchor, folder.folder_id);
      if (range) {
        setSelected(range);
        setCurrent(folder.folder_id);
        return;
      }
    }

    if (event.ctrlKey || event.metaKey) {
      setSelected((previous) => {
        const next = new Set(previous);
        if (next.has(folder.folder_id)) {
          next.delete(folder.folder_id);
        } else {
          next.add(folder.folder_id);
        }
        return next;
      });
      setAnchor(folder.folder_id);
      setCurrent(folder.folder_id);
      return;
    }

    setSelected(new Set([folder.folder_id]));
    setAnchor(folder.folder_id);
    setCurrent(folder.folder_id);
    if (hasChildren) {
      toggleCollapsed(folder.folder_id);
    }
  };

  const handleContextMenu = (
    event: React.MouseEvent,
    folder: FolderDetails,
  ) => {
    event.preventDefault();
    menuTriggerRef.current = event.currentTarget as HTMLElement;
    const folderIds = selected.has(folder.folder_id)
      ? [...selected]
      : [folder.folder_id];
    if (!selected.has(folder.folder_id)) {
      setSelected(new Set(folderIds));
      setAnchor(folder.folder_id);
      setCurrent(folder.folder_id);
    }
    setMenu({
      x: event.clientX,
      y: event.clientY,
      folderIds,
      folderName: folderName(folder.folder_path),
    });
  };

  const requestDelete = (folderIds: string[]) => {
    setMenu(null);
    setSelected(new Set());
    setCurrent(null);
    onDelete(folderIds);
  };

  const menuItemClass =
    'flex h-8 w-full items-center rounded-sm px-2 text-left text-sm hover:bg-accent hover:text-accent-foreground disabled:pointer-events-none disabled:opacity-50';

  const renderNodes = (
    nodes: FolderTreeNode[],
    depth: number,
  ): React.ReactNode =>
    nodes.map((node, index) => {
      const { folder } = node;
      const isFirstRow = depth === 0 && index === 0;
      const isRoot = depth === 0;
      const isSelected = selected.has(folder.folder_id);
      const isCurrent = current === folder.folder_id;
      const isCollapsed = collapsed.has(folder.folder_id);
      const hasChildren = node.children.length > 0;
      const isIndexing = isIndexingPending(folder.indexing_status);
      const isInterrupted = folder.indexing_status === 'interrupted';
      const isProcessing =
        folder.AI_Tagging &&
        folder.taggingCompleted === false &&
        !isIndexing &&
        !isInterrupted;
      const isEnabled =
        folder.AI_Tagging && !isIndexing && !isProcessing && !isInterrupted;
      const taggingPercentage = Math.round(
        taggingStatus[folder.folder_id]?.tagging_percentage ?? 0,
      );
      const folderIcon =
        isCollapsed || !hasChildren ? '/folder.svg' : '/folder-open.svg';
      const folderIconClass = cn('shrink-0', isRoot ? 'h-6 w-6' : 'h-5 w-5');

      return (
        <div
          key={folder.folder_id}
          role="none"
          className={cn(!isFirstRow && 'border-border/60 border-t')}
        >
          <div
            role="treeitem"
            aria-level={depth + 1}
            aria-expanded={hasChildren ? !isCollapsed : undefined}
            aria-selected={isSelected}
            tabIndex={0}
            title={folder.folder_path}
            style={{ paddingLeft: 12 + depth * 16 }}
            onClick={(event) => {
              event.stopPropagation();
              handleRowClick(event, folder, hasChildren);
            }}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                handleRowClick(event, folder, hasChildren);
              }
            }}
            onContextMenu={(event) => handleContextMenu(event, folder)}
            className={cn(
              'group/row focus-visible:border-ring relative z-10 flex w-full cursor-pointer items-center gap-2 overflow-hidden rounded-sm border border-transparent pr-10 transition-colors duration-150 select-none focus-visible:outline-none',
              isRoot ? 'min-h-14 py-2' : 'min-h-11',
              isSelected && 'bg-ring/15',
              isCurrent && isSelected && 'border-ring',
              isSelected && 'text-primary',
              !isSelected && 'hover:bg-accent dark:hover:bg-white/10',
            )}
          >
            {isSelected && (
              <span
                aria-hidden="true"
                className="bg-primary absolute inset-y-0 left-0 w-0.5 rounded-r-full"
              />
            )}
            {depth > 0 && (
              <span
                aria-hidden="true"
                className="bg-border/60 pointer-events-none absolute top-1/2 h-px -translate-y-1/2"
                style={{
                  left: 20 + (depth - 1) * 16,
                  width: 8,
                }}
              />
            )}
            {hasChildren ? (
              <span className="flex h-5 w-5 shrink-0 items-center justify-center">
                <ChevronRight
                  aria-hidden="true"
                  className={cn(
                    'h-4 w-4 transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none',
                    !isCollapsed && 'rotate-90',
                  )}
                />
              </span>
            ) : (
              <span className="h-5 w-5 shrink-0" />
            )}
            {isSelected ? (
              <span
                aria-hidden="true"
                className={cn(folderIconClass, 'bg-primary')}
                style={{
                  maskImage: `url(${folderIcon})`,
                  maskPosition: 'center',
                  maskRepeat: 'no-repeat',
                  maskSize: 'contain',
                  WebkitMaskImage: `url(${folderIcon})`,
                  WebkitMaskPosition: 'center',
                  WebkitMaskRepeat: 'no-repeat',
                  WebkitMaskSize: 'contain',
                }}
              />
            ) : (
              <img
                src={folderIcon}
                alt=""
                className={cn(folderIconClass, 'opacity-70 dark:invert')}
              />
            )}
            <div className="flex min-w-0 flex-1 flex-col">
              <span
                className={cn(
                  'truncate',
                  isRoot ? 'text-lg' : 'text-base',
                  isSelected && 'text-primary font-medium',
                )}
              >
                {folderName(folder.folder_path)}
              </span>
              {isRoot && (
                <span className="text-muted-foreground truncate text-sm">
                  {folder.folder_path}
                </span>
              )}
            </div>
            <div
              className="ml-auto flex shrink-0 items-center gap-3 pl-4 sm:gap-4 md:gap-6"
              onClick={(event) => event.stopPropagation()}
              onKeyDown={(event) => event.stopPropagation()}
            >
              <span
                className={cn(
                  'text-muted-foreground flex w-16 shrink-0 items-center text-left text-sm sm:w-20 sm:text-base md:w-28',
                )}
              >
                {isIndexing ? (
                  <ProcessingLoader showDetails={false} />
                ) : (
                  <>{node.totalFiles.toLocaleString()} </>
                )}
              </span>
              <div className="flex w-32 shrink-0 items-center gap-2 sm:w-48 sm:gap-3 md:w-72 md:gap-4">
                <Switch
                  aria-label={`AI tagging for ${folderName(folder.folder_path)}`}
                  className="data-[state=checked]:bg-primary/80 dark:data-[state=checked]:bg-primary h-[18px] w-[34px] shrink-0 data-[state=unchecked]:bg-gray-400 dark:data-[state=unchecked]:bg-gray-600 [&>span]:size-[15px] [&>span]:!bg-gray-700 [&>span]:data-[state=checked]:translate-x-[16px] dark:[&>span]:!bg-gray-700"
                  checked={folder.AI_Tagging}
                  onCheckedChange={(enabled) =>
                    onSetAITagging([folder.folder_id], enabled)
                  }
                  disabled={actionsPending || isIndexing || isProcessing}
                />
                {isIndexing && <ProcessingLoader label="Indexing" />}
                {isInterrupted && (
                  <span className="text-xs font-medium text-amber-600 dark:text-amber-400">
                    Indexing was interrupted - sync to finish.
                  </span>
                )}
                {isProcessing && (
                  <ProcessingLoader percentage={taggingPercentage}>
                    <Progress
                      value={taggingPercentage}
                      className="bg-secondary dark:bg-background/60 h-1.5"
                      indicatorClassName="bg-blue-500"
                    />
                  </ProcessingLoader>
                )}
                {isEnabled && (
                  <span className="flex h-6 items-center justify-center rounded-sm bg-emerald-500/15 px-2 text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                    Enabled
                  </span>
                )}
              </div>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              aria-label={`Delete folder ${folder.folder_path}`}
              title="Delete"
              disabled={actionsPending}
              onClick={(event) => {
                event.stopPropagation();
                requestDelete([folder.folder_id]);
              }}
              onKeyDown={(event) => event.stopPropagation()}
              className="absolute top-1/2 right-4 h-7 w-7 -translate-y-1/2 cursor-pointer text-gray-500 hover:border-red-300 hover:text-red-600 dark:text-gray-400 dark:hover:text-red-400"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </div>
          {hasChildren && (
            <div
              aria-hidden={isCollapsed}
              inert={isCollapsed}
              className={cn(
                'relative grid transition-[grid-template-rows] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none',
                isCollapsed ? 'grid-rows-[0fr]' : 'grid-rows-[1fr]',
              )}
            >
              <span
                aria-hidden="true"
                className="bg-border/60 pointer-events-none absolute top-0 bottom-0 w-px"
                style={{ left: 20 + depth * 16 }}
              />
              <ul role="group" className="min-h-0 overflow-hidden">
                {renderNodes(node.children, depth + 1)}
              </ul>
            </div>
          )}
        </div>
      );
    });

  return (
    <>
      <div ref={containerRef} className="rounded-lg border">
        <div className="text-muted-foreground bg-secondary dark:bg-background/30 flex items-center gap-2 rounded-t-lg border-b py-2.5 pr-[54px] pl-4 text-sm font-medium">
          <span className="flex-1 pl-7">NAME</span>
          <div className="flex shrink-0 items-center gap-3 pl-4 sm:gap-4 md:gap-6">
            <span className="w-16 shrink-0 text-left sm:w-20 md:w-28">
              FILES
            </span>
            <span className="w-32 shrink-0 text-left sm:w-48 md:w-72">
              AI TAGGING
            </span>
          </div>
        </div>
        <div
          role="tree"
          aria-label="Folders"
          className="tree-scrollbar relative max-h-80 overflow-y-auto py-1"
          onClick={() => {
            setSelected(new Set());
            setCurrent(null);
          }}
        >
          {renderNodes(tree, 0)}
        </div>
      </div>

      {menu && (
        <div
          ref={menuRef}
          role="menu"
          tabIndex={-1}
          style={{ top: menu.y, left: menu.x }}
          onPointerDown={(event) => event.stopPropagation()}
          className="bg-popover text-popover-foreground fixed z-50 min-w-44 rounded-md border p-1 shadow-md focus:outline-none"
        >
          <div
            className="text-muted-foreground truncate px-2 py-1 text-xs font-medium"
            title={menu.folderName}
          >
            {menu.folderName}
          </div>
          <hr
            aria-hidden="true"
            className="border-border my-1 border-0 border-t"
          />
          <button
            type="button"
            role="menuitem"
            disabled={actionsPending}
            onClick={() => requestDelete(menu.folderIds)}
            className={cn(menuItemClass, 'text-destructive')}
          >
            Delete
          </button>
        </div>
      )}
    </>
  );
};

export default FolderTree;
