import { render, screen, cleanup, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiService, ApiError } from '../../services/api';
import type { ArchitectureRefinementResponse } from '../../services/api';
import ArchitectureWorkspace from '../ArchitectureWorkspace';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const PROJECT_ID = 'proj-flood-001';

const COMPONENT = {
  id: 'comp-001',
  architecture_id: 'arch-1',
  component_code: 'CMP-001',
  name: 'Citizen Portal',
  component_type: 'FRONTEND',
  description: 'User portal for SOS alert triggers.',
  responsibilities: ['Citizen auth', 'SOS submission'],
  technology: 'React + TS',
  source: 'AI_GENERATED',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  requirements: [],
};

function makeArch(id: string, version: number, source: string, status: 'DRAFT' | 'APPROVED' | 'REJECTED') {
  return {
    id,
    project_id: PROJECT_ID,
    version,
    title: `Architecture Draft v${version}`,
    description: `Description for version ${version}.`,
    architecture_style: 'MODULAR_MONOLITH',
    status,
    source,
    created_by: null,
    approved_by: null,
    approved_at: null,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    components: [COMPONENT],
    component_relationships: [],
    data_entities: [],
    apis: [],
    decisions: [],
  };
}

const V1 = makeArch('arch-1', 1, 'AI_GENERATED', 'DRAFT');
const V2 = makeArch('arch-2', 2, 'AI_REFINED', 'DRAFT');
const APPROVED = makeArch('arch-3', 3, 'AI_REFINED', 'APPROVED');

const GEN_V2 = {
  id: 'gen-2',
  project_id: PROJECT_ID,
  architecture_id: V2.id,
  agent_type: 'Architecture Analyst Agent',
  agent_version: '1.0',
  prompt_version: '1.0',
  input_payload: {
    operation: 'REFINE',
    base_architecture_id: V1.id,
    refinement_instruction: 'Add a notification service.',
    source_architecture_snapshot: { components: [] },
  },
  approved_requirement_snapshot: [],
  output_payload: null,
  model_provider: 'mock',
  model_name: 'mock-model',
  status: 'GENERATED',
  latency_ms: 100,
  input_tokens: 10,
  output_tokens: 10,
  total_tokens: 20,
  created_by: null,
  created_at: '2026-01-01T00:00:00Z',
  completed_at: '2026-01-01T00:00:05Z',
  error_code: null,
  error_message: null,
};

const REFINE_RESPONSE: ArchitectureRefinementResponse = {
  generation_id: 'gen-2',
  status: 'GENERATED',
  architecture_id: V2.id,
  version: 2,
  architecture_status: 'DRAFT',
  source: 'AI_REFINED',
  coverage_percentage: 100,
  result: {},
};

function mockApiBase() {
  vi.spyOn(apiService, 'listArchitectures').mockResolvedValue([V1, V2] as any);
  vi.spyOn(apiService, 'listRequirements').mockResolvedValue([] as any);
  vi.spyOn(apiService, 'listArchitectureGenerations').mockResolvedValue([GEN_V2] as any);
  vi.spyOn(apiService, 'getArchitecture').mockImplementation(async (_pid: string, id: string) =>
    id === V2.id ? V2 : V1,
  );
  vi.spyOn(apiService, 'getArchitectureCoverage').mockResolvedValue({ coverage_percentage: 100 });
}

describe('ArchitectureWorkspace — Refine Architecture UX', () => {
  it('shows the Refine Architecture action for a DRAFT architecture and keeps per-component Refine', async () => {
    const user = userEvent.setup();
    mockApiBase();

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);

    expect(await screen.findByRole('combobox')).toBeInTheDocument();
    expect(screen.getByText('v1 - Architecture Draft v1 (DRAFT)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Refine Architecture' })).toBeInTheDocument();

    await user.click(screen.getByText('Components'));
    expect(screen.getByText('Citizen Portal')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Refine' })).toBeInTheDocument();
  });

  it('does not show the Refine Architecture action for APPROVED architectures', async () => {
    vi.spyOn(apiService, 'listArchitectures').mockResolvedValue([APPROVED] as any);
    vi.spyOn(apiService, 'listRequirements').mockResolvedValue([] as any);
    vi.spyOn(apiService, 'listArchitectureGenerations').mockResolvedValue([] as any);
    vi.spyOn(apiService, 'getArchitecture').mockResolvedValue(APPROVED as any);
    vi.spyOn(apiService, 'getArchitectureCoverage').mockResolvedValue({ coverage_percentage: 100 });

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);

    await screen.findByRole('combobox');
    expect(screen.getByText('v3 - Architecture Draft v3 (APPROVED)')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Refine Architecture' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve Version' })).not.toBeInTheDocument();
  });

  it('opens the modal with version context and validates that the instruction is not empty', async () => {
    const user = userEvent.setup();
    mockApiBase();
    const refineSpy = vi.spyOn(apiService, 'refineArchitecture').mockResolvedValue(REFINE_RESPONSE);

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Refine Architecture' }));
    expect(screen.getByText('Refinement Instruction')).toBeInTheDocument();
    expect(screen.getByText('Refining from')).toBeInTheDocument();
    expect(screen.getByText('v1 — Architecture Draft v1 (DRAFT)')).toBeInTheDocument();

    await user.click(screen.getAllByRole('button', { name: 'Refine Architecture' })[1]);
    expect(await screen.findByText('Refinement instruction is required.')).toBeInTheDocument();
    expect(refineSpy).not.toHaveBeenCalled();
  });

  it('trims the instruction and submits base_architecture_id + trimmed instruction, then closes and reloads', async () => {
    const user = userEvent.setup();
    mockApiBase();
    const refineSpy = vi.spyOn(apiService, 'refineArchitecture').mockResolvedValue(REFINE_RESPONSE);
    const listSpy = vi.spyOn(apiService, 'listArchitectures');
    const getSpy = vi.spyOn(apiService, 'getArchitecture');

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Refine Architecture' }));
    await user.type(
      screen.getByPlaceholderText(/Describe the changes to apply/),
      '   Add a dedicated notification service.   ',
    );
    await user.click(screen.getAllByRole('button', { name: 'Refine Architecture' })[1]);

    await vi.waitFor(() => expect(getSpy).toHaveBeenCalledWith(PROJECT_ID, V2.id));
    expect(refineSpy).toHaveBeenCalledExactlyOnceWith(PROJECT_ID, V1.id, 'Add a dedicated notification service.');
    expect(screen.queryByText('Refinement Instruction')).not.toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledTimes(2);
    expect(screen.getByText('v2 - Architecture Draft v2 (DRAFT)')).toBeInTheDocument();
  });

  it('disables modal controls and prevents duplicate submissions while refining', async () => {
    const user = userEvent.setup();
    mockApiBase();
    let resolveRefine!: (value: ArchitectureRefinementResponse) => void;
    const refineSpy = vi
      .spyOn(apiService, 'refineArchitecture')
      .mockReturnValue(new Promise<ArchitectureRefinementResponse>((resolve) => { resolveRefine = resolve; }));

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Refine Architecture' }));
    await user.type(screen.getByPlaceholderText(/Describe the changes to apply/), 'Refine the notification layer');
    await user.click(screen.getAllByRole('button', { name: 'Refine Architecture' })[1]);

    expect(await screen.findByText('Refining Architecture...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
    expect(screen.getByPlaceholderText(/Describe the changes to apply/)).toBeDisabled();
    expect(refineSpy).toHaveBeenCalledTimes(1);

    resolveRefine(REFINE_RESPONSE);
    await vi.waitFor(() => expect(screen.queryByText('Refining Architecture...')).not.toBeInTheDocument());
    expect(refineSpy).toHaveBeenCalledTimes(1);
  });

  it('submits an instruction at the 2000-character boundary and maps 409 immutability errors', async () => {
    const user = userEvent.setup();
    mockApiBase();
    const refineSpy = vi
      .spyOn(apiService, 'refineArchitecture')
      .mockRejectedValue(new ApiError(409, 'Approved architectures are immutable and cannot be refined.', 'Only DRAFT architectures can be refined.'));

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Refine Architecture' }));
    const instructionInput = screen.getByPlaceholderText(/Describe the changes to apply/);
    fireEvent.change(instructionInput, { target: { value: 'x'.repeat(2000) } });
    await user.click(screen.getAllByRole('button', { name: 'Refine Architecture' })[1]);

    expect(await screen.findByText('Only DRAFT architectures can be refined. This version is immutable.')).toBeInTheDocument();
    expect(refineSpy).toHaveBeenCalledExactlyOnceWith(PROJECT_ID, V1.id, 'x'.repeat(2000));
  });

  it('maps 403 authorization errors to a user-visible message', async () => {
    const user = userEvent.setup();
    mockApiBase();
    vi.spyOn(apiService, 'refineArchitecture').mockRejectedValue(
      new ApiError(403, 'You are not a member of this project.', 'You do not have permission to refine this architecture.'),
    );

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Refine Architecture' }));
    await user.type(screen.getByPlaceholderText(/Describe the changes to apply/), 'Refine the modules');
    await user.click(screen.getAllByRole('button', { name: 'Refine Architecture' })[1]);

    expect(await screen.findByText('You do not have permission to refine this architecture.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Describe the changes to apply/)).toBeInTheDocument();
  });

  it('shows lightweight lineage based on generation metadata for an AI_REFINED version', async () => {
    const user = userEvent.setup();
    mockApiBase();

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);
    await screen.findByRole('combobox');

    await user.selectOptions(screen.getByRole('combobox'), V2.id);
    expect(await screen.findByText(/AI-refined version based on v1 \(AI_GENERATED, DRAFT\)/)).toBeInTheDocument();
    expect(screen.getByText('Source: AI_REFINED')).toBeInTheDocument();
    expect(document.body.textContent ?? '').not.toContain('source_architecture_snapshot');
  });

  it('keeps all workspace tabs intact alongside the refinement flow', async () => {
    const user = userEvent.setup();
    mockApiBase();

    render(<ArchitectureWorkspace projectId={PROJECT_ID} />);
    await screen.findByRole('combobox');

    for (const tab of ['Overview', 'Components', 'Data Models', 'APIs', 'Decisions (ADRs)', 'Traceability', 'Generation History']) {
      expect(screen.getByText(tab)).toBeInTheDocument();
    }

    await user.click(screen.getByText('Generation History'));
    expect(await screen.findByText('mock / mock-model')).toBeInTheDocument();
  });
});