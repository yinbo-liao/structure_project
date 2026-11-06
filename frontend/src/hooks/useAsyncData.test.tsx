import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { useAsyncData } from './useAsyncData';

interface HarnessProps {
  loader: (signal: AbortSignal) => Promise<string>;
  projectId?: number | null;
  enabled?: boolean;
}

const Harness: React.FC<HarnessProps> = ({ loader, projectId = 1, enabled = true }) => {
  const { data, loading, error, reload } = useAsyncData(loader, [projectId], {
    enabled: enabled && projectId !== null,
  });
  return (
    <div>
      <span data-testid="state">
        {loading ? 'loading' : error ? `error:${error}` : `data:${data ?? 'none'}`}
      </span>
      <button type="button" onClick={reload}>
        reload
      </button>
    </div>
  );
};

describe('useAsyncData', () => {
  it('loads data and clears the loading state', async () => {
    const loader = jest.fn().mockResolvedValue('rows');
    render(<Harness loader={loader} />);

    expect(screen.getByTestId('state')).toHaveTextContent('loading');
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('data:rows')
    );
  });

  it('exposes the error message from the API detail field', async () => {
    const loader = jest
      .fn()
      .mockRejectedValue({ response: { data: { detail: 'Project not found' } } });
    render(<Harness loader={loader} />);

    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('error:Project not found')
    );
  });

  it('does not fetch while disabled and starts when enabled changes', async () => {
    const loader = jest.fn().mockResolvedValue('rows');
    const { rerender } = render(<Harness loader={loader} projectId={null} />);
    expect(loader).not.toHaveBeenCalled();
    expect(screen.getByTestId('state')).toHaveTextContent('data:none');

    rerender(<Harness loader={loader} projectId={2} />);
    await waitFor(() => expect(loader).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('data:rows')
    );
  });

  it('refetches when reload is clicked', async () => {
    const loader = jest
      .fn()
      .mockResolvedValueOnce('first')
      .mockResolvedValueOnce('second');
    render(<Harness loader={loader} />);

    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('data:first')
    );
    fireEvent.click(screen.getByRole('button', { name: 'reload' }));
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('data:second')
    );
    expect(loader).toHaveBeenCalledTimes(2);
  });

  it('ignores a stale response from a previous project', async () => {
    let resolveFirst: (value: string) => void = () => undefined;
    const first = new Promise<string>((resolve) => {
      resolveFirst = resolve;
    });
    const loader = jest
      .fn()
      .mockImplementationOnce(() => first)
      .mockResolvedValueOnce('second-project');

    const { rerender } = render(<Harness loader={loader} projectId={1} />);
    rerender(<Harness loader={loader} projectId={2} />);

    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('data:second-project')
    );
    resolveFirst('stale-first-project');
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getByTestId('state')).toHaveTextContent('data:second-project');
  });
});
