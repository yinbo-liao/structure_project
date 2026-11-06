import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { axe, toHaveNoViolations } from 'jest-axe';
import {
  EmptyState,
  ErrorState,
  ForbiddenState,
  LoadingState,
  ReadOnlyBanner,
} from './AsyncState';

expect.extend(toHaveNoViolations);

describe('AsyncState', () => {
  it('announces loading with a label', () => {
    render(<LoadingState label="Loading materials…" />);
    const status = screen.getByRole('status');
    expect(status).toHaveTextContent('Loading materials…');
    expect(screen.getByLabelText('Loading materials…')).toBeInTheDocument();
  });

  it('renders an empty state with a message and action', () => {
    render(
      <EmptyState
        title="No materials yet"
        message="Import a register to get started."
        action={<button type="button">Import</button>}
      />
    );
    expect(screen.getByText('No materials yet')).toBeInTheDocument();
    expect(screen.getByText('Import a register to get started.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Import' })).toBeInTheDocument();
  });

  it('renders an error alert and calls the retry handler', () => {
    const onRetry = jest.fn();
    render(<ErrorState message="Network down" onRetry={onRetry} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Something went wrong');
    expect(screen.getByText('Network down')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('omits the retry button when no handler is given', () => {
    render(<ErrorState />);
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
  });

  it('renders the forbidden state as an alert', () => {
    render(<ForbiddenState />);
    expect(screen.getByRole('alert')).toHaveTextContent('Access denied');
  });

  it('renders the read-only banner', () => {
    render(<ReadOnlyBanner />);
    expect(screen.getByRole('alert')).toHaveTextContent('Viewer access');
  });

  it('has no accessibility violations', async () => {
    const { container } = render(
      <div>
        <ReadOnlyBanner />
        <EmptyState title="Nothing to show yet" message="Add a record." />
        <ErrorState message="Network down" onRetry={() => undefined} />
      </div>
    );
    expect(await axe(container)).toHaveNoViolations();
  });
});
