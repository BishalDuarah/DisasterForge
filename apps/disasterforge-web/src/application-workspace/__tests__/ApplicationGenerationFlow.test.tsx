import { render, screen, cleanup, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiService } from '../../services/api';
import {
  APPLICATION,
  APPLICATION_ID,
  ARTIFACTS,
  ARTIFACT_CONTENT,
  DETAIL,
  GENERATION,
  GENERATION_AUDIT,
  GENERATION_ID,
  GENERATE_RESPONSE,
  PROJECT_ID,
  SOURCE_PLAN_ID,
  TEMPLATE_ID,
  TECHNOLOGY_PROFILE_ID,
} from './fixtures';
import ApplicationWorkspace from '../ApplicationWorkspace';
import type { GenerateApplicationResponse } from '../../services/api';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const USER_REQUEST = 'Build a flood-risk alerting dashboard.';

function fillValidForm() {
  fireEvent.change(screen.getByLabelText(/Source Plan ID/i), {
    target: { value: `  ${SOURCE_PLAN_ID}  ` },
  });
  fireEvent.change(screen.getByLabelText(/Template ID/i), { target: { value: TEMPLATE_ID } });
  fireEvent.change(screen.getByLabelText(/Technology Profile ID/i), {
    target: { value: TECHNOLOGY_PROFILE_ID },
  });
  fireEvent.change(screen.getByLabelText(/What should the application do/i), {
    target: { value: USER_REQUEST },
  });
}

describe('ApplicationGenerationFlow (end-to-end)', () => {
  it('generates, shows the in-flight state, then refreshes reads and allows artifact inspection', async () => {
    const user = userEvent.setup();
    let resolveGenerate!: (value: GenerateApplicationResponse) => void;
    const generate = vi
      .spyOn(apiService, 'generateApplication')
      .mockReturnValue(new Promise((resolve) => (resolveGenerate = resolve)));

    const listApplications = vi
      .spyOn(apiService, 'listApplications')
      .mockReturnValueOnce(Promise.resolve([]))
      .mockResolvedValue([APPLICATION]);
    const listGenerations = vi
      .spyOn(apiService, 'listApplicationGenerations')
      .mockResolvedValue([GENERATION]);
    const getDetail = vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);
    const getContent = vi.spyOn(apiService, 'getArtifactContent').mockResolvedValue(ARTIFACT_CONTENT);

    const { container } = render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    expect(
      await screen.findByText(/No applications have been generated for this project yet/i),
    ).toBeInTheDocument();
    expect(screen.getByText('Generate a New Application')).toBeInTheDocument();

    fillValidForm();
    await user.click(screen.getByRole('button', { name: /Generate Application/i }));

    // In-flight: generation request accepted, submission pending, button locked.
    expect(generate).toHaveBeenCalledWith(PROJECT_ID, {
      source_plan_id: SOURCE_PLAN_ID,
      template_id: TEMPLATE_ID,
      technology_profile_id: TECHNOLOGY_PROFILE_ID,
      user_request: USER_REQUEST,
    });
    expect(await screen.findByRole('button', { name: /Generating.../i })).toBeDisabled();
    expect(screen.getByText(/Submitting your request to the generation service/i)).toBeInTheDocument();

    // Success: reads are refreshed as authoritative and the new generation is selected.
    resolveGenerate(GENERATE_RESPONSE);
    expect(await screen.findByText(/Generation submitted/i)).toBeInTheDocument();
    expect(await screen.findByText('Generation Details')).toBeInTheDocument();
    expect(listApplications).toHaveBeenCalledTimes(2);
    expect(listGenerations).toHaveBeenCalledWith(PROJECT_ID, APPLICATION_ID);
    expect(getDetail).toHaveBeenCalledWith(PROJECT_ID, APPLICATION_ID, GENERATION_ID);

    // Detail surfaces the user request and module/detail data from the read API.
    expect(await screen.findByText(USER_REQUEST)).toBeInTheDocument();
    expect(screen.getByText('MOD_WARNING_FEED')).toBeInTheDocument();
    expect(screen.getByText('floodshield-alerting')).toBeInTheDocument();

    // Inspect the artifact through the read-only content endpoint.
    await user.click(screen.getByRole('button', { name: /Inspect/i }));
    const inspected = await screen.findByTestId('artifact-content');
    expect(inspected.textContent?.trim()).toBe(ARTIFACT_CONTENT.content.trim());
    expect(getContent).toHaveBeenCalledWith(PROJECT_ID, APPLICATION_ID, GENERATION_ID, ARTIFACTS[0].id);

    // Backend internal paths are never surfaced anywhere in the flow.
    const body = container.textContent ?? '';
    expect(body.toLowerCase()).not.toContain('workspace_root');
    expect(body.toLowerCase()).not.toContain('physical_path');
    expect(body).not.toMatch(/View Code/i);
    expect(body).not.toMatch(/Download/i);
  });

  it('maps a provider failure (502) to a safe message and never selects an application', async () => {
    const user = userEvent.setup();
    const generate = vi
      .spyOn(apiService, 'generateApplication')
      .mockRejectedValue({ status: 502, detail: 'upstream secret detail' });
    vi.spyOn(apiService, 'listApplications').mockResolvedValue([]);
    const getDetail = vi.spyOn(apiService, 'getApplicationGeneration');

    render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    await screen.findByText('Generate a New Application');
    fillValidForm();
    await user.click(screen.getByRole('button', { name: /Generate Application/i }));

    expect(await screen.findByTestId('generate-error')).toHaveTextContent(
      'The generation service is temporarily unavailable.',
    );
    expect(generate).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/upstream secret detail/i)).not.toBeInTheDocument();
    expect(getDetail).not.toHaveBeenCalled();
    expect(screen.getByText('Generate a New Application')).toBeInTheDocument();
  });

  it.each([
    [415, 'This artifact is not readable as text.'],
    [422, 'This artifact cannot be inspected.'],
  ])('surfaces a mapped %s artifact error without leaking backend detail', async (status, message) => {
    const user = userEvent.setup();
    vi.spyOn(apiService, 'listApplications').mockResolvedValue([APPLICATION]);
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([GENERATION]);
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);
    vi.spyOn(apiService, 'getArtifactContent').mockRejectedValue({
      status,
      detail: 'backend internal path leaked?',
    });

    const { container } = render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByText('FloodShield Alerting App'));
    await user.click(await screen.findByText('Generation 1'));
    expect(await screen.findByText('Generation Details')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Inspect/i }));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(container.textContent ?? '').not.toMatch(/backend internal path leaked/i);
  });

  it('shows a rejected generation banner when an observed generation failed', async () => {
    const user = userEvent.setup();
    const failedDetail = {
      ...DETAIL,
      generation: {
        ...GENERATION_AUDIT,
        status: 'FAILED',
        error_code: 'GEN_CONFLICT',
        error_message: 'internal: artifact destination already exists',
      },
    };
    vi.spyOn(apiService, 'listApplications').mockResolvedValue([APPLICATION]);
    vi.spyOn(apiService, 'listApplicationGenerations').mockResolvedValue([GENERATION]);
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(failedDetail);

    const { container } = render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByText('FloodShield Alerting App'));
    await user.click(await screen.findByText('Generation 1'));

    expect(await screen.findByText('Generation Details')).toBeInTheDocument();
    expect(screen.getByText('Generation failed (GEN_CONFLICT).')).toBeInTheDocument();
    expect(container.textContent ?? '').not.toContain('internal: artifact destination already exists');
  });

it('surfaces a safe message when the initial application list read fails', async () => {
    vi.spyOn(apiService, 'listApplications').mockRejectedValue({
      status: 403,
      detail: 'secret: member missing for project',
    });

    const { container } = render(<ApplicationWorkspace projectId={PROJECT_ID} />);

    expect(await screen.findByText('You do not have access to this project.')).toBeInTheDocument();
    expect(container.textContent ?? '').not.toMatch(/secret: member missing/i);
  });
});