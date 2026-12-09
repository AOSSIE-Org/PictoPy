import { render, screen } from '@/test-utils';
import userEvent from '@testing-library/user-event';
import { GalleryGrid } from '../GalleryGrid';
import { GalleryViewSelector } from '../GalleryViewSelector';

describe('GalleryGrid', () => {
  beforeEach(() => localStorage.clear());

  it('responds to shared view and size changes with a responsive minimum width', async () => {
    const user = userEvent.setup();
    render(
      <>
        <GalleryViewSelector />
        <GalleryGrid>Photo</GalleryGrid>
      </>,
    );

    const grid = document.querySelector('[data-gallery-size]');
    if (!(grid instanceof HTMLElement)) throw new Error('Gallery grid missing');
    expect(grid).toHaveAttribute('data-gallery-size', 'medium');
    expect(grid).toHaveStyle({ gap: '12px' });

    const sizeSelector = screen.getByRole('button', {
      name: 'Thumbnail size',
    });
    expect(sizeSelector).not.toHaveTextContent(/thumbnail size/i);

    await user.click(sizeSelector);
    await user.click(screen.getByRole('menuitem', { name: /Small/ }));

    expect(grid).toHaveAttribute('data-gallery-size', 'small');
    expect(grid).toHaveStyle({ gap: '12px' });
    expect(grid.style.gridTemplateColumns).toContain('min(100%, 160px)');

    await user.click(sizeSelector);
    await user.click(screen.getByRole('menuitem', { name: /Large/ }));

    expect(grid).toHaveAttribute('data-gallery-size', 'large');
    expect(grid).toHaveStyle({ gap: '12px' });
    expect(grid.style.gridTemplateColumns).toContain('min(100%, 288px)');

    await user.click(sizeSelector);
    await user.click(screen.getByRole('menuitem', { name: /Medium/ }));

    expect(grid).toHaveAttribute('data-gallery-size', 'medium');
    expect(grid).toHaveStyle({ gap: '12px' });
    expect(grid.style.gridTemplateColumns).toContain('min(100%, 224px)');
  });
});
