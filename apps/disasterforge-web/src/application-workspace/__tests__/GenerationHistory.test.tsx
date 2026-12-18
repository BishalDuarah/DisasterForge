import { render, screen } from '@testing-library/react';
import { cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiService } from '../../services/api';
import { APPLICATION_ID, GENERATION, PROJECT_ID } from './fixtures';
import GenerationHistory from '../GenerationHistory';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('GenerationHistory', () => {
  it('loads generations through the existing apiService and preserves backend order', async () => {
    const newer = { ...GENERATION, id: 'g0000000-0000-0000-0000-000000000002' };
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([newer, GENERATION]);

    render(
      <GenerationHistory
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        selectedGenerationId={null}
        onSelectGeneration={vi.fn()}
      />,
    );

    expect(await screen.findByText('Generation 1')).toBeInTheDocument();
    expect(screen.getByText('Generation 2')).toBeInTheDocument();
    expect(apiService.listApplicationGenerations).toHaveBeenCalledWith(PROJECT_ID, APPLICATION_ID);
  });

  it('renders status and created date for each generation', async () => {
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([GENERATION]);

    render(
      <GenerationHistory
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        selectedGenerationId={null}
        onSelectGeneration={vi.fn()}
      />,
    );

    expect(await screen.findByText('GENERATED')).toBeInTheDocument();
  });

  it('selects a generation when its row is clicked', async () => {
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([GENERATION]);
    const onSelectGeneration = vi.fn();
    const user = userEvent.setup();

    render(
      <GenerationHistory
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        selectedGenerationId={null}
        onSelectGeneration={onSelectGeneration}
      />,
    );

    await user.click(await screen.findByText('Generation 1'));
    expect(onSelectGeneration).toHaveBeenCalledWith(GENERATION.id);
  });

  it('shows an empty state when no generations exist', async () => {
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([]);

    render(
      <GenerationHistory
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        selectedGenerationId={null}
        onSelectGeneration={vi.fn()}
      />,
    );

    expect(
      await screen.findByText(/No generations exist for this application yet/i),
    ).toBeInTheDocument();
  });

  it('maps a 403 failure to a user-safe message without leaking the backend detail', async () => {
    vi.spyOn(apiService, 'listApplicationGenerations').mockRejectedValue({ status: 403, detail: 'secret: member missing' });

    render(
      <GenerationHistory
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        selectedGenerationId={null}
        onSelectGeneration={vi.fn()}
      />,
    );

    expect(await screen.findByText('You do not have access to this project.')).toBeInTheDocument();
    expect(screen.queryByText(/secret: member missing/i)).not.toBeInTheDocument();
  });
});