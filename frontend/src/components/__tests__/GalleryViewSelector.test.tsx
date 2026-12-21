import { screen, render } from '@/test-utils';
import userEvent from '@testing-library/user-event';
import { GalleryViewSelector } from '../GalleryViewSelector';

describe('GalleryViewSelector', () => {
  beforeEach(() => localStorage.clear());

  it('offers only Small, Medium and Large with Medium selected by default', async () => {
    const user = userEvent.setup();
    render(<GalleryViewSelector />);

    const trigger = screen.getByRole('button', { name: 'Thumbnail size' });
    await user.tab();
    expect(trigger).toHaveFocus();
    await user.keyboard('{ArrowDown}');

    expect(screen.queryByRole('menuitemradio')).toBeNull();
    expect(screen.getAllByRole('menuitem')).toHaveLength(3);
    expect(screen.getByRole('menuitem', { name: /Small/ })).toBeTruthy();
    const mediumOption = screen.getByRole('menuitem', { name: /Medium/ });
    expect(mediumOption.querySelector('.lucide-check')).toHaveClass(
      'opacity-100',
    );
    expect(screen.getByRole('menuitem', { name: /Large/ })).toBeTruthy();

    await user.keyboard('{Enter}');
    expect(
      JSON.parse(localStorage.getItem('pictopy-gallery-view') ?? 'null'),
    ).toEqual({
      size: 'small',
    });
  });
});
