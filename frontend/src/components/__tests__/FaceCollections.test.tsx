import userEvent from '@testing-library/user-event';
import { act, fireEvent, render, screen, waitFor, within } from '@/test-utils';
import { FaceCollections } from '@/components/FaceCollections';
import type { Cluster } from '@/types/Media';

const mockNavigate = jest.fn();

jest.mock('react-router', () => ({
  ...jest.requireActual('react-router'),
  useNavigate: () => mockNavigate,
}));

// Never resolves, so the preloaded store is what the component shows.
jest.mock('@/api/api-functions', () => ({
  fetchAllClusters: jest.fn(() => new Promise(() => {})),
}));

jest.mock('@tauri-apps/api/core', () => ({
  invoke: jest.fn().mockResolvedValue(null),
  convertFileSrc: (path: string) => path,
}));

jest.mock('@/components/Dialog/MultiPersonSearchDialog', () => ({
  MultiPersonSearchDialog: () => null,
}));

const makeClusters = (count: number): Cluster[] =>
  Array.from({ length: count }, (_, index) => ({
    cluster_id: `cluster-${index}`,
    cluster_name: `Person ${index}`,
    face_count: count - index,
    video_count: 0,
  }));

const renderWithClusters = (clusters: Cluster[]) =>
  render(<FaceCollections />, {
    preloadedState: { faceClusters: { clusters } },
  });

const getPeople = () => screen.getByRole('group', { name: 'People' });
const getPersonButtons = () => within(getPeople()).getAllByRole('button');

// jsdom does no layout, so give the row the geometry a real browser would.
const setRowGeometry = (
  scrollLeft: number,
  clientWidth: number,
  scrollWidth: number,
) => {
  const row = getPeople();
  Object.defineProperty(row, 'clientWidth', {
    value: clientWidth,
    configurable: true,
  });
  Object.defineProperty(row, 'scrollWidth', {
    value: scrollWidth,
    configurable: true,
  });
  row.scrollLeft = scrollLeft;
  fireEvent.scroll(row);
  return row;
};

const queryArrow = (side: 'left' | 'right') =>
  screen.queryByRole('button', { name: `Scroll people ${side}` });

// jest.setup.ts installs this; tests that replace it put it back afterwards.
const defaultMatchMedia = window.matchMedia;

// Stands in for the system settings read through matchMedia, and lets a test
// change one while the component is open.
const mockMediaQueries = (initial: Record<string, boolean> = {}) => {
  const matches = { ...initial };
  const listeners = new Set<EventListener>();
  window.matchMedia = jest.fn(
    (query: string) =>
      ({
        matches: matches[query] ?? false,
        media: query,
        onchange: null,
        addListener: jest.fn(),
        removeListener: jest.fn(),
        addEventListener: jest.fn((_type: string, listener: EventListener) =>
          listeners.add(listener),
        ),
        removeEventListener: jest.fn((_type: string, listener: EventListener) =>
          listeners.delete(listener),
        ),
        dispatchEvent: jest.fn(),
      }) as MediaQueryList,
  );
  return (query: string, value: boolean) => {
    matches[query] = value;
    act(() => listeners.forEach((listener) => listener(new Event('change'))));
  };
};

describe('FaceCollections', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    localStorage.clear();
    HTMLElement.prototype.scrollBy = jest.fn();
  });

  it('shows the empty state when there are no people', () => {
    renderWithClusters([]);

    expect(screen.getByText(/No face collections found/)).toBeInTheDocument();
  });

  it('shows every person in one row, most photos first', () => {
    renderWithClusters(makeClusters(20).reverse());

    const people = getPersonButtons();
    expect(people).toHaveLength(20);
    expect(people[0]).toHaveTextContent('Person 0');
    expect(people[0]).toHaveTextContent('20 photos');
    expect(people[19]).toHaveTextContent('Person 19');
  });

  describe('scroll arrows', () => {
    it('are hidden when everyone fits', () => {
      renderWithClusters(makeClusters(3));
      setRowGeometry(0, 600, 600);

      expect(queryArrow('left')).not.toBeInTheDocument();
      expect(queryArrow('right')).not.toBeInTheDocument();
    });

    it('only point to where there are more people', () => {
      renderWithClusters(makeClusters(20));

      setRowGeometry(0, 600, 2400);
      expect(queryArrow('left')).not.toBeInTheDocument();
      expect(queryArrow('right')).toBeInTheDocument();

      setRowGeometry(900, 600, 2400);
      expect(queryArrow('left')).toBeInTheDocument();
      expect(queryArrow('right')).toBeInTheDocument();

      setRowGeometry(1800, 600, 2400);
      expect(queryArrow('left')).toBeInTheDocument();
      expect(queryArrow('right')).not.toBeInTheDocument();
    });

    it('scroll the row by one visible width', async () => {
      const user = userEvent.setup();
      renderWithClusters(makeClusters(20));
      const row = setRowGeometry(900, 600, 2400);

      await user.click(
        screen.getByRole('button', { name: 'Scroll people right' }),
      );
      expect(row.scrollBy).toHaveBeenLastCalledWith({
        left: 600,
        behavior: 'smooth',
      });

      await user.click(
        screen.getByRole('button', { name: 'Scroll people left' }),
      );
      expect(row.scrollBy).toHaveBeenLastCalledWith({
        left: -600,
        behavior: 'smooth',
      });
    });
  });

  it('opens a person when they are clicked', async () => {
    const user = userEvent.setup();
    renderWithClusters(makeClusters(3));

    await user.click(screen.getByRole('button', { name: /Person 1/ }));

    expect(mockNavigate).toHaveBeenCalledWith('/person/cluster-1');
  });

  it('moves focus between people with the arrow keys', async () => {
    const user = userEvent.setup();
    renderWithClusters(makeClusters(3));
    const [first, second] = getPersonButtons();

    first.focus();
    await user.keyboard('{ArrowRight}');
    expect(second).toHaveFocus();

    await user.keyboard('{ArrowLeft}');
    expect(first).toHaveFocus();

    await user.keyboard('{ArrowLeft}');
    expect(first).toHaveFocus();
  });

  describe('page counter', () => {
    const queryCounter = () => screen.queryByText(/^Page \d+ of \d+$/);

    it('counts one visible width per page and follows the scroll', () => {
      renderWithClusters(makeClusters(20));

      setRowGeometry(0, 600, 2400);
      expect(queryCounter()).toHaveTextContent('Page 1 of 4');

      setRowGeometry(600, 600, 2400);
      expect(queryCounter()).toHaveTextContent('Page 2 of 4');

      // Nearly at the end, but more people are still to the right.
      setRowGeometry(1700, 600, 2400);
      expect(queryCounter()).toHaveTextContent('Page 3 of 4');

      setRowGeometry(1800, 600, 2400);
      expect(queryCounter()).toHaveTextContent('Page 4 of 4');
    });

    it('is hidden when everyone fits', () => {
      renderWithClusters(makeClusters(3));
      setRowGeometry(0, 600, 600);

      expect(queryCounter()).not.toBeInTheDocument();
    });

    it('is hidden in the Show all grid', async () => {
      const user = userEvent.setup();
      renderWithClusters(makeClusters(18));
      setRowGeometry(0, 600, 2400);

      await user.click(screen.getByRole('button', { name: 'Show all (18)' }));

      expect(queryCounter()).not.toBeInTheDocument();
    });
  });

  describe('show all', () => {
    it('is hidden when everyone fits', () => {
      renderWithClusters(makeClusters(3));
      setRowGeometry(0, 600, 600);

      expect(
        screen.queryByRole('button', { name: /Show all/ }),
      ).not.toBeInTheDocument();
    });

    it('expands to a grid of everyone, 8 across, and collapses back', async () => {
      const user = userEvent.setup();
      renderWithClusters(makeClusters(18));
      setRowGeometry(0, 600, 2400);

      await user.click(screen.getByRole('button', { name: 'Show all (18)' }));

      expect(getPeople()).toHaveClass('grid-cols-8');
      expect(getPersonButtons()).toHaveLength(18);
      expect(queryArrow('right')).not.toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Show less' }));

      expect(getPeople()).not.toHaveClass('grid-cols-8');
      expect(getPersonButtons()).toHaveLength(18);
    });
  });

  describe('dock magnification', () => {
    afterEach(() => {
      window.matchMedia = defaultMatchMedia;
    });

    it('is off by default', () => {
      renderWithClusters(makeClusters(3));

      expect(screen.queryAllByTestId('dock-avatar')).toHaveLength(0);
    });

    it('magnifies every face in the row when turned on', () => {
      localStorage.setItem('pictopy:dockMagnification', 'true');
      renderWithClusters(makeClusters(3));

      expect(screen.getAllByTestId('dock-avatar')).toHaveLength(3);
    });

    it('stays off when the system reduces motion', () => {
      localStorage.setItem('pictopy:dockMagnification', 'true');
      mockMediaQueries({ '(prefers-reduced-motion: reduce)': true });
      renderWithClusters(makeClusters(3));

      expect(screen.queryAllByTestId('dock-avatar')).toHaveLength(0);
    });

    it('turns off when reduced motion is switched on while open', () => {
      localStorage.setItem('pictopy:dockMagnification', 'true');
      const setMediaQuery = mockMediaQueries();
      renderWithClusters(makeClusters(3));
      expect(screen.getAllByTestId('dock-avatar')).toHaveLength(3);

      setMediaQuery('(prefers-reduced-motion: reduce)', true);

      expect(screen.queryAllByTestId('dock-avatar')).toHaveLength(0);
    });

    it('stays off on touch screens', () => {
      localStorage.setItem('pictopy:dockMagnification', 'true');
      mockMediaQueries({ '(pointer: coarse)': true });
      renderWithClusters(makeClusters(3));

      expect(screen.queryAllByTestId('dock-avatar')).toHaveLength(0);
    });

    // A trackpad scroll moves faces without moving the pointer. This scroll
    // stays on the same page, so nothing re-renders the row.
    it('re-measures faces when the row scrolls under a still pointer', async () => {
      localStorage.setItem('pictopy:dockMagnification', 'true');
      renderWithClusters(makeClusters(12));
      const row = setRowGeometry(100, 600, 1800);
      const measure = jest.spyOn(Element.prototype, 'getBoundingClientRect');
      fireEvent.mouseMove(row, { clientX: 300 });
      await waitFor(() => expect(measure).toHaveBeenCalled());
      measure.mockClear();

      setRowGeometry(150, 600, 1800);

      await waitFor(() => expect(measure).toHaveBeenCalled());
      expect(screen.getByText('Page 1 of 3')).toBeInTheDocument();
      measure.mockRestore();
    });
  });
});
