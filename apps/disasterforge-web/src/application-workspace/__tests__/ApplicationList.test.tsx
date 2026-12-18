import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup } from '@testing-library/react';
import { APPLICATION, SECOND_APPLICATION } from './fixtures';
import ApplicationList from '../ApplicationList';

afterEach(cleanup);

describe('ApplicationList', () => {
  it('renders applications with status and metadata', () => {
    render(
      <ApplicationList
        applications={[APPLICATION, SECOND_APPLICATION]}
        loading={false}
        error={null}
        selectedId={null}
        onSelect={vi.fn()}
        onRefresh={vi.fn()}
      />,
    );
    expect(screen.getByText('FloodShield Alerting App')).toBeInTheDocument();
    expect(screen.getByText('Emergency Dispatch Console')).toBeInTheDocument();
    expect(screen.getByText('GENERATED')).toBeInTheDocument();
    expect(screen.getByText('DRAFT')).toBeInTheDocument();
    expect(screen.getByText(/Applications/)).toBeInTheDocument();
  });

  it('shows a count of applications when loaded', () => {
    render(
      <ApplicationList
        applications={[APPLICATION, SECOND_APPLICATION]}
        loading={false}
        error={null}
        selectedId={null}
        onSelect={vi.fn()}
        onRefresh={vi.fn()}
      />,
    );
    expect(screen.getByText('(2)')).toBeInTheDocument();
  });

  it('calls onSelect when an application row is clicked', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <ApplicationList
        applications={[APPLICATION]}
        loading={false}
        error={null}
        selectedId={null}
        onSelect={onSelect}
        onRefresh={vi.fn()}
      />,
    );
    await user.click(screen.getByText('FloodShield Alerting App'));
    expect(onSelect).toHaveBeenCalledWith(APPLICATION.id);
  });

  it('shows an empty state when there are no applications', () => {
    render(
      <ApplicationList
        applications={[]}
        loading={false}
        error={null}
        selectedId={null}
        onSelect={vi.fn()}
        onRefresh={vi.fn()}
      />,
    );
    expect(screen.getByText(/No applications have been generated for this project yet/i)).toBeInTheDocument();
  });

  it('shows a loading state while requests are in flight', () => {
    render(
      <ApplicationList
        applications={[]}
        loading
        error={null}
        selectedId={null}
        onSelect={vi.fn()}
        onRefresh={vi.fn()}
      />,
    );
    expect(screen.getByText('Loading applications...')).toBeInTheDocument();
  });

  it('renders a safe error message instead of the raw backend detail', () => {
    render(
      <ApplicationList
        applications={[]}
        loading={false}
        error="You do not have access to this project."
        selectedId={null}
        onSelect={vi.fn()}
        onRefresh={vi.fn()}
      />,
    );
    expect(screen.getByText('You do not have access to this project.')).toBeInTheDocument();
  });
});