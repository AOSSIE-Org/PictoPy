import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarSeparator,
  useSidebar,
} from '@/components/ui/sidebar';
import {
  Bolt,
  Home,
  Sparkles,
  Heart,
  Video,
  BookImage,
  ClockFading,
  ChevronLeft,
} from 'lucide-react';
import { useLocation, Link } from 'react-router';
import { ROUTES } from '@/constants/routes';
import { getVersion } from '@tauri-apps/api/app';
import { useEffect, useState } from 'react';
<<<<<<< HEAD
import { BackgroundTaskStatusBar } from '@/components/BackgroundTasks/BackgroundTaskStatusBar';
=======
import { Button } from '@/components/ui/button';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';
>>>>>>> upstream/dev

export function AppSidebar() {
  const location = useLocation();
  const [version, setVersion] = useState<string>('1.0.0');
  const { open, toggleSidebar } = useSidebar();
  const toggleLabel = open ? 'Collapse sidebar' : 'Expand sidebar';

  useEffect(() => {
    getVersion().then((version) => {
      setVersion(version);
    });
  }, []);

  const isActive = (path: string) => {
    // Remove leading slash from both paths for comparison
    const currentPath = location.pathname.replace(/^\//, '');
    const menuPath = path.replace(/^\//, '');

    // Handle home route specially (both '/' and '/home' should be active for home)
    if (menuPath === ROUTES.HOME || menuPath === '') {
      return currentPath === ROUTES.HOME || currentPath === '';
    }

    return currentPath === menuPath;
  };

  const menuItems = [
    { name: 'Home', path: `/${ROUTES.HOME}`, icon: Home },
    { name: 'AI Tagging', path: `/${ROUTES.AI}`, icon: Sparkles },
    { name: 'Favourites', path: `/${ROUTES.FAVOURITES}`, icon: Heart },
    { name: 'Videos', path: `/${ROUTES.VIDEOS}`, icon: Video },
    { name: 'Albums', path: `/${ROUTES.ALBUMS}`, icon: BookImage },
    { name: 'Memories', path: `/${ROUTES.MEMORIES}`, icon: ClockFading },
    { name: 'Settings', path: `/${ROUTES.SETTINGS}`, icon: Bolt },
  ];

  return (
    <Sidebar
      variant="sidebar"
      collapsible="icon"
      className="border-border/40 border-r shadow-sm transition-all duration-300 ease-in-out"
    >
      <SidebarHeader className="flex justify-center py-3">
        <div className="text-lg font-semibold">.</div>
      </SidebarHeader>
      <SidebarSeparator className="mx-3 opacity-50" />
      <SidebarContent className="py-4">
        <SidebarMenu className="space-y-2 px-3 transition-[padding] duration-300 group-data-[collapsible=icon]:px-2">
          {menuItems.map((item) => (
            <SidebarMenuItem key={item.path}>
              <SidebarMenuButton
                asChild
                isActive={isActive(item.path)}
                tooltip={item.name}
                className="rounded-sm transition-all duration-200"
              >
                <Link to={item.path} className="flex items-center gap-3">
                  <item.icon className="h-5 w-5" />
                  <span className="font-medium">{item.name}</span>
                </Link>
              </SidebarMenuButton>
            </SidebarMenuItem>
          ))}
        </SidebarMenu>
      </SidebarContent>
      <div className="px-3 pb-3 group-data-[collapsible=icon]:px-0">
        <BackgroundTaskStatusBar />
      </div>
      <SidebarFooter className="border-border/40 mt-auto border-t py-4">
        <div className="flex items-center pr-1 transition-[padding] duration-300 group-data-[collapsible=icon]:pr-0">
          {/* Shrinks to nothing when collapsed, so the toggle keeps its height. */}
          <div
            className={cn(
              'min-w-0 flex-1 overflow-hidden transition-[opacity,visibility] duration-200',
              !open && 'invisible opacity-0',
            )}
          >
            <div className="text-muted-foreground space-y-1 pl-4 text-xs whitespace-nowrap">
              <div className="font-medium">PictoPy v{version}</div>
              <div>© {new Date().getFullYear()} PictoPy</div>
            </div>
          </div>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                onClick={toggleSidebar}
                aria-label={toggleLabel}
                className="hover:bg-accent h-8 w-8"
              >
                <ChevronLeft
                  className={cn(
                    'h-5 w-5 transition-transform duration-300 ease-in-out',
                    !open && 'rotate-180',
                  )}
                />
              </Button>
            </TooltipTrigger>
            <TooltipContent side="right">
              <p>{toggleLabel}</p>
            </TooltipContent>
          </Tooltip>
        </div>
      </SidebarFooter>
    </Sidebar>
  );
}
