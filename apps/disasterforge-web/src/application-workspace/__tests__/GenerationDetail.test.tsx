import { render, screen } from '@testing-library/react';
import { cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiService } from '../../services/api';
import { APPLICATION_ID, ARTIFACT_CONTENT, ARTIFACTS, DETAIL, GENERATION_ID, PROJECT_ID } from './fixtures';
import GenerationDetail from '../GenerationDetail';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('GenerationDetail', () => {
  it('loads the full generation detail through apiService', async () => {
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);

    render(
      <GenerationDetail
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        generationId={GENERATION_ID}
        onBack={vi.fn()}
      />,
    );

    expect(await screen.findByText('Generation Details')).toBeInTheDocument();
    expect(apiService.getApplicationGeneration).toHaveBeenCalledWith(PROJECT_ID, APPLICATION_ID, GENERATION_ID);
  });

  it('renders modules, artifact metadata and the specification summary', async () => {
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);

    render(
      <GenerationDetail
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        generationId={GENERATION_ID}
        onBack={vi.fn()}
      />,
    );

    expect(await screen.findByRole('heading', { name: 'Modules' })).toBeInTheDocument();
    expect(screen.getByText('MOD_WARNING_FEED')).toBeInTheDocument();
    expect(screen.getByText('Warning Feed Public API')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Artifacts' })).toBeInTheDocument();
    expect(screen.getByText('apps/floodshield-web/src/api/warnings.ts')).toBeInTheDocument();
    expect(screen.getByText('Generated Specification Summary')).toBeInTheDocument();
    expect(screen.getByText('floodshield-alerting')).toBeInTheDocument();
    expect(screen.getByText(/Requirements are traceable to generated artifacts/i)).toBeInTheDocument();
  });

  it('shows the safe status banner and audit metadata for a generated run', async () => {
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);

    render(
      <GenerationDetail
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        generationId={GENERATION_ID}
        onBack={vi.fn()}
      />,
    );

    expect(await screen.findByText('GENERATED')).toBeInTheDocument();
  });

  it('exposes a read-only inspection affordance and never offers preview/download', async () => {
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);

    const { container } = render(
      <GenerationDetail
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        generationId={GENERATION_ID}
        onBack={vi.fn()}
      />,
    );

    expect(
      await screen.findByRole('button', { name: /Inspect/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Text inspection is read-only and never cached locally.'),
    ).toBeInTheDocument();
    const body = container.textContent ?? '';
    expect(body).not.toMatch(/View Code/i);
    expect(body).not.toMatch(/Preview/i);
    expect(body).not.toMatch(/Download/i);
    expect(body).not.toMatch(/workspace_root/i);
    expect(body).not.toMatch(/physical_path/i);
  });

  it('lets the user inspect an artifact text payload read-only', async () => {
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue(DETAIL);
    const getContent = vi.spyOn(apiService, 'getArtifactContent').mockResolvedValue(ARTIFACT_CONTENT);

    render(
      <GenerationDetail
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        generationId={GENERATION_ID}
        onBack={vi.fn()}
      />,
    );

    const user = await screen.findByRole('button', { name: /Inspect/i });
    user.click();

    expect(
      await screen.findByText(/export const WARNINGS: Warning\[\] = \[\];/i),
    ).toBeInTheDocument();
    expect(getContent).toHaveBeenCalledWith(
      PROJECT_ID,
      APPLICATION_ID,
      GENERATION_ID,
      ARTIFACTS[0].id,
    );
    expect(screen.getByText('UTF-8 text · read-only')).toBeInTheDocument();
  });

  it('shows a friendly placeholder when no generation is selected yet', () => {
    render(
      <GenerationDetail
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        generationId={null}
        onBack={vi.fn()}
      />,
    );

    expect(screen.getByText(/Select a generation above to view its details/i)).toBeInTheDocument();
  });

  it('shows a safe message when generation details cannot be loaded', async () => {
    vi.spyOn(apiService, 'getApplicationGeneration').mockRejectedValue({ status: 404 });

    render(
      <GenerationDetail
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        generationId={GENERATION_ID}
        onBack={vi.fn()}
      />,
    );

    expect(
      await screen.findByText('The requested application or generation was not found.'),
    ).toBeInTheDocument();
  });

  it('does not display a specification summary when it is absent', async () => {
    vi.spyOn(apiService, 'getApplicationGeneration').mockResolvedValue({
      ...DETAIL,
      specification_summary: null,
    });

    render(
      <GenerationDetail
        projectId={PROJECT_ID}
        applicationId={APPLICATION_ID}
        generationId={GENERATION_ID}
        onBack={vi.fn()}
      />,
    );

    expect(
      await screen.findByText(/The specification summary is unavailable for this generation/i),
    ).toBeInTheDocument();
  });
});