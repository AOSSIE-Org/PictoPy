import { Check, ChevronDown, Grid2X2, Grid3X3, Square } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useGalleryView } from '@/hooks/useGalleryView';

export function GalleryViewSelector() {
  const [size, updateSize] = useGalleryView();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-label="Thumbnail size"
          title="Thumbnail size"
        >
          <Grid2X2 className="mr-2 h-4 w-4" />
          Thumbnail size:
          <ChevronDown className="ml-2 h-4 w-4" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {(
          [
            ['small', 'Small', Grid3X3],
            ['medium', 'Medium', Grid2X2],
            ['large', 'Large', Square],
          ] as const
        ).map(([sizeOption, label, Icon]) => (
          <DropdownMenuItem
            key={sizeOption}
            onSelect={() => updateSize(sizeOption)}
          >
            <Icon className="mr-2 h-4 w-4" />
            {label}
            <Check
              className={`ml-auto h-4 w-4 ${size === sizeOption ? 'opacity-100' : 'opacity-0'}`}
            />
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
