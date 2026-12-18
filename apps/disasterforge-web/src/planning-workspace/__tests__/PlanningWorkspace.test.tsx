import { render, screen, cleanup, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiService, ApiError } from '../../services/api';
import type {
  PlanStatus,
  PlanStatusTransitionResponse,
  ProjectPlanResponse,
  ProjectPlanSummary,
} from '../../services/api';
import PlanningWorkspace from '../PlanningWorkspace';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const PROJECT_ID = 'proj-flood-001';

function makePlan(version: number, status: PlanStatus): ProjectPlanResponse {
  const planId = `plan-${version}`;
  return {
    id: planId,
    project_id: PROJECT_ID,
    version,
    title: `Flood Management Plan v${version}`,
    description: version === 1 ? 'MVP scope for flood management.' : 'Full disaster management scope.',
    status,
    source: version === 1 ? 'AI_GENERATED' : 'AI_REFINED',
    source_architecture_id: 'arch-1',
    source_architecture_version: 1,
    created_by: null,
    approved_by: status === 'APPROVED' ? 'user-1' : null,
    approved_at: status === 'APPROVED' ? '2026-02-01T00:00:00Z' : null,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: status === 'APPROVED' ? '2026-02-01T00:00:00Z' : '2026-01-01T00:00:00Z',
    milestones: [
      {
        id: `ms-${version}`,
        plan_id: planId,
        milestone_code: `MS-${version}-01`,
        name: `Sprint Phase ${version}`,
        description: `Phase description for v${version}.`,
        order_index: 0,
        target_description: `Target delivery for v${version}.`,
        source: 'AI_GENERATED',
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
        requirements: [{ id: 'req-1', requirement_code: 'REQ-001' }],
        epics: [
          {
            id: `ep-${version}`,
            plan_id: planId,
            milestone_id: `ms-${version}`,
            epic_code: `EP-${version}-01`,
            name: `SOS Alerting Epic v${version}`,
            description: `Epic description for v${version}.`,
            priority: 'HIGH',
            order_index: 0,
            source: 'AI_GENERATED',
            created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
            requirements: [
              { id: 'req-1', requirement_code: 'REQ-001' },
              { id: 'req-2', requirement_code: 'REQ-002' },
            ],
            tasks: [
              {
                id: `t-${version}-1`,
                plan_id: planId,
                epic_id: `ep-${version}`,
                parent_task_id: null,
                task_code: `T-${version}-001`,
                title: `Task A v${version}`,
                description: `Task A description for v${version}.`,
                task_type: 'BACKEND',
                priority: 'HIGH',
                status: 'TODO',
                estimated_effort: 8,
                effort_unit: 'HOURS',
                order_index: 0,
                source: 'AI_GENERATED',
                created_at: '2026-01-01T00:00:00Z',
                updated_at: '2026-01-01T00:00:00Z',
                requirements: [{ id: 'req-1', requirement_code: 'REQ-001' }],
                components: [{ id: 'comp-1', component_code: 'CMP-001', name: 'SOS Portal' }],
                apis: [{ id: 'api-1', api_code: 'API-001', name: 'Alert API' }],
                data_entities: [{ id: 'ent-1', entity_code: 'ENT-001', name: 'Alert' }],
              },
              {
                id: `t-${version}-2`,
                plan_id: planId,
                epic_id: `ep-${version}`,
                parent_task_id: null,
                task_code: `T-${version}-002`,
                title: `Task B v${version}`,
                description: `Task B description for v${version}.`,
                task_type: 'TESTING',
                priority: 'MEDIUM',
                status: 'TODO',
                estimated_effort: 4,
                effort_unit: 'HOURS',
                order_index: 1,
                source: 'AI_GENERATED',
                created_at: '2026-01-01T00:00:00Z',
                updated_at: '2026-01-01T00:00:00Z',
                requirements: [{ id: 'req-2', requirement_code: 'REQ-002' }],
                components: [],
                apis: [],
                data_entities: [],
              },
            ],
          },
        ],
      },
    ],
    dependencies: [
      {
        id: `dep-${version}`,
        plan_id: planId,
        predecessor_task_id: `t-${version}-1`,
        successor_task_id: `t-${version}-2`,
        dependency_type: 'DEPENDS_ON',
        description: `Task A must complete before Task B for v${version}.`,
        created_at: '2026-01-01T00:00:00Z',
      },
    ],
  };
}

function toSummary(p: ProjectPlanResponse): ProjectPlanSummary {
  return {
    id: p.id,
    project_id: p.project_id,
    version: p.version,
    title: p.title,
    status: p.status,
    source: p.source,
    created_at: p.created_at,
    updated_at: p.updated_at,
  };
}

function transition(base: ProjectPlanResponse, to: PlanStatus): PlanStatusTransitionResponse {
  return {
    id: base.id,
    project_id: base.project_id,
    version: base.version,
    title: base.title,
    status: to,
    approved_by: to === 'APPROVED' ? 'user-1' : null,
    approved_at: to === 'APPROVED' ? '2026-02-01T00:00:00Z' : null,
    created_at: base.created_at,
    updated_at: '2026-02-01T00:00:00Z',
  };
}

function mockPlans(plans: ProjectPlanResponse[]) {
  vi.spyOn(apiService, 'listPlans').mockResolvedValue(plans.map(toSummary));
  const getPlan = vi
    .spyOn(apiService, 'getPlan')
    .mockImplementation(async (_pid: string, id: string) => {
      const found = plans.find((p) => p.id === id);
      if (!found) {
        throw new ApiError(404, 'Plan not found.', 'Request failed with status 404');
      }
      return found;
    });
  return { getPlan };
}

describe('PlanningWorkspace', () => {
  it('shows a loading state while the plan list is being fetched', () => {
    vi.spyOn(apiService, 'listPlans').mockReturnValue(new Promise(() => {}));
    render(<PlanningWorkspace projectId={PROJECT_ID} />);
    expect(screen.getByText('Loading planning workspace...')).toBeInTheDocument();
  });

  it('shows an empty state with a Generate Plan action when no plans exist', async () => {
    vi.spyOn(apiService, 'listPlans').mockResolvedValue([]);
    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    expect(await screen.findByText('No sprint plans generated yet')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Generate Plan' }).length).toBeGreaterThan(0);
  });

  it('loads the newest plan version and renders its overview', async () => {
    const V1 = makePlan(1, 'DRAFT');
    const V2 = makePlan(2, 'DRAFT');
    mockPlans([V2, V1]);

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    expect(await screen.findByRole('combobox')).toBeInTheDocument();
    expect(screen.getByText('v2 - Flood Management Plan v2 (DRAFT)')).toBeInTheDocument();
    expect(screen.getByText('Full disaster management scope.')).toBeInTheDocument();
    expect(screen.getByText('Sprints & Phases')).toBeInTheDocument();
    expect(screen.getByText('2')).toBeInTheDocument();
  });

  it('switches plan versions via the selector and loads that version', async () => {
    const user = userEvent.setup();
    const V1 = makePlan(1, 'DRAFT');
    const V2 = makePlan(2, 'DRAFT');
    const { getPlan } = mockPlans([V2, V1]);

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await user.selectOptions(await screen.findByRole('combobox'), V1.id);
    expect(getPlan).toHaveBeenCalledWith(PROJECT_ID, V1.id);
    expect(await screen.findByText('MVP scope for flood management.')).toBeInTheDocument();
  });

  it('shows Submit for Review for a DRAFT plan and hides approve/reject controls', async () => {
    mockPlans([makePlan(1, 'DRAFT')]);

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    expect(await screen.findByRole('button', { name: 'Submit for Review' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve Plan' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reject Plan' })).not.toBeInTheDocument();
  });

  it('moves a DRAFT plan to IN_REVIEW via Submit for Review', async () => {
    const user = userEvent.setup();
    const V1 = makePlan(1, 'DRAFT');
    mockPlans([V1]);
    vi.spyOn(apiService, 'submitPlanForReview').mockResolvedValue(transition(V1, 'IN_REVIEW'));

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Submit for Review' }));
    expect(await screen.findByText('Plan submitted for review.')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Approve Plan' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reject Plan' })).toBeInTheDocument();
  });

  it('approves an IN_REVIEW plan, updates the status, and hides the action controls', async () => {
    const user = userEvent.setup();
    const IR = makePlan(2, 'IN_REVIEW');
    mockPlans([IR]);
    vi.spyOn(apiService, 'approvePlan').mockResolvedValue(transition(IR, 'APPROVED'));
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    expect(await screen.findByRole('button', { name: 'Approve Plan' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reject Plan' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Approve Plan' }));
    expect(confirmSpy).toHaveBeenCalled();
    expect(await screen.findByText('Plan approved.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve Plan' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reject Plan' })).not.toBeInTheDocument();
    expect(screen.getAllByText('APPROVED').length).toBeGreaterThan(0);
  });

  it('rejects an IN_REVIEW plan and reflects the rejected status', async () => {
    const user = userEvent.setup();
    const IR = makePlan(2, 'IN_REVIEW');
    mockPlans([IR]);
    vi.spyOn(apiService, 'rejectPlan').mockResolvedValue(transition(IR, 'REJECTED'));
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Reject Plan' }));
    expect(await screen.findByText('Plan rejected.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve Plan' })).not.toBeInTheDocument();
    expect(screen.getAllByText('REJECTED').length).toBeGreaterThan(0);
  });

  it('generates a new plan version from the trimmed user request and reloads it', async () => {
    const user = userEvent.setup();
    const V1 = makePlan(1, 'DRAFT');
    const V3 = makePlan(3, 'DRAFT');
    let planList: ProjectPlanResponse[] = [V1];

    const listSpy = vi
      .spyOn(apiService, 'listPlans')
      .mockImplementation(async () => planList.map(toSummary));
    const getSpy = vi
      .spyOn(apiService, 'getPlan')
      .mockImplementation(async (_pid: string, id: string) => {
        const found = planList.find((p) => p.id === id);
        if (!found) {
          throw new ApiError(404, 'Plan not found.', 'Request failed with status 404');
        }
        return found;
      });
    const generateSpy = vi
      .spyOn(apiService, 'generatePlan')
      .mockImplementation(async (_pid: string, _request: string) => {
        planList = [V3, ...planList];
        return V3;
      });

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await screen.findByRole('combobox');
    await user.click(screen.getAllByRole('button', { name: 'Generate Plan' })[0]);
    fireEvent.change(screen.getByPlaceholderText(/Describe the scope and focus/), {
      target: { value: '   Focus on MVP flood scope   ' },
    });
    await user.click(screen.getAllByRole('button', { name: 'Generate Plan' })[1]);

    await vi.waitFor(() =>
      expect(generateSpy).toHaveBeenCalledWith(PROJECT_ID, 'Focus on MVP flood scope'),
    );
    expect(
      await screen.findByText('Plan v3 "Flood Management Plan v3" generated successfully.'),
    ).toBeInTheDocument();
    expect(screen.getByText('v3 - Flood Management Plan v3 (DRAFT)')).toBeInTheDocument();
    expect(screen.getByText('Full disaster management scope.')).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledTimes(2);
    expect(getSpy).toHaveBeenLastCalledWith(PROJECT_ID, V3.id);
  });

  it('disables generate controls and prevents duplicate submissions while generating', async () => {
    const user = userEvent.setup();
    mockPlans([makePlan(1, 'DRAFT')]);
    let resolveGen!: (value: ProjectPlanResponse) => void;
    const generateSpy = vi
      .spyOn(apiService, 'generatePlan')
      .mockReturnValue(new Promise<ProjectPlanResponse>((resolve) => {
        resolveGen = resolve;
      }));

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Generate Plan' }));
    fireEvent.change(screen.getByPlaceholderText(/Describe the scope and focus/), {
      target: { value: 'Focus on MVP flood scope' },
    });
    await user.click(screen.getAllByRole('button', { name: 'Generate Plan' })[1]);

    expect(await screen.findByText('Generating Plan...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
    expect(generateSpy).toHaveBeenCalledTimes(1);

    resolveGen(makePlan(1, 'DRAFT'));
    await vi.waitFor(() => expect(screen.queryByText('Generating Plan...')).not.toBeInTheDocument());
    expect(generateSpy).toHaveBeenCalledTimes(1);
  });

  it('maps a 422 plan generation error into a user-visible message inside the modal', async () => {
    const user = userEvent.setup();
    mockPlans([makePlan(1, 'DRAFT')]);
    vi.spyOn(apiService, 'generatePlan').mockRejectedValue(
      new ApiError(422, 'user_request must not be empty', 'Request failed with status 422'),
    );

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Generate Plan' }));
    fireEvent.change(screen.getByPlaceholderText(/Describe the scope and focus/), {
      target: { value: 'Focus on MVP flood scope' },
    });
    await user.click(screen.getAllByRole('button', { name: 'Generate Plan' })[1]);

    expect(
      await screen.findByText('The planning request is invalid. Please review your input and try again.'),
    ).toBeInTheDocument();
  });

  it('maps a 403 approval error into a permission message without changing the status', async () => {
    const user = userEvent.setup();
    const IR = makePlan(2, 'IN_REVIEW');
    mockPlans([IR]);
    vi.spyOn(apiService, 'approvePlan').mockRejectedValue(
      new ApiError(403, 'Insufficient role to approve plans.', 'Request failed with status 403'),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await user.click(await screen.findByRole('button', { name: 'Approve Plan' }));
    expect(await screen.findByText('You do not have permission to perform this action.')).toBeInTheDocument();
    expect(screen.queryByText('Plan approved.')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Approve Plan' })).toBeInTheDocument();
  });

  it('renders an error banner when loading the plan list fails', async () => {
    vi.spyOn(apiService, 'listPlans').mockRejectedValue(
      new ApiError(502, 'Planning generation failed: boom', 'Request failed with status 502'),
    );

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    expect(
      await screen.findByText('The planning service encountered an error. Please try again shortly.'),
    ).toBeInTheDocument();
  });

  it('refreshes the plan list and selected plan from the refresh button', async () => {
    const user = userEvent.setup();
    const V1 = makePlan(1, 'DRAFT');
    const listSpy = vi.spyOn(apiService, 'listPlans').mockResolvedValue([toSummary(V1)]);
    const getSpy = vi.spyOn(apiService, 'getPlan').mockResolvedValue(V1);

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await screen.findByRole('combobox');
    await user.click(screen.getByRole('button', { name: 'Refresh plan list' }));

    expect(listSpy).toHaveBeenCalledTimes(2);
    expect(getSpy).toHaveBeenCalledTimes(2);
  });

  it('keeps all workspace tabs intact', async () => {
    mockPlans([makePlan(2, 'DRAFT')]);

    render(<PlanningWorkspace projectId={PROJECT_ID} />);

    await screen.findByRole('combobox');
    for (const tab of [
      'Overview',
      'Sprints & Phases',
      'Tasks',
      'Dependencies',
      'Requirement Traceability',
      'Architecture Traceability',
      'Plan History',
    ]) {
      expect(screen.getByRole('button', { name: tab })).toBeInTheDocument();
    }

    const user = userEvent.setup();
    await user.click(screen.getByText('Requirement Traceability'));
    expect(await screen.findByText('REQ-002')).toBeInTheDocument();
    await user.click(screen.getByText('Architecture Traceability'));
    expect(await screen.findByText('CMP-001')).toBeInTheDocument();
    await user.click(screen.getByText('Plan History'));
    expect(await screen.findByRole('button', { name: 'View' })).toBeInTheDocument();
    expect(screen.getByText(/Each plan version is created by a plan generation request/)).toBeInTheDocument();
  });
});