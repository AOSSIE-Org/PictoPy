import { render, screen, fireEvent } from '@testing-library/react';
import {
  ChronologicalMediaGallery,
  MonthMarker,
} from '../ChronologicalMediaGallery';

type TestMediaItem = {
  id: string;
  label: string;
  metadata?: { date_created: string | null };
};

const originalResizeObserver = global.ResizeObserver;

beforeAll(() => {
  global.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});

afterAll(() => {
  global.ResizeObserver = originalResizeObserver;
});

const sampleItems: TestMediaItem[] = [
  {
    id: 'older-1',
    label: 'Older Item',
    metadata: { date_created: '2024-03-10T10:00:00Z' },
  },
  {
    id: 'newer-1',
    label: 'Newer Item 1',
    metadata: { date_created: '2025-07-02T10:00:00Z' },
  },
  {
    id: 'newer-2',
    label: 'Newer Item 2',
    metadata: { date_created: '2025-07-15T10:00:00Z' },
  },
  {
    id: 'no-date',
    label: 'Undated Item',
    metadata: { date_created: null },
  },
];

describe('ChronologicalMediaGallery', () => {
  test('groups items in descending year/month order with singular and plural labels', () => {
    const { container } = render(
      <ChronologicalMediaGallery
        items={sampleItems}
        itemLabel={{ singular: 'video', plural: 'videos' }}
        renderItem={(item) => <span>{item.label}</span>}
      />,
    );

    const sections = Array.from(
      container.querySelectorAll('[data-timeline-month]'),
    ).map((el) => el.getAttribute('data-timeline-month'));

    expect(sections).toEqual(['2025-07', '2024-03']);
    expect(screen.getByText('2 videos')).toBeInTheDocument();
    expect(screen.getByText('1 video')).toBeInTheDocument();
    expect(screen.queryByText('Undated Item')).not.toBeInTheDocument();
  });

  test('passes flattened chronological index to renderItem and sorted list to renderViewer', () => {
    const onItemClick = jest.fn();
    let viewerIds: string[] = [];

    render(
      <ChronologicalMediaGallery
        items={sampleItems}
        itemLabel={{ singular: 'image', plural: 'images' }}
        renderItem={(item, idx) => (
          <button type="button" onClick={() => onItemClick(item.id, idx)}>
            {item.label}
          </button>
        )}
        renderViewer={(sorted) => {
          viewerIds = sorted.map((item) => item.id);
          return <div data-testid="viewer-count">{sorted.length}</div>;
        }}
      />,
    );

    expect(viewerIds).toEqual(['newer-1', 'newer-2', 'older-1']);
    expect(screen.getByTestId('viewer-count')).toHaveTextContent('3');

    fireEvent.click(screen.getByRole('button', { name: 'Older Item' }));
    expect(onItemClick).toHaveBeenCalledWith('older-1', 2);

    fireEvent.click(screen.getByRole('button', { name: 'Newer Item 1' }));
    expect(onItemClick).toHaveBeenCalledWith('newer-1', 0);
  });

  test('renders optional title and titleRight when showTitle is enabled', () => {
    render(
      <ChronologicalMediaGallery
        items={sampleItems}
        itemLabel={{ singular: 'image', plural: 'images' }}
        showTitle
        title="My Photos"
        titleRight={<span>Action</span>}
        renderItem={(item) => <span>{item.label}</span>}
      />,
    );

    expect(
      screen.getByRole('heading', { name: 'My Photos' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Action')).toBeInTheDocument();
  });

  test('reports month markers via onMonthOffsetsChange and clears them when empty', () => {
    const onMonthOffsetsChange = jest.fn<void, [MonthMarker[]]>();

    const { rerender } = render(
      <ChronologicalMediaGallery
        items={sampleItems}
        itemLabel={{ singular: 'image', plural: 'images' }}
        onMonthOffsetsChange={onMonthOffsetsChange}
        renderItem={(item) => <span>{item.label}</span>}
      />,
    );

    const lastCall =
      onMonthOffsetsChange.mock.calls[
        onMonthOffsetsChange.mock.calls.length - 1
      ][0];
    expect(lastCall).toHaveLength(2);
    expect(lastCall.map((m) => m.year).sort()).toEqual(['2024', '2025']);

    rerender(
      <ChronologicalMediaGallery<TestMediaItem>
        items={[]}
        itemLabel={{ singular: 'image', plural: 'images' }}
        onMonthOffsetsChange={onMonthOffsetsChange}
        renderItem={(item) => <span>{item.label}</span>}
      />,
    );

    const emptyCall =
      onMonthOffsetsChange.mock.calls[
        onMonthOffsetsChange.mock.calls.length - 1
      ][0];
    expect(emptyCall).toEqual([]);
  });
});
