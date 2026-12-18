import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  CalendarCheck,
  CheckCircle2,
  Eye,
  Link2,
  ListChecks,
  Network,
  RefreshCw,
  Sparkles,
  ThumbsDown,
  XCircle,
} from 'lucide-react';
import { apiService, ApiError } from '../services/api';
import type {
  PlanStatus,
  PlanStatusTransitionResponse,
  PlanTaskResponse,
  ProjectPlanResponse,
  ProjectPlanSummary,
} from '../services/api';

const MAX_PLAN_REQUEST_LENGTH = 2000;

const TABS = [
  { id: 'overview', name: 'Overview' },
  { id: 'milestones', name: 'Sprints & Phases' },
  { id: 'tasks', name: 'Tasks' },
  { id: 'dependencies', name: 'Dependencies' },
  { id: 'req-traceability', name: 'Requirement Traceability' },
  { id: 'arch-traceability', name: 'Architecture Traceability' },
  { id: 'history', name: 'Plan History' },
] as const;

type PlanTab = (typeof TABS)[number]['id'];

interface TraceItem {
  code: string;
  name: string;
  tasks: string[];
}

function planStatusBadgeClass(status: PlanStatus): string {
  if (status === 'APPROVED') {
    return 'bg-emerald-950/40 border-emerald-900/30 text-emerald-400';
  }
  if (status === 'REJECTED') {
    return 'bg-red-950/40 border-red-900/30 text-red-400';
  }
  if (status === 'IN_REVIEW') {
    return 'bg-amber-950/40 border-amber-900/30 text-amber-400';
  }
  return 'bg-slate-800/60 border-slate-700/60 text-slate-300';
}

function formatDateTime(value: string | null): string {
  if (!value) return 'N/A';
  const d = new Date(value);
  if (isNaN(d.getTime())) return 'N/A';
  return d.toLocaleString();
}

function humanizeSource(source: string): string {
  return source.replace(/_/g, ' ');
}

function planningErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    switch (err.status) {
      case 401:
        return 'Your session has expired. Please sign in again.';
      case 403:
        return 'You do not have permission to perform this action.';
      case 404:
        return 'The requested project plan or version was not found.';
      case 409:
        return 'This plan cannot be changed in its current state.';
      case 422:
        return 'The planning request is invalid. Please review your input and try again.';
      case 502:
        return 'The planning service encountered an error. Please try again shortly.';
      default:
        return err.message || 'Planning request failed. Please try again.';
    }
  }
  return err instanceof Error ? err.message : 'Planning request failed. Please try again.';
}

interface PlanningWorkspaceProps {
  projectId: string;
}

export default function PlanningWorkspace({ projectId }: PlanningWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<PlanTab>('overview');

  // Data States
  const [plans, setPlans] = useState<ProjectPlanSummary[]>([]);
  const [selectedPlanId, setSelectedPlanId] = useState<string>('');
  const [plan, setPlan] = useState<ProjectPlanResponse | null>(null);

  // UI / Feedback States
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [actionPending, setActionPending] = useState(false);

  // Plan Generation States
  const [isGenerateOpen, setIsGenerateOpen] = useState(false);
  const [generatePrompt, setGeneratePrompt] = useState('');
  const [generating, setGenerating] = useState(false);
  const [generateError, setGenerateError] = useState('');

  const loadData = useCallback(
    async (planIdToSelect?: string) => {
      setLoading(true);
      setError('');
      try {
        const planList = await apiService.listPlans(projectId);
        setPlans(planList);

        if (planList.length > 0) {
          const targetId = planIdToSelect || planList[0].id;
          setSelectedPlanId(targetId);

          const detailed = await apiService.getPlan(projectId, targetId);
          setPlan(detailed);
        } else {
          setSelectedPlanId('');
          setPlan(null);
        }
      } catch (err: unknown) {
        setError(planningErrorMessage(err));
      } finally {
        setLoading(false);
      }
    },
    [projectId],
  );

  useEffect(() => {
    loadData();
  }, [loadData]);

  const allTasks = useMemo<PlanTaskResponse[]>(() => {
    const tasks: PlanTaskResponse[] = [];
    for (const milestone of plan?.milestones ?? []) {
      for (const epic of milestone.epics) {
        for (const task of epic.tasks) {
          tasks.push(task);
        }
      }
    }
    return tasks;
  }, [plan]);

  const taskById = useMemo(() => {
    const map = new Map<string, PlanTaskResponse>();
    for (const task of allTasks) {
      map.set(task.id, task);
    }
    return map;
  }, [allTasks]);

  const requirementTraceability = useMemo(() => {
    type Entry = {
      id: string;
      requirement_code: string;
      milestones: string[];
      epics: string[];
      tasks: string[];
    };
    const map = new Map<string, Entry>();
    const ensure = (code: string, id: string): Entry => {
      let entry = map.get(code);
      if (!entry) {
        entry = { id, requirement_code: code, milestones: [], epics: [], tasks: [] };
        map.set(code, entry);
      }
      return entry;
    };
    for (const milestone of plan?.milestones ?? []) {
      for (const req of milestone.requirements) {
        const entry = ensure(req.requirement_code, req.id);
        if (!entry.milestones.includes(milestone.milestone_code)) {
          entry.milestones.push(milestone.milestone_code);
        }
      }
      for (const epic of milestone.epics) {
        for (const req of epic.requirements) {
          const entry = ensure(req.requirement_code, req.id);
          if (!entry.milestones.includes(milestone.milestone_code)) {
            entry.milestones.push(milestone.milestone_code);
          }
          if (!entry.epics.includes(epic.epic_code)) {
            entry.epics.push(epic.epic_code);
          }
        }
        for (const task of epic.tasks) {
          for (const req of task.requirements) {
            const entry = ensure(req.requirement_code, req.id);
            if (!entry.tasks.includes(task.task_code)) {
              entry.tasks.push(task.task_code);
            }
          }
        }
      }
    }
    return Array.from(map.values());
  }, [plan]);

  const architectureTraceability = useMemo(() => {
    const components = new Map<string, TraceItem>();
    const apis = new Map<string, TraceItem>();
    const entities = new Map<string, TraceItem>();

    const collect = (map: Map<string, TraceItem>, code: string, name: string, taskCode: string) => {
      let item = map.get(code);
      if (!item) {
        item = { code, name, tasks: [] };
        map.set(code, item);
      }
      if (!item.tasks.includes(taskCode)) {
        item.tasks.push(taskCode);
      }
    };

    for (const task of allTasks) {
      for (const comp of task.components) {
        collect(components, comp.component_code, comp.name, task.task_code);
      }
      for (const api of task.apis) {
        collect(apis, api.api_code, api.name, task.task_code);
      }
      for (const ent of task.data_entities) {
        collect(entities, ent.entity_code, ent.name, task.task_code);
      }
    }

    return {
      components: Array.from(components.values()),
      apis: Array.from(apis.values()),
      entities: Array.from(entities.values()),
    };
  }, [allTasks]);

  const handleSelectPlan = async (id: string) => {
    setSelectedPlanId(id);
    setLoading(true);
    setError('');
    setSuccess('');
    try {
      const detailed = await apiService.getPlan(projectId, id);
      setPlan(detailed);
    } catch (err: unknown) {
      setError(planningErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const openGenerateDialog = () => {
    setGeneratePrompt('');
    setGenerateError('');
    setIsGenerateOpen(true);
  };

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    const input = generatePrompt.trim();
    if (!input || generating) return;
    if (input.length > MAX_PLAN_REQUEST_LENGTH) {
      setGenerateError(`Plan request cannot exceed ${MAX_PLAN_REQUEST_LENGTH} characters.`);
      return;
    }
    setGenerating(true);
    setGenerateError('');
    try {
      const newPlan = await apiService.generatePlan(projectId, input);
      setIsGenerateOpen(false);
      setGeneratePrompt('');
      await loadData(newPlan.id);
      setSuccess(`Plan v${newPlan.version} "${newPlan.title}" generated successfully.`);
      setActiveTab('overview');
    } catch (err: unknown) {
      setGenerateError(planningErrorMessage(err));
    } finally {
      setGenerating(false);
    }
  };

  const applyTransition = (res: PlanStatusTransitionResponse) => {
    setPlan((prev) =>
      prev
        ? {
            ...prev,
            title: res.title,
            version: res.version,
            status: res.status,
            approved_by: res.approved_by,
            approved_at: res.approved_at,
            updated_at: res.updated_at,
          }
        : prev,
    );
    setPlans((prev) =>
      prev.map((p) =>
        p.id === res.id
          ? { ...p, title: res.title, version: res.version, status: res.status, updated_at: res.updated_at }
          : p,
      ),
    );
  };

  const handleSubmitForReview = async () => {
    if (!plan || actionPending) return;
    setActionPending(true);
    setError('');
    setSuccess('');
    try {
      const res = await apiService.submitPlanForReview(projectId, plan.id);
      applyTransition(res);
      setSuccess('Plan submitted for review.');
    } catch (err: unknown) {
      setError(planningErrorMessage(err));
    } finally {
      setActionPending(false);
    }
  };

  const handleApprove = async () => {
    if (!plan || actionPending) return;
    if (!window.confirm('Approve this plan version? Approval makes it the authoritative development roadmap.')) {
      return;
    }
    setActionPending(true);
    setError('');
    setSuccess('');
    try {
      const res = await apiService.approvePlan(projectId, plan.id);
      applyTransition(res);
      setSuccess('Plan approved.');
    } catch (err: unknown) {
      setError(planningErrorMessage(err));
    } finally {
      setActionPending(false);
    }
  };

  const handleReject = async () => {
    if (!plan || actionPending) return;
    if (!window.confirm('Reject this plan version? You will need to generate a new plan to revise it.')) {
      return;
    }
    setActionPending(true);
    setError('');
    setSuccess('');
    try {
      const res = await apiService.rejectPlan(projectId, plan.id);
      applyTransition(res);
      setSuccess('Plan rejected.');
    } catch (err: unknown) {
      setError(planningErrorMessage(err));
    } finally {
      setActionPending(false);
    }
  };

  if (loading && plans.length === 0) {
    return <div className="py-12 text-center text-slate-500 font-mono text-sm">Loading planning workspace...</div>;
  }

  const status = plan?.status ?? null;

  return (
    <div className="space-y-6">
      {/* Header Panel with version selector, status, and actions */}
      <div className="flex flex-col md:flex-row md:items-center justify-between p-4 bg-[#0f172a] border border-[#1e293b] rounded-xl gap-4">
        <div className="flex items-center space-x-3">
          <CalendarCheck className="h-5 w-5 text-blue-500" />
          <div className="space-y-1">
            <h3 className="text-base font-bold text-white">Project Plan</h3>
            <p className="text-xs text-slate-400">
              Development roadmap and sprint breakdown derived from approved requirements and architecture.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {plans.length > 0 && (
            <div className="flex items-center space-x-3">
              <span className="text-sm font-semibold text-slate-300">Plan Version:</span>
              <select
                value={selectedPlanId}
                onChange={(e) => handleSelectPlan(e.target.value)}
                className="bg-[#1e293b] border border-[#334155] text-white px-3 py-1.5 rounded text-xs font-semibold focus:outline-none"
              >
                {plans.map((p) => (
                  <option key={p.id} value={p.id}>
                    v{p.version} - {p.title} ({p.status})
                  </option>
                ))}
              </select>
            </div>
          )}

          {plan && status && (
            <span
              className={`text-[10px] px-2 py-0.5 rounded font-bold font-mono border ${planStatusBadgeClass(status)}`}
            >
              {status}
            </span>
          )}

          {plan && status && (
            <div className="flex items-center space-x-1.5">
              {status === 'DRAFT' && (
                <button
                  onClick={handleSubmitForReview}
                  disabled={actionPending}
                  className="flex items-center space-x-1 border border-blue-900 bg-blue-950/30 hover:bg-blue-950/60 text-blue-400 px-2.5 py-1 rounded text-xs font-bold transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <Eye className="h-3 w-3" />
                  <span>Submit for Review</span>
                </button>
              )}
              {status === 'IN_REVIEW' && (
                <button
                  onClick={handleApprove}
                  disabled={actionPending}
                  className="flex items-center space-x-1 border border-emerald-900 bg-emerald-950/30 hover:bg-emerald-950/60 text-emerald-400 px-2.5 py-1 rounded text-xs font-bold transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <CheckCircle2 className="h-3 w-3" />
                  <span>Approve Plan</span>
                </button>
              )}
              {status === 'IN_REVIEW' && (
                <button
                  onClick={handleReject}
                  disabled={actionPending}
                  className="flex items-center space-x-1 border border-red-900 bg-red-950/30 hover:bg-red-950/60 text-red-400 px-2.5 py-1 rounded text-xs font-bold transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <ThumbsDown className="h-3 w-3" />
                  <span>Reject Plan</span>
                </button>
              )}
            </div>
          )}

          <button
            onClick={openGenerateDialog}
            disabled={generating}
            className="flex items-center space-x-1 bg-blue-600 hover:bg-blue-700 text-white px-3 py-1.5 rounded text-xs font-bold transition-all disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <Sparkles className="h-3 w-3" />
            <span>Generate Plan</span>
          </button>

          <button
            onClick={() => loadData(selectedPlanId)}
            aria-label="Refresh plan list"
            className="text-slate-400 hover:text-white transition-colors"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>
      </div>

      {error && (
        <div className="p-4 bg-red-950/20 border border-red-900/30 text-red-400 rounded-lg text-xs font-mono">
          {error}
        </div>
      )}

      {success && (
        <div className="p-4 bg-emerald-950/20 border border-emerald-900/30 text-emerald-400 rounded-lg text-xs font-mono">
          {success}
        </div>
      )}

      {plan && (
        <>
          {/* Sub Tabs */}
          <div className="flex flex-wrap border-b border-[#1e293b] gap-1">
            {TABS.map((tab) => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`px-4 py-2 text-xs font-semibold border-b-2 transition-all ${
                  activeTab === tab.id
                    ? 'border-blue-500 text-white bg-blue-500/5'
                    : 'border-transparent text-slate-400 hover:text-slate-200'
                }`}
              >
                {tab.name}
              </button>
            ))}
          </div>

          {/* Tab Panels */}
          <div className="py-2">
            {/* OVERVIEW PANEL */}
            {activeTab === 'overview' && (
              <div className="space-y-6">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                    <span className="text-xs text-slate-400 block font-medium">Milestones</span>
                    <span className="text-base font-bold text-white mt-1 block">{plan.milestones.length}</span>
                  </div>
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                    <span className="text-xs text-slate-400 block font-medium">Epics</span>
                    <span className="text-base font-bold text-white mt-1 block">
                      {plan.milestones.reduce((acc, m) => acc + m.epics.length, 0)}
                    </span>
                  </div>
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                    <span className="text-xs text-slate-400 block font-medium">Tasks</span>
                    <span className="text-base font-bold text-white mt-1 block">{allTasks.length}</span>
                  </div>
                </div>

                <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                  <span className="text-xs text-slate-400 block font-medium">Plan Goal</span>
                  <p className="text-sm text-white mt-1 leading-relaxed">
                    {plan.description || 'No description provided.'}
                  </p>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                    <span className="text-xs text-slate-400 block font-medium">Status</span>
                    <span className="text-sm font-bold text-white mt-1 block">{plan.status}</span>
                  </div>
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                    <span className="text-xs text-slate-400 block font-medium">Source</span>
                    <span className="text-sm font-bold text-white mt-1 block">{humanizeSource(plan.source)}</span>
                  </div>
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                    <span className="text-xs text-slate-400 block font-medium">Created</span>
                    <span className="text-sm font-bold text-white mt-1 block">{formatDateTime(plan.created_at)}</span>
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                    <span className="text-xs text-slate-400 block font-medium">Source Architecture</span>
                    <span className="text-sm font-mono font-bold text-white mt-1 block">
                      v{plan.source_architecture_version} ({plan.source_architecture_id})
                    </span>
                  </div>
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                    <span className="text-xs text-slate-400 block font-medium">Approval</span>
                    {plan.status === 'APPROVED' && plan.approved_at ? (
                      <span className="text-sm font-bold text-emerald-400 mt-1 block">
                        Approved {formatDateTime(plan.approved_at)}
                      </span>
                    ) : (
                      <span className="text-sm text-slate-400 mt-1 block">Not approved</span>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* SPRINTS & PHASES PANEL */}
            {activeTab === 'milestones' && (
              <div className="space-y-6">
                {plan.milestones.length === 0 && (
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl text-sm text-slate-400">
                    No sprints or phases defined in this plan version.
                  </div>
                )}
                {plan.milestones.map((milestone) => (
                  <div
                    key={milestone.id}
                    className="bg-slate-900/30 border border-slate-800 rounded-xl overflow-hidden"
                  >
                    <div className="p-5 border-b border-slate-800">
                      <div className="flex items-start justify-between gap-4">
                        <div className="space-y-1">
                          <span className="text-[10px] text-slate-400 font-mono block">
                            {milestone.milestone_code} · order {milestone.order_index} · {humanizeSource(milestone.source)}
                          </span>
                          <h4 className="text-base font-bold text-white">{milestone.name}</h4>
                          <p className="text-xs text-slate-400 leading-relaxed">{milestone.description}</p>
                        </div>
                      </div>
                      <div className="mt-3 p-3 bg-slate-800/40 border border-slate-700/40 rounded-lg">
                        <span className="text-[10px] text-slate-400 font-semibold block">Target</span>
                        <p className="text-xs text-slate-200 mt-0.5">{milestone.target_description}</p>
                      </div>
                      {milestone.requirements.length > 0 && (
                        <div className="mt-3 flex flex-wrap items-center gap-1.5">
                          <span className="text-[10px] text-slate-400 font-semibold">Requirements:</span>
                          {milestone.requirements.map((req) => (
                            <span
                              key={req.id}
                              className="text-[10px] font-mono px-1.5 py-0.5 bg-blue-950/40 border border-blue-900/40 text-blue-400 rounded"
                            >
                              {req.requirement_code}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="p-5 space-y-4">
                      {milestone.epics.length === 0 && (
                        <p className="text-xs text-slate-500">No epics assigned to this sprint.</p>
                      )}
                      {milestone.epics.map((epic) => (
                        <div key={epic.id} className="border border-slate-800 rounded-lg overflow-hidden">
                          <div className="p-4 border-b border-slate-800">
                            <div className="flex items-center justify-between gap-4">
                              <div className="space-y-1">
                                <span className="text-[10px] text-slate-400 font-mono block">
                                  {epic.epic_code} · {humanizeSource(epic.source)}
                                </span>
                                <h5 className="text-sm font-bold text-white">{epic.name}</h5>
                                <p className="text-xs text-slate-400 leading-relaxed">{epic.description}</p>
                              </div>
                              <span className="text-[10px] font-mono px-2 py-0.5 bg-slate-800 border border-slate-700 text-slate-300 rounded shrink-0">
                                {epic.priority}
                              </span>
                            </div>
                            {epic.requirements.length > 0 && (
                              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                                <span className="text-[10px] text-slate-400 font-semibold">Requirements:</span>
                                {epic.requirements.map((req) => (
                                  <span
                                    key={req.id}
                                    className="text-[10px] font-mono px-1.5 py-0.5 bg-blue-950/40 border border-blue-900/40 text-blue-400 rounded"
                                  >
                                    {req.requirement_code}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                          {epic.tasks.length > 0 && (
                            <div className="overflow-x-auto">
                              <table className="w-full text-left">
                                <thead>
                                  <tr className="text-[10px] uppercase text-slate-500 border-b border-slate-800">
                                    <th className="px-4 py-2 font-semibold">Task</th>
                                    <th className="px-4 py-2 font-semibold">Type</th>
                                    <th className="px-4 py-2 font-semibold">Priority</th>
                                    <th className="px-4 py-2 font-semibold">Status</th>
                                    <th className="px-4 py-2 font-semibold">Effort</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {epic.tasks.map((task) => (
                                    <tr key={task.id} className="border-b border-slate-800/60 last:border-b-0">
                                      <td className="px-4 py-2">
                                        <span className="text-[10px] font-mono text-slate-500 block">
                                          {task.task_code}
                                        </span>
                                        <span className="text-xs text-white">{task.title}</span>
                                      </td>
                                      <td className="px-4 py-2 text-xs text-slate-400">{task.task_type}</td>
                                      <td className="px-4 py-2 text-xs text-slate-400">{task.priority}</td>
                                      <td className="px-4 py-2 text-xs text-slate-400">{task.status}</td>
                                      <td className="px-4 py-2 text-xs text-slate-400">
                                        {task.estimated_effort} {task.effort_unit}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* TASKS PANEL */}
            {activeTab === 'tasks' && (
              <div className="bg-slate-900/30 border border-slate-800 rounded-xl overflow-hidden">
                {allTasks.length === 0 && (
                  <div className="p-5 text-sm text-slate-400">No tasks defined in this plan version.</div>
                )}
                {allTasks.length > 0 && (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left">
                      <thead>
                        <tr className="text-[10px] uppercase text-slate-500 border-b border-slate-800">
                          <th className="px-4 py-2 font-semibold">Task</th>
                          <th className="px-4 py-2 font-semibold">Type</th>
                          <th className="px-4 py-2 font-semibold">Priority</th>
                          <th className="px-4 py-2 font-semibold">Status</th>
                          <th className="px-4 py-2 font-semibold">Effort</th>
                          <th className="px-4 py-2 font-semibold">Source</th>
                        </tr>
                      </thead>
                      <tbody>
                        {allTasks.map((task) => (
                          <tr key={task.id} className="border-b border-slate-800/60 last:border-b-0">
                            <td className="px-4 py-2">
                              <span className="text-[10px] font-mono text-slate-500 block">{task.task_code}</span>
                              <span className="text-xs text-white">{task.title}</span>
                            </td>
                            <td className="px-4 py-2 text-xs text-slate-400">{task.task_type}</td>
                            <td className="px-4 py-2 text-xs text-slate-400">{task.priority}</td>
                            <td className="px-4 py-2 text-xs text-slate-400">{task.status}</td>
                            <td className="px-4 py-2 text-xs text-slate-400">
                              {task.estimated_effort} {task.effort_unit}
                            </td>
                            <td className="px-4 py-2 text-xs text-slate-400">{humanizeSource(task.source)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* DEPENDENCIES PANEL */}
            {activeTab === 'dependencies' && (
              <div className="space-y-3">
                {plan.dependencies.length === 0 && (
                  <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl text-sm text-slate-400">
                    No task dependencies defined in this plan version.
                  </div>
                )}
                {plan.dependencies.map((dep) => {
                  const predecessor = taskById.get(dep.predecessor_task_id);
                  const successor = taskById.get(dep.successor_task_id);
                  return (
                    <div key={dep.id} className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                      <div className="flex flex-wrap items-center gap-3">
                        <div className="min-w-0 flex-1">
                          <span className="text-[10px] font-mono text-slate-500 block">
                            {predecessor?.task_code ?? dep.predecessor_task_id}
                          </span>
                          <span className="text-sm font-semibold text-white">
                            {predecessor?.title ?? 'Unknown task'}
                          </span>
                        </div>
                        <div className="flex items-center space-x-1.5 shrink-0">
                          <span
                            className={`text-[10px] px-2 py-0.5 rounded font-bold font-mono border ${
                              dep.dependency_type === 'BLOCKS'
                                ? 'bg-red-950/40 border-red-900/30 text-red-400'
                                : dep.dependency_type === 'RELATED_TO'
                                ? 'bg-amber-950/40 border-amber-900/30 text-amber-400'
                                : 'bg-blue-950/40 border-blue-900/30 text-blue-400'
                            }`}
                          >
                            {dep.dependency_type}
                          </span>
                          <Link2 className="h-3 w-3 text-slate-500" />
                        </div>
                        <div className="min-w-0 flex-1 text-right">
                          <span className="text-[10px] font-mono text-slate-500 block">
                            {successor?.task_code ?? dep.successor_task_id}
                          </span>
                          <span className="text-sm font-semibold text-white">
                            {successor?.title ?? 'Unknown task'}
                          </span>
                        </div>
                      </div>
                      <p className="text-xs text-slate-400 mt-2">{dep.description}</p>
                    </div>
                  );
                })}
              </div>
            )}

            {/* REQUIREMENT TRACEABILITY PANEL */}
            {activeTab === 'req-traceability' && (
              <div className="bg-slate-900/30 border border-slate-800 rounded-xl overflow-hidden">
                {requirementTraceability.length === 0 && (
                  <div className="p-5 text-sm text-slate-400">
                    No requirement traceability mappings exist in this plan version.
                  </div>
                )}
                {requirementTraceability.length > 0 && (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left">
                      <thead>
                        <tr className="text-[10px] uppercase text-slate-500 border-b border-slate-800">
                          <th className="px-4 py-2 font-semibold">Requirement</th>
                          <th className="px-4 py-2 font-semibold">Milestones</th>
                          <th className="px-4 py-2 font-semibold">Epics</th>
                          <th className="px-4 py-2 font-semibold">Tasks</th>
                        </tr>
                      </thead>
                      <tbody>
                        {requirementTraceability.map((entry) => (
                          <tr key={entry.id} className="border-b border-slate-800/60 last:border-b-0">
                            <td className="px-4 py-2 font-mono text-xs text-blue-400">{entry.requirement_code}</td>
                            <td className="px-4 py-2 text-xs text-slate-300">
                              {entry.milestones.length > 0 ? entry.milestones.join(', ') : '—'}
                            </td>
                            <td className="px-4 py-2 text-xs text-slate-300">
                              {entry.epics.length > 0 ? entry.epics.join(', ') : '—'}
                            </td>
                            <td className="px-4 py-2 text-xs text-slate-300">
                              {entry.tasks.length > 0 ? entry.tasks.join(', ') : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* ARCHITECTURE TRACEABILITY PANEL */}
            {activeTab === 'arch-traceability' && (
              <div className="space-y-6">
                <div className="bg-slate-900/30 border border-slate-800 rounded-xl overflow-hidden">
                  <div className="px-5 py-3 border-b border-slate-800">
                    <span className="text-xs font-bold text-white">Components</span>
                  </div>
                  {architectureTraceability.components.length === 0 ? (
                    <div className="p-5 text-sm text-slate-400">No component traceability mapped.</div>
                  ) : (
                    <div className="divide-y divide-slate-800">
                      {architectureTraceability.components.map((item) => (
                        <div key={item.code} className="px-5 py-3 flex items-start justify-between gap-4">
                          <div>
                            <span className="text-xs font-mono font-bold text-blue-400">{item.code}</span>
                            <span className="text-xs text-slate-400 ml-2">{item.name}</span>
                          </div>
                          <span className="text-[10px] font-mono text-slate-500 text-right">
                            Tasks: {item.tasks.join(', ')}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="bg-slate-900/30 border border-slate-800 rounded-xl overflow-hidden">
                  <div className="px-5 py-3 border-b border-slate-800">
                    <span className="text-xs font-bold text-white">APIs</span>
                  </div>
                  {architectureTraceability.apis.length === 0 ? (
                    <div className="p-5 text-sm text-slate-400">No API traceability mapped.</div>
                  ) : (
                    <div className="divide-y divide-slate-800">
                      {architectureTraceability.apis.map((item) => (
                        <div key={item.code} className="px-5 py-3 flex items-start justify-between gap-4">
                          <div>
                            <span className="text-xs font-mono font-bold text-blue-400">{item.code}</span>
                            <span className="text-xs text-slate-400 ml-2">{item.name}</span>
                          </div>
                          <span className="text-[10px] font-mono text-slate-500 text-right">
                            Tasks: {item.tasks.join(', ')}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="bg-slate-900/30 border border-slate-800 rounded-xl overflow-hidden">
                  <div className="px-5 py-3 border-b border-slate-800">
                    <span className="text-xs font-bold text-white">Data Entities</span>
                  </div>
                  {architectureTraceability.entities.length === 0 ? (
                    <div className="p-5 text-sm text-slate-400">No data entity traceability mapped.</div>
                  ) : (
                    <div className="divide-y divide-slate-800">
                      {architectureTraceability.entities.map((item) => (
                        <div key={item.code} className="px-5 py-3 flex items-start justify-between gap-4">
                          <div>
                            <span className="text-xs font-mono font-bold text-blue-400">{item.code}</span>
                            <span className="text-xs text-slate-400 ml-2">{item.name}</span>
                          </div>
                          <span className="text-[10px] font-mono text-slate-500 text-right">
                            Tasks: {item.tasks.join(', ')}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* PLAN HISTORY PANEL */}
            {activeTab === 'history' && (
              <div className="space-y-4">
                <div className="bg-slate-900/30 border border-slate-800 rounded-xl overflow-hidden">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left">
                      <thead>
                        <tr className="text-[10px] uppercase text-slate-500 border-b border-slate-800">
                          <th className="px-4 py-2 font-semibold">Version</th>
                          <th className="px-4 py-2 font-semibold">Title</th>
                          <th className="px-4 py-2 font-semibold">Status</th>
                          <th className="px-4 py-2 font-semibold">Source</th>
                          <th className="px-4 py-2 font-semibold">Created</th>
                          <th className="px-4 py-2 font-semibold">Updated</th>
                          <th className="px-4 py-2 font-semibold"></th>
                        </tr>
                      </thead>
                      <tbody>
                        {plans.map((p) => (
                          <tr
                            key={p.id}
                            className={`border-b border-slate-800/60 last:border-b-0 ${
                              p.id === selectedPlanId ? 'bg-blue-500/5' : ''
                            }`}
                          >
                            <td className="px-4 py-2 text-xs font-mono text-slate-300">v{p.version}</td>
                            <td className="px-4 py-2 text-xs text-white">{p.title}</td>
                            <td className="px-4 py-2">
                              <span
                                className={`text-[10px] px-2 py-0.5 rounded font-bold font-mono border ${planStatusBadgeClass(
                                  p.status,
                                )}`}
                              >
                                {p.status}
                              </span>
                            </td>
                            <td className="px-4 py-2 text-xs text-slate-400">{humanizeSource(p.source)}</td>
                            <td className="px-4 py-2 text-xs text-slate-400">{formatDateTime(p.created_at)}</td>
                            <td className="px-4 py-2 text-xs text-slate-400">{formatDateTime(p.updated_at)}</td>
                            <td className="px-4 py-2 text-right">
                              <button
                                onClick={() => handleSelectPlan(p.id)}
                                className="text-[10px] font-semibold text-blue-400 hover:text-blue-300"
                              >
                                View
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
                <p className="text-xs text-slate-500">
                  Each plan version is created by a plan generation request against the approved requirements and
                  architecture.
                </p>
              </div>
            )}
          </div>
        </>
      )}

      {!plan && plans.length === 0 && (
        <div className="max-w-2xl text-center py-16 bg-[#0c101f] border border-[#1e293b] rounded-xl">
          <CalendarCheck className="h-12 w-12 text-slate-500 mx-auto mb-4" />
          <h3 className="text-lg font-semibold text-white">No sprint plans generated yet</h3>
          <p className="text-sm text-slate-400 mt-2 max-w-sm mx-auto">
            Generate a project plan from your approved requirements and system architecture to get a development
            roadmap, sprints, and task breakdown.
          </p>
          <button
            onClick={openGenerateDialog}
            className="mt-6 inline-flex items-center space-x-2 bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-xs font-bold transition-colors"
          >
            <Sparkles className="h-3.5 w-3.5" />
            <span>Generate Plan</span>
          </button>
        </div>
      )}

      {!plan && plans.length > 0 && (
        <div className="max-w-2xl text-center py-16 bg-[#0c101f] border border-[#1e293b] rounded-xl">
          <ListChecks className="h-12 w-12 text-slate-500 mx-auto mb-4" />
          <h3 className="text-lg font-semibold text-white">Select a plan version</h3>
          <p className="text-sm text-slate-400 mt-2 max-w-sm mx-auto">
            Choose a version from the dropdown above to inspect its sprint breakdown, tasks, and traceability.
          </p>
        </div>
      )}

      {/* GENERATE PLAN MODAL */}
      {isGenerateOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-[#0f172a] border border-[#1e293b] w-full max-w-lg rounded-2xl overflow-hidden shadow-2xl">
            <div className="p-6 border-b border-[#1e293b] flex justify-between items-center">
              <div className="space-y-1">
                <span className="text-[10px] text-slate-400 font-mono block">New development roadmap</span>
                <h4 className="text-base font-bold text-white">Generate Plan</h4>
              </div>
              <button
                onClick={() => setIsGenerateOpen(false)}
                disabled={generating}
                className="text-slate-400 hover:text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <XCircle className="h-5 w-5" />
              </button>
            </div>

            <form onSubmit={handleGenerate} className="p-6 space-y-4">
              {generateError && (
                <div className="p-3 bg-red-950/20 border border-red-900/30 text-red-400 rounded-lg text-xs font-mono">
                  {generateError}
                </div>
              )}

              <div className="space-y-1">
                <label className="text-[10px] font-semibold text-slate-300 block">
                  Plan Request
                </label>
                <textarea
                  value={generatePrompt}
                  onChange={(e) => setGeneratePrompt(e.target.value)}
                  placeholder="Describe the scope and focus of this plan, e.g. Focus on MVP scope for the flood management system with clear sprint phases."
                  rows={5}
                  maxLength={MAX_PLAN_REQUEST_LENGTH}
                  disabled={generating}
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-3 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 resize-none"
                />
                <div
                  className={`flex justify-between items-center text-[10px] font-mono ${
                    generatePrompt.trim().length === 0
                      ? 'text-red-400'
                      : generatePrompt.trim().length > MAX_PLAN_REQUEST_LENGTH
                      ? 'text-red-400'
                      : 'text-slate-500'
                  }`}
                >
                  <span>{generatePrompt.trim().length}/{MAX_PLAN_REQUEST_LENGTH} characters</span>
                  <span>
                    {generatePrompt.trim().length === 0
                      ? 'Required'
                      : generatePrompt.trim().length > MAX_PLAN_REQUEST_LENGTH
                      ? `Exceeds ${MAX_PLAN_REQUEST_LENGTH} characters`
                      : 'Will generate a new DRAFT plan version'}
                  </span>
                </div>
              </div>

              <div className="flex space-x-2 pt-2">
                <button
                  type="button"
                  onClick={() => setIsGenerateOpen(false)}
                  disabled={generating}
                  className="flex-1 border border-slate-700 bg-slate-800 text-slate-300 py-2 rounded-lg text-xs font-semibold hover:bg-slate-700 hover:text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={generating || generatePrompt.trim().length === 0}
                  className="flex items-center justify-center space-x-2 flex-1 bg-blue-600 text-white py-2 rounded-lg text-xs font-bold hover:bg-blue-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {generating ? (
                    <>
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      <span>Generating Plan...</span>
                    </>
                  ) : (
                    <>
                      <Network className="h-3.5 w-3.5" />
                      <span>Generate Plan</span>
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}