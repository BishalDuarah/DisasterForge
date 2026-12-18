import { render, screen } from '@testing-library/react';
import { cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiService } from '../../services/api';
import {
  APPLICATION_ID,
  ARTIFACT_CONTENT,
  ARTIFACTS,
  GENERATION_ID,
  PROJECT_ID,
} from './fixtures';
import ArtifactInspector from '../ArtifactInspector';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function renderInspector(onClose = vi.fn()) {
  return render(
    <ArtifactInspector
      projectId={PROJECT_ID}
      applicationId={APPLICATION_ID}
      generationId={GENERATION_ID}
      artifactId={ARTIFACTS[0].id}
      artifactPath={ARTIFACTS[0].artifact_path}
      onClose={onClose}
    />,
  );
}

describe('ArtifactInspector', () => {
  it('renders the artifact text payload as literal text', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockResolvedValue(ARTIFACT_CONTENT);

    renderInspector();

    const pre = await screen.findByTestId('artifact-content');
    expect(pre.textContent).toContain('export const WARNINGS: Warning[] = [];');
  });

  it('renders script tags as inert literal text (no HTML injection)', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockResolvedValue({
      ...ARTIFACT_CONTENT,
      content: '<script>alert("xss")</script>\n<body onload="evil()">\n',
    });

    renderInspector();

    const pre = await screen.findByTestId('artifact-content');
    expect(pre.textContent).toContain('<script>alert("xss")</script>');
    expect(pre.querySelector('script')).toBeNull();
  });

  it('shows a loading state while reading', async () => {
    let resolveRequest: (value: typeof ARTIFACT_CONTENT) => void = () => {};
    vi.spyOn(apiService, 'getArtifactContent').mockImplementation(
      () => new Promise((resolve) => {
        resolveRequest = resolve;
      }),
    );

    renderInspector();

    expect(screen.getByText('Reading artifact text...')).toBeInTheDocument();
    resolveRequest(ARTIFACT_CONTENT);
    expect(await screen.findByTestId('artifact-content')).toBeInTheDocument();
  });

  it('shows size and sha-256 metadata for the served payload', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockResolvedValue(ARTIFACT_CONTENT);

    renderInspector();

    expect(await screen.findByText(/Size:/)).toBeInTheDocument();
    expect(screen.getByText(/SHA-256:/)).toBeInTheDocument();
    expect(screen.getByText('UTF-8 text · read-only')).toBeInTheDocument();
  });

  it('maps a missing artifact (404) to a user-safe message', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockRejectedValue({ status: 404 });

    renderInspector();

    expect(
      await screen.findByText('This artifact is not available for inspection.'),
    ).toBeInTheDocument();
  });

  it('maps an oversized payload (413) to a user-safe message', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockRejectedValue({ status: 413 });

    renderInspector();

    expect(
      await screen.findByText('This artifact is too large to inspect.'),
    ).toBeInTheDocument();
  });

  it('maps a non-text payload (415) to a user-safe message', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockRejectedValue({ status: 415 });

    renderInspector();

    expect(
      await screen.findByText('This artifact is not readable as text.'),
    ).toBeInTheDocument();
  });

  it('falls back to a safe message for unexpected failures', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockRejectedValue(
      new Error('backend internal path leak'),
    );

    renderInspector();

    expect(
      await screen.findByText('This artifact could not be inspected.'),
    ).toBeInTheDocument();
  });

  it('never exposes workspace or physical path strings', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockResolvedValue(ARTIFACT_CONTENT);

    const { container } = renderInspector();
    await screen.findByTestId('artifact-content');

    const body = container.textContent ?? '';
    expect(body).not.toMatch(/workspace_root/i);
    expect(body).not.toMatch(/physical_path/i);
    expect(body).not.toMatch(/View Code/i);
    expect(body).not.toMatch(/Preview/i);
    expect(body).not.toMatch(/Download/i);
  });

  it('closes via the close button', async () => {
    vi.spyOn(apiService, 'getArtifactContent').mockResolvedValue(ARTIFACT_CONTENT);
    const onClose = vi.fn();

    renderInspector(onClose);
    await screen.findByTestId('artifact-content');

    screen.getByLabelText('Close inspection').click();
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});