import { render, screen } from '@/test-utils';
import userEvent from '@testing-library/user-event';
import { GalleryGrid } from '../GalleryGrid';
import { GalleryViewSelector } from '../GalleryViewSelector';

describe('GalleryGrid', () => {
  beforeEach(() => localStorage.clear());

  it('responds to shared size changes while keeping fixed thumbnail tracks', async () => {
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
    expect(grid).toHaveClass('grid', 'justify-center', 'p-3');
    expect(grid.style.gridTemplateColumns).toBe('repeat(auto-fill, 224px)');

    const sizeSelector = screen.getByRole('button', {
      name: 'Thumbnail size',
    });
    expect(sizeSelector).not.toHaveTextContent(/thumbnail size/i);

    await user.click(sizeSelector);
    await user.click(screen.getByRole('menuitem', { name: /Small/ }));

    expect(grid).toHaveAttribute('data-gallery-size', 'small');
    expect(grid).toHaveStyle({ gap: '12px' });
    expect(grid.style.gridTemplateColumns).toBe('repeat(auto-fill, 160px)');

    await user.click(sizeSelector);
    await user.click(screen.getByRole('menuitem', { name: /Large/ }));

    expect(grid).toHaveAttribute('data-gallery-size', 'large');
    expect(grid).toHaveStyle({ gap: '12px' });
    expect(grid.style.gridTemplateColumns).toBe('repeat(auto-fill, 288px)');

    await user.click(sizeSelector);
    await user.click(screen.getByRole('menuitem', { name: /Medium/ }));

    expect(grid).toHaveAttribute('data-gallery-size', 'medium');
    expect(grid).toHaveStyle({ gap: '12px' });
    expect(grid.style.gridTemplateColumns).toBe('repeat(auto-fill, 224px)');
  });
});
