import { render, screen } from '@testing-library/react';
import { cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiService } from '../../services/api';
import { APPLICATION, DETAIL, GENERATION, PROJECT_ID, SECOND_APPLICATION } from './fixtures';
import ApplicationWorkspace from '../ApplicationWorkspace';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('ApplicationWorkspace (integration)', () => {
  it('routes reads through the existing apiService and never calls fetch directly', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('direct fetch must not be used'));
    vi.spyOn(apiService, 'listApplications').mockResolvedValue([APPLICATION, SECOND_APPLICATION]);
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([GENERATION]);
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);

    render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    expect(await screen.findByText('FloodShield Alerting App')).toBeInTheDocument();
    expect(screen.getByText('Emergency Dispatch Console')).toBeInTheDocument();
    expect(apiService.listApplications).toHaveBeenCalledWith(PROJECT_ID);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('drills into application, generation history and generation detail views', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiService, 'listApplications').mockResolvedValue([APPLICATION]);
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([GENERATION]);
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);

    render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByText('FloodShield Alerting App'));
    expect(await screen.findByText('Generation History')).toBeInTheDocument();
    expect(screen.getAllByText('Public flood-risk alerting dashboard.')).not.toHaveLength(0);

    await user.click(screen.getByText('Generation 1'));
    expect(await screen.findByText('Generation Details')).toBeInTheDocument();
    expect(screen.getByText('MOD_WARNING_FEED')).toBeInTheDocument();
    expect(screen.getByText('floodshield-alerting')).toBeInTheDocument();
    expect(apiService.getApplicationGeneration).toHaveBeenCalledWith(
      PROJECT_ID,
      APPLICATION.id,
      GENERATION.id,
    );
  });

  it('shows a placeholder until an application is selected', async () => {
    vi.spyOn(apiService, 'listApplications').mockResolvedValue([APPLICATION]);

    render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    expect(
      await screen.findByText(/Select an application from the list/i),
    ).toBeInTheDocument();
  });

  it('shows the empty list state with a hint and the generate form', async () => {
    vi.spyOn(apiService, 'listApplications').mockResolvedValue([]);

    render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    expect(
      await screen.findByText(/No applications have been generated for this project yet/i),
    ).toBeInTheDocument();
    expect(screen.getByText('Generate a New Application')).toBeInTheDocument();
  });

  it('refreshes the application list via the refresh control', async () => {
    const user = userEvent.setup();
    const list = vi.spyOn(apiService, 'listApplications').mockResolvedValue([APPLICATION]);

    render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    await screen.findByText('FloodShield Alerting App');
    expect(list).toHaveBeenCalledTimes(1);

    await user.click(screen.getByTitle('Refresh applications'));
    expect(list).toHaveBeenCalledTimes(2);
  });

  it('never surfaces backend internal paths or content labels anywhere in the workspace', async () => {
    vi.spyOn(apiService, 'listApplications').mockResolvedValue([APPLICATION]);
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([GENERATION]);
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);

    const { container } = render(<ApplicationWorkspace projectId={PROJECT_ID} />);
    await screen.findByText('FloodShield Alerting App');

    const body = container.textContent ?? '';
    expect(body.toLowerCase()).not.toContain('workspace_root');
    expect(body.toLowerCase()).not.toContain('physical_path');
    expect(body).not.toMatch(/View Code/i);
    expect(body).not.toMatch(/Download/i);
  });
});