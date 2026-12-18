import React, { useState, useEffect } from 'react';
import {
  Brain,
  CheckCircle,
  Cpu,
  Edit,
  GitBranch,
  Layers,
  RefreshCw,
  Wrench,
  XCircle
} from 'lucide-react';
import { apiService } from '../services/api';
import type { RequirementResponse } from '../services/api';

// =====================================================================
// VIEW: SYSTEM ARCHITECTURE WORKSPACE (SPRINT 3)
// =====================================================================

const MAX_REFINEMENT_LENGTH = 2000;

function refinementErrorMessage(err: any): string {
  if (err && typeof err.status === 'number') {
    switch (err.status) {
      case 401:
        return 'Your session has expired. Please sign in again and retry.';
      case 403:
        return 'You do not have permission to refine this architecture.';
      case 404:
        return 'The base architecture for refinement was not found. It may have been removed.';
      case 409:
        return 'Only DRAFT architectures can be refined. This version is immutable.';
      case 422:
        return 'The refinement instruction is invalid (max 2000 characters).';
      case 502:
        return 'Architecture refinement failed. The generation service is temporarily unavailable. Please retry later.';
      default:
        break;
    }
  }
  return (err && err.message) || 'Architecture refinement request failed.';
}

interface ArchitectureWorkspaceProps {
  projectId: string;
}

export default function ArchitectureWorkspace({ projectId }: ArchitectureWorkspaceProps) {
  const [activeSubTab, setActiveSubTab] = useState<'overview' | 'components' | 'entities' | 'apis' | 'decisions' | 'traceability' | 'history'>('overview');

  // Data States
  const [architectures, setArchitectures] = useState<any[]>([]);
  const [selectedArchId, setSelectedArchId] = useState<string>('');
  const [selectedArch, setSelectedArch] = useState<any | null>(null);
  const [generations, setGenerations] = useState<any[]>([]);
  const [coveragePercent, setCoveragePercent] = useState<number | null>(null);
  const [requirements, setRequirements] = useState<RequirementResponse[]>([]);

  // UI/Feedback States
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [error, setError] = useState('');

  // Human Refinement States
  const [editingComp, setEditingComp] = useState<any | null>(null);
  const [editCompName, setEditCompName] = useState('');
  const [editCompType, setEditCompType] = useState('');
  const [editCompDesc, setEditCompDesc] = useState('');
  const [editCompTech, setEditCompTech] = useState('');
  const [editCompResp, setEditCompResp] = useState('');
  const [saveError, setSaveError] = useState('');

  // Rejection Dialog State
  const [isRejectOpen, setIsRejectOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState('');

  // Architecture Refinement States
  const [isRefineOpen, setIsRefineOpen] = useState(false);
  const [refineInstruction, setRefineInstruction] = useState('');
  const [refining, setRefining] = useState(false);
  const [refineError, setRefineError] = useState('');

  const loadData = async (archIdToSelect?: string) => {
    setLoading(true);
    setError('');
    try {
      // Load architectures list
      const archs = await apiService.listArchitectures(projectId);
      setArchitectures(archs);

      // Load all project requirements for mapping & metrics
      const reqs = await apiService.listRequirements(projectId);
      setRequirements(reqs.filter(r => r.status === 'APPROVED'));

      // Load generations log
      const gens = await apiService.listArchitectureGenerations(projectId);
      setGenerations(gens);

      if (archs.length > 0) {
        const selectedId = archIdToSelect || selectedArchId || archs[0].id;
        setSelectedArchId(selectedId);

        const detailedArch = await apiService.getArchitecture(projectId, selectedId);
        setSelectedArch(detailedArch);

        const cov = await apiService.getArchitectureCoverage(projectId, selectedId);
        setCoveragePercent(cov.coverage_percentage);
      } else {
        setSelectedArchId('');
        setSelectedArch(null);
        setCoveragePercent(null);
      }
    } catch (err: any) {
      setError(err.message || 'Failed to load system architecture workspace data.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [projectId]);

  const handleSelectArch = async (id: string) => {
    setSelectedArchId(id);
    setLoading(true);
    setError('');
    try {
      const detailed = await apiService.getArchitecture(projectId, id);
      setSelectedArch(detailed);
      const cov = await apiService.getArchitectureCoverage(projectId, id);
      setCoveragePercent(cov.coverage_percentage);
    } catch (err: any) {
      setError(err.message || 'Failed to view this architecture revision.');
    } finally {
      setLoading(false);
    }
  };

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim()) return;
    setGenerating(true);
    setError('');
    try {
      const res = await apiService.analyzeArchitecture(projectId, prompt.trim());
      if (res.status === 'GENERATED' && res.architecture_id) {
        setPrompt('');
        await loadData(res.architecture_id);
        setActiveSubTab('overview');
      } else {
        throw new Error('LLM did not propose a valid architecture.');
      }
    } catch (err: any) {
      setError(err.message || 'Architecture generation request failed. Check log history.');
      const gens = await apiService.listArchitectureGenerations(projectId);
      setGenerations(gens);
    } finally {
      setGenerating(false);
    }
  };

  const handleApprove = async () => {
    if (!selectedArch) return;
    if (!confirm('Approve this system architecture design? This makes the version immutable.')) return;
    try {
      const approved = await apiService.approveArchitecture(projectId, selectedArch.id);
      setSelectedArch(approved);
      const archs = await apiService.listArchitectures(projectId);
      setArchitectures(archs);
    } catch (err: any) {
      alert(err.message || 'Failed to approve architecture.');
    }
  };

  const handleReject = async () => {
    if (!selectedArch) return;
    try {
      const rejected = await apiService.rejectArchitecture(projectId, selectedArch.id, rejectReason.trim() || undefined);
      setSelectedArch(rejected);
      setIsRejectOpen(false);
      setRejectReason('');
      const archs = await apiService.listArchitectures(projectId);
      setArchitectures(archs);
    } catch (err: any) {
      alert(err.message || 'Failed to reject architecture proposal.');
    }
  };

  const openRefineDialog = () => {
    setRefineInstruction('');
    setRefineError('');
    setIsRefineOpen(true);
  };

  const handleRefine = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedArch || refining) return;
    const input = refineInstruction.trim();
    if (!input) {
      setRefineError('Refinement instruction is required.');
      return;
    }
    if (input.length > MAX_REFINEMENT_LENGTH) {
      setRefineError(`Refinement instruction cannot exceed ${MAX_REFINEMENT_LENGTH} characters.`);
      return;
    }
    setRefining(true);
    setRefineError('');
    try {
      const res = await apiService.refineArchitecture(projectId, selectedArch.id, input);
      setIsRefineOpen(false);
      setRefineInstruction('');
      await loadData(res.architecture_id);
      setActiveSubTab('overview');
    } catch (err: any) {
      setRefineError(refinementErrorMessage(err));
    } finally {
      setRefining(false);
    }
  };

  const handleStartEditComponent = (comp: any) => {
    setEditingComp(comp);
    setEditCompName(comp.name);
    setEditCompType(comp.component_type);
    setEditCompDesc(comp.description);
    setEditCompTech(comp.technology);
    setEditCompResp(comp.responsibilities.join('\n'));
    setSaveError('');
  };

  const handleSaveComponent = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedArch || !editingComp) return;
    setSaveError('');
    try {
      const updated = await apiService.updateArchitectureComponent(
        projectId,
        selectedArch.id,
        editingComp.id,
        {
          name: editCompName.trim(),
          component_type: editCompType.trim(),
          description: editCompDesc.trim(),
          technology: editCompTech.trim(),
          responsibilities: editCompResp.split('\n').map(r => r.trim()).filter(Boolean)
        }
      );

      const updatedComponents = selectedArch.components.map((c: any) => c.id === updated.id ? { ...c, ...updated } : c);
      setSelectedArch({
        ...selectedArch,
        components: updatedComponents
      });
      setEditingComp(null);
    } catch (err: any) {
      setSaveError(err.message || 'Failed to save component changes.');
    }
  };

  const refinedFromLineage = React.useMemo<string | null>(() => {
    if (!selectedArch || selectedArch.source !== 'AI_REFINED') return null;
    const gen = generations.find((g: any) => g.architecture_id === selectedArch.id);
    const baseId = gen?.input_payload?.base_architecture_id;
    if (!baseId) return 'based on a prior architecture version';
    const base = architectures.find((a: any) => a.id === baseId);
    return base ? `based on v${base.version} (${base.source}, ${base.status})` : 'based on a prior architecture version';
  }, [selectedArch, generations, architectures]);

  if (loading && architectures.length === 0) {
    return <div className="py-12 text-center text-slate-500 font-mono text-sm">Loading system architecture workspace...</div>;
  }

  const isApproved = selectedArch?.status === 'APPROVED';

  return (
    <div className="space-y-6">
      {/* Header Panel with selector and status */}
      <div className="flex flex-col md:flex-row md:items-center justify-between p-4 bg-[#0f172a] border border-[#1e293b] rounded-xl gap-4">
        <div className="flex items-center space-x-3">
          <Layers className="h-5 w-5 text-blue-500" />
          <span className="text-sm font-semibold text-slate-300">Architecture Version:</span>
          {architectures.length > 0 ? (
            <select
              value={selectedArchId}
              onChange={(e) => handleSelectArch(e.target.value)}
              className="bg-[#1e293b] border border-[#334155] text-white px-3 py-1.5 rounded text-xs font-semibold focus:outline-none"
            >
              {architectures.map((a) => (
                <option key={a.id} value={a.id}>
                  v{a.version} - {a.title} ({a.status})
                </option>
              ))}
            </select>
          ) : (
            <span className="text-xs text-slate-500 font-mono">None generated</span>
          )}
        </div>

        {selectedArch && (
          <div className="flex items-center space-x-2">
            <span className={`text-[10px] px-2 py-0.5 rounded font-bold font-mono border ${
              selectedArch.status === 'APPROVED'
                ? 'bg-emerald-950/40 border-emerald-900/30 text-emerald-400'
                : selectedArch.status === 'REJECTED'
                ? 'bg-red-950/40 border-red-900/30 text-red-400'
                : 'bg-amber-950/40 border-amber-900/30 text-amber-400'
            }`}>
              {selectedArch.status}
            </span>

            {selectedArch.status === 'DRAFT' && (
              <div className="flex space-x-1.5">
                <button
                  onClick={openRefineDialog}
                  className="flex items-center space-x-1 border border-blue-900 bg-blue-950/30 hover:bg-blue-950/60 text-blue-400 px-2.5 py-1 rounded text-xs font-bold transition-all"
                >
                  <Wrench className="h-3 w-3" />
                  <span>Refine Architecture</span>
                </button>
                <button
                  onClick={handleApprove}
                  className="flex items-center space-x-1 border border-emerald-900 bg-emerald-950/30 hover:bg-emerald-950/60 text-emerald-400 px-2.5 py-1 rounded text-xs font-bold transition-all"
                >
                  <CheckCircle className="h-3 w-3" />
                  <span>Approve Version</span>
                </button>
                <button
                  onClick={() => setIsRejectOpen(true)}
                  className="flex items-center space-x-1 border border-red-905 bg-red-955/30 hover:bg-red-955/60 text-red-400 px-2.5 py-1 rounded text-xs font-bold transition-all"
                >
                  <XCircle className="h-3 w-3" />
                  <span>Reject</span>
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {error && (
        <div className="p-4 bg-red-950/20 border border-red-900/30 text-red-400 rounded-lg text-xs font-mono">
          {error}
        </div>
      )}

      {/* Sub Tabs */}
      <div className="flex flex-wrap border-b border-[#1e293b] gap-1">
        {[
          { id: 'overview', name: 'Overview' },
          { id: 'components', name: 'Components' },
          { id: 'entities', name: 'Data Models' },
          { id: 'apis', name: 'APIs' },
          { id: 'decisions', name: 'Decisions (ADRs)' },
          { id: 'traceability', name: 'Traceability' },
          { id: 'history', name: 'Generation History' }
        ].map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveSubTab(tab.id as any)}
            className={`px-4 py-2 text-xs font-semibold border-b-2 transition-all ${
              activeSubTab === tab.id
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
        {activeSubTab === 'overview' && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                <span className="text-xs text-slate-400 block font-medium">Architecture Style</span>
                <span className="text-base font-bold text-white mt-1 block">
                  {selectedArch ? selectedArch.architecture_style.replace('_', ' ') : 'N/A'}
                </span>
              </div>
              <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                <span className="text-xs text-slate-400 block font-medium">Requirement Mapping Coverage</span>
                <div className="flex items-center space-x-2 mt-1">
                  <span className="text-lg font-bold text-white">
                    {coveragePercent !== null ? `${coveragePercent.toFixed(1)}%` : 'N/A'}
                  </span>
                  {coveragePercent !== null && (
                    <div className="flex-1 h-2 bg-slate-800 rounded overflow-hidden">
                      <div
                        className="h-full bg-blue-500"
                        style={{ width: `${coveragePercent}%` }}
                      />
                    </div>
                  )}
                </div>
              </div>
              <div className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl">
                <span className="text-xs text-slate-400 block font-medium">Total Artifacts Count</span>
                <span className="text-base font-bold text-white mt-1 block">
                  {selectedArch
                    ? `${selectedArch.components.length} Components / ${selectedArch.apis.length} APIs / ${selectedArch.data_entities.length} Models`
                    : 'N/A'}
                </span>
              </div>
            </div>

            {selectedArch && (
              <div className="bg-slate-900/30 border border-slate-800 p-6 rounded-xl space-y-4">
                <div className="flex items-center justify-between gap-3">
                  <h4 className="text-sm font-bold text-white">Proposed Architecture Summary</h4>
                  {selectedArch.source && (
                    <span className={`text-[10px] px-2 py-0.5 rounded font-mono font-bold border ${
                      selectedArch.source.includes('REFINED')
                        ? 'bg-amber-950/20 border-amber-900/30 text-amber-400'
                        : 'bg-blue-950/20 border-blue-900/30 text-blue-400'
                    }`}>
                      Source: {selectedArch.source}
                    </span>
                  )}
                </div>
                {refinedFromLineage && (
                  <div className="flex items-center space-x-1.5 text-[10px] text-slate-400">
                    <GitBranch className="h-3 w-3 text-amber-400" />
                    <span className="font-mono">AI-refined version {refinedFromLineage}</span>
                  </div>
                )}
                <p className="text-slate-300 text-xs leading-relaxed whitespace-pre-wrap">
                  {selectedArch.description}
                </p>
                {selectedArch.approved_at && (
                  <div className="pt-4 border-t border-slate-800 text-[10px] text-slate-400 flex items-center space-x-2">
                    <CheckCircle className="h-3.5 w-3.5 text-emerald-400" />
                    <span>Approved by {selectedArch.approved_by || 'system reviewer'} at {new Date(selectedArch.approved_at).toLocaleString()}</span>
                  </div>
                )}
              </div>
            )}

            {/* GENERATOR PROMPT FORM */}
            <div className="bg-[#0b0f19] border border-[#1e293b] rounded-xl p-6 space-y-4">
              <div className="flex items-center space-x-2">
                <Brain className="h-5 w-5 text-blue-500" />
                <h4 className="text-sm font-bold text-white">AI-Assisted Architecture Generator</h4>
              </div>
              <p className="text-xs text-slate-400 leading-relaxed">
                Provide custom guidelines, design patterns, or constraints (e.g. "Use layered architecture with Redis caching for dispatches").
                The platform will automatically ingest the approved project requirements to scaffold data structures and routes.
              </p>

              <form onSubmit={handleGenerate} className="space-y-3">
                <textarea
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  placeholder="E.g. Propose a standard Modular Monolith with FastAPI and PostgreSQL database structures. Prioritize emergency location dispatches and coordinate maps."
                  disabled={generating}
                  rows={3}
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-3 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 resize-none"
                />
                <button
                  type="submit"
                  disabled={generating || !prompt.trim()}
                  className="flex items-center justify-center space-x-2 bg-blue-600 hover:bg-blue-700 disabled:bg-slate-800 disabled:text-slate-500 text-white px-4 py-2 rounded-lg text-xs font-bold transition-all"
                >
                  {generating ? (
                    <>
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      <span>Analyzing & Structuring Architecture Proposal...</span>
                    </>
                  ) : (
                    <>
                      <Cpu className="h-3.5 w-3.5" />
                      <span>Analyze & Generate System Architecture</span>
                    </>
                  )}
                </button>
              </form>
            </div>
          </div>
        )}

        {/* COMPONENTS PANEL */}
        {activeSubTab === 'components' && (
          <div className="space-y-4">
            {selectedArch?.components.length > 0 ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {selectedArch.components.map((comp: any) => (
                  <div key={comp.id} className="bg-slate-900/30 border border-slate-800 p-5 rounded-xl flex flex-col justify-between space-y-4">
                    <div>
                      <div className="flex justify-between items-start">
                        <div className="space-y-1">
                          <span className="text-[10px] text-slate-400 font-mono block">{comp.component_code}</span>
                          <h4 className="text-sm font-bold text-white">{comp.name}</h4>
                        </div>
                        <span className="text-[10px] px-2 py-0.5 bg-[#1e293b] border border-[#334155] text-slate-300 rounded font-mono font-bold">
                          {comp.component_type}
                        </span>
                      </div>
                      <p className="text-xs text-slate-400 mt-2 line-clamp-2">{comp.description}</p>

                      <div className="mt-3 space-y-2">
                        <div>
                          <span className="text-[10px] text-slate-400 block font-medium">Technology</span>
                          <span className="text-xs text-slate-200 font-mono mt-0.5 block">{comp.technology}</span>
                        </div>
                        <div>
                          <span className="text-[10px] text-slate-400 block font-medium">Responsibilities</span>
                          <ul className="list-disc list-inside text-xs text-slate-300 mt-1 space-y-0.5">
                            {comp.responsibilities.map((r: string, idx: number) => (
                              <li key={idx} className="line-clamp-1">{r}</li>
                            ))}
                          </ul>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center justify-between pt-3 border-t border-slate-800/40">
                      <span className={`text-[9px] px-1.5 py-0.5 rounded font-mono font-bold border ${
                        comp.source.includes('REFINED')
                          ? 'bg-amber-950/20 border-amber-900/30 text-amber-400'
                          : 'bg-blue-950/20 border-blue-900/30 text-blue-400'
                      }`}>
                        {comp.source}
                      </span>
                      {!isApproved && (
                        <button
                          onClick={() => handleStartEditComponent(comp)}
                          className="flex items-center space-x-1 hover:text-white text-slate-400 text-xs font-semibold transition-colors"
                        >
                          <Edit className="h-3 w-3" />
                          <span>Refine</span>
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-center py-12 text-slate-500 text-xs font-mono border border-slate-800 rounded-xl bg-slate-900/10">
                No components proposed yet. Go to Overview to generate.
              </div>
            )}
          </div>
        )}

        {/* DATA ENTITIES PANEL */}
        {activeSubTab === 'entities' && (
          <div className="space-y-6">
            {selectedArch?.data_entities.length > 0 ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {selectedArch.data_entities.map((entity: any) => (
                  <div key={entity.id} className="bg-slate-900/30 border border-slate-800 rounded-xl p-5 space-y-4">
                    <div>
                      <span className="text-[10px] text-slate-400 font-mono block">{entity.entity_code}</span>
                      <h4 className="text-sm font-bold text-white mt-0.5">{entity.name}</h4>
                      <p className="text-xs text-slate-400 mt-2 leading-relaxed">{entity.description}</p>
                    </div>

                    <div className="space-y-2">
                      <span className="text-[10px] text-slate-400 font-semibold block">Attributes Schema</span>
                      <div className="bg-[#0b0f19] border border-slate-800/60 rounded-lg overflow-hidden">
                        <table className="w-full text-[11px] text-left">
                          <thead>
                            <tr className="border-b border-slate-800 bg-[#0e1424] text-slate-400">
                              <th className="px-3 py-2 font-mono">Field Name</th>
                              <th className="px-3 py-2 font-mono">Data Type</th>
                            </tr>
                          </thead>
                          <tbody>
                            {Object.entries(entity.attributes).map(([field, dtype]: [any, any]) => (
                              <tr key={field} className="border-b border-slate-800/40 last:border-0 hover:bg-[#111827]/40 text-slate-300">
                                <td className="px-3 py-1.5 font-mono font-bold text-slate-200">{field}</td>
                                <td className="px-3 py-1.5 font-mono text-slate-400">{dtype}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-center py-12 text-slate-500 text-xs font-mono border border-slate-800 rounded-xl bg-slate-900/10">
                No data entities proposed yet.
              </div>
            )}
          </div>
        )}

        {/* APIS PANEL */}
        {activeSubTab === 'apis' && (
          <div className="space-y-4">
            {selectedArch?.apis.length > 0 ? (
              <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-[#1e293b] bg-slate-900/60 text-slate-400">
                      <th className="px-4 py-3 font-semibold">Code</th>
                      <th className="px-4 py-3 font-semibold">Method</th>
                      <th className="px-4 py-3 font-semibold">Endpoint Route</th>
                      <th className="px-4 py-3 font-semibold">Description</th>
                      <th className="px-4 py-3 font-semibold">Auth</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedArch.apis.map((api: any) => (
                      <tr key={api.id} className="border-b border-[#1e293b]/40 hover:bg-slate-900/20 text-slate-300">
                        <td className="px-4 py-3 font-mono font-semibold text-slate-400">{api.api_code}</td>
                        <td className="px-4 py-3">
                          <span className={`text-[10px] px-2 py-0.5 rounded font-mono font-bold border ${
                            api.method === 'POST'
                              ? 'bg-emerald-950/30 border-emerald-900/30 text-emerald-400'
                              : api.method === 'GET'
                              ? 'bg-blue-950/30 border-blue-900/30 text-blue-400'
                              : api.method === 'DELETE'
                              ? 'bg-red-950/30 border-red-900/30 text-red-400'
                              : 'bg-amber-950/30 border-amber-900/30 text-amber-400'
                          }`}>
                            {api.method}
                          </span>
                        </td>
                        <td className="px-4 py-3 font-mono font-bold text-slate-200">{api.path}</td>
                        <td className="px-4 py-3 text-slate-400">{api.description}</td>
                        <td className="px-4 py-3 font-mono">
                          {api.authentication_required ? (
                            <span className="text-blue-400 text-[10px]">Secure</span>
                          ) : (
                            <span className="text-slate-500 text-[10px]">Public</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="text-center py-12 text-slate-500 text-xs font-mono border border-slate-800 rounded-xl bg-slate-900/10">
                No APIs defined yet.
              </div>
            )}
          </div>
        )}

        {/* DECISIONS PANEL */}
        {activeSubTab === 'decisions' && (
          <div className="space-y-4 max-w-4xl">
            {selectedArch?.decisions.length > 0 ? (
              <div className="space-y-4">
                {selectedArch.decisions.map((dec: any) => (
                  <div key={dec.id} className="bg-slate-900/30 border border-slate-800 rounded-xl p-5 space-y-3">
                    <div className="flex justify-between items-start">
                      <div className="space-y-1">
                        <span className="text-[10px] text-slate-400 font-mono block">{dec.decision_code}</span>
                        <h4 className="text-sm font-bold text-white">{dec.title}</h4>
                      </div>
                      <span className="text-[9px] px-1.5 py-0.5 bg-blue-950/20 border border-blue-900/30 text-blue-400 rounded font-mono font-bold">
                        ADR RECORD
                      </span>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs mt-3">
                      <div className="space-y-1">
                        <span className="text-[10px] text-slate-400 font-medium">Context</span>
                        <p className="text-slate-300 leading-relaxed">{dec.context}</p>
                      </div>
                      <div className="space-y-1">
                        <span className="text-[10px] text-slate-400 font-medium">Decision Design</span>
                        <p className="text-slate-300 leading-relaxed font-semibold">{dec.decision}</p>
                      </div>
                      <div className="space-y-1">
                        <span className="text-[10px] text-slate-400 font-medium">Rationale</span>
                        <p className="text-slate-300 leading-relaxed">{dec.rationale}</p>
                      </div>
                      <div className="space-y-1">
                        <span className="text-[10px] text-slate-400 font-medium">Consequences</span>
                        <p className="text-slate-300 leading-relaxed text-slate-400">{dec.consequences}</p>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-center py-12 text-slate-500 text-xs font-mono border border-slate-800 rounded-xl bg-slate-900/10">
                No ADR decisions documented yet.
              </div>
            )}
          </div>
        )}

        {/* TRACEABILITY PANEL */}
        {activeSubTab === 'traceability' && (
          <div className="space-y-4 max-w-4xl">
            <h4 className="text-sm font-bold text-white mb-2">Requirement Traceability Mapping Tree</h4>
            {requirements.length > 0 && selectedArch ? (
              <div className="space-y-3">
                {requirements.map((req) => {
                  const mappedComponents = selectedArch.components.filter((c: any) =>
                    c.requirements.some((r: any) => r.requirement_code === req.requirement_code)
                  );
                  const mappedEntities = selectedArch.data_entities.filter((e: any) =>
                    e.requirements.some((r: any) => r.requirement_code === req.requirement_code)
                  );
                  const mappedApis = selectedArch.apis.filter((a: any) =>
                    a.requirements.some((r: any) => r.requirement_code === req.requirement_code)
                  );
                  const mappedDecisions = selectedArch.decisions.filter((d: any) =>
                    d.requirements.some((r: any) => r.requirement_code === req.requirement_code)
                  );

                  const isMapped =
                    mappedComponents.length > 0 ||
                    mappedEntities.length > 0 ||
                    mappedApis.length > 0 ||
                    mappedDecisions.length > 0;

                  return (
                    <div key={req.id} className="bg-slate-900/30 border border-slate-800 rounded-xl p-4 space-y-3">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center space-x-2">
                          <span className="text-xs font-bold text-slate-300 font-mono">{req.requirement_code}</span>
                          <span className="text-xs font-medium text-white">{req.title}</span>
                        </div>
                        <span className={`text-[9px] px-1.5 py-0.5 rounded font-mono border font-bold ${
                          isMapped
                            ? 'bg-blue-955/20 border-blue-900/30 text-blue-400'
                            : 'bg-slate-900 border-slate-800 text-slate-505'
                        }`}>
                          {isMapped ? 'MAPPED' : 'UNMAPPED'}
                        </span>
                      </div>

                      {isMapped ? (
                        <div className="pl-4 border-l border-slate-850 space-y-2 text-[11px] text-slate-400">
                          {mappedComponents.map((c: any) => (
                            <div key={c.id} className="flex items-center space-x-2">
                              <span className="font-mono text-slate-500">Component:</span>
                              <span className="font-semibold text-slate-300">{c.component_code}</span>
                              <span>â€” {c.name} ({c.technology})</span>
                            </div>
                          ))}
                          {mappedEntities.map((e: any) => (
                            <div key={e.id} className="flex items-center space-x-2">
                              <span className="font-mono text-slate-500">Data Model:</span>
                              <span className="font-semibold text-slate-300">{e.entity_code}</span>
                              <span>â€” {e.name}</span>
                            </div>
                          ))}
                          {mappedApis.map((a: any) => (
                            <div key={a.id} className="flex items-center space-x-2">
                              <span className="font-mono text-slate-500">API Endpoint:</span>
                              <span className="font-semibold text-slate-300">{a.api_code}</span>
                              <span className="bg-blue-955/40 text-blue-400 font-mono text-[9px] px-1 py-0.2 rounded border border-blue-900/20">{a.method}</span>
                              <span className="font-mono text-slate-300">{a.path}</span>
                            </div>
                          ))}
                          {mappedDecisions.map((d: any) => (
                            <div key={d.id} className="flex items-center space-x-2">
                              <span className="font-mono text-slate-500">Decision:</span>
                              <span className="font-semibold text-slate-300">{d.decision_code}</span>
                              <span>â€” {d.title}</span>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="pl-4 border-l border-slate-850 text-[11px] text-slate-505 italic">
                          No direct traceability artifacts mapped to this requirement version.
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="text-center py-12 text-slate-500 text-xs font-mono border border-slate-800 rounded-xl bg-slate-900/10">
                No approved functional requirements exist to view mapping tracings.
              </div>
            )}
          </div>
        )}

        {/* GENERATION HISTORY PANEL */}
        {activeSubTab === 'history' && (
          <div className="space-y-4">
            {generations.length > 0 ? (
              <div className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-[#1e293b] bg-slate-900/60 text-slate-400">
                      <th className="px-4 py-3 font-semibold">Started At</th>
                      <th className="px-4 py-3 font-semibold">Model Provider</th>
                      <th className="px-4 py-3 font-semibold">Latency</th>
                      <th className="px-4 py-3 font-semibold">Tokens</th>
                      <th className="px-4 py-3 font-semibold">Status</th>
                      <th className="px-4 py-3 font-semibold">Error Message / Artifact Version</th>
                    </tr>
                  </thead>
                  <tbody>
                    {generations.map((gen) => (
                      <tr key={gen.id} className="border-b border-[#1e293b]/40 hover:bg-slate-900/20 text-slate-300">
                        <td className="px-4 py-3 font-mono text-slate-400">
                          {new Date(gen.created_at).toLocaleString()}
                        </td>
                        <td className="px-4 py-3 text-slate-300 font-mono">
                          {gen.model_provider} / {gen.model_name}
                        </td>
                        <td className="px-4 py-3 text-slate-400 font-mono">
                          {gen.latency_ms !== null ? `${(gen.latency_ms / 1000).toFixed(2)}s` : 'N/A'}
                        </td>
                        <td className="px-4 py-3 text-slate-400 font-mono">
                          {gen.total_tokens !== null ? `${gen.total_tokens}` : 'N/A'}
                        </td>
                        <td className="px-4 py-3">
                          <span className={`text-[9px] px-1.5 py-0.5 rounded font-mono font-bold border ${
                            gen.status === 'GENERATED'
                              ? 'bg-emerald-950/30 border-emerald-900/30 text-emerald-400'
                              : gen.status === 'FAILED'
                              ? 'bg-red-950/30 border-red-900/30 text-red-400'
                              : 'bg-blue-955/30 border-blue-900/30 text-blue-400'
                          }`}>
                            {gen.status}
                          </span>
                        </td>
                        <td className="px-4 py-3 font-mono">
                          {gen.status === 'FAILED' ? (
                            <span className="text-red-400 text-xs block truncate max-w-xs">{gen.error_message}</span>
                          ) : gen.architecture_id ? (
                            <span className="text-emerald-400 text-xs">Linked Architecture Draft</span>
                          ) : (
                            <span className="text-slate-500">â€”</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="text-center py-12 text-slate-500 text-xs font-mono border border-slate-800 rounded-xl bg-slate-900/10">
                No system architecture generation cycles have been executed yet.
              </div>
            )}
          </div>
        )}
      </div>

      {/* ARCHITECTURE REFINEMENT MODAL */}
      {isRefineOpen && selectedArch && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-[#0f172a] border border-[#1e293b] w-full max-w-lg rounded-2xl overflow-hidden shadow-2xl">
            <div className="p-6 border-b border-[#1e293b] flex justify-between items-center">
              <div className="space-y-1">
                <span className="text-[10px] text-slate-400 font-mono block">v{selectedArch.version} · {selectedArch.title} · {selectedArch.status}</span>
                <h4 className="text-base font-bold text-white">Refine Architecture</h4>
              </div>
              <button
                onClick={() => setIsRefineOpen(false)}
                disabled={refining}
                className="text-slate-400 hover:text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <XCircle className="h-5 w-5" />
              </button>
            </div>

            <form onSubmit={handleRefine} className="p-6 space-y-4">
              <div className="flex items-center justify-between p-3 bg-slate-900/30 border border-slate-800 rounded-lg text-[10px]">
                <span className="text-slate-400 font-semibold">Refining from</span>
                <span className="font-mono font-bold text-slate-200">v{selectedArch.version} — {selectedArch.title} ({selectedArch.status})</span>
              </div>

              {refineError && (
                <div className="p-3 bg-red-950/20 border border-red-900/30 text-red-400 rounded-lg text-xs font-mono">
                  {refineError}
                </div>
              )}

              <div className="space-y-1">
                <label className="text-[10px] font-semibold text-slate-300 block">
                  Refinement Instruction
                </label>
                <textarea
                  value={refineInstruction}
                  onChange={(e) => setRefineInstruction(e.target.value)}
                  placeholder="Describe the changes to apply, e.g. add a dedicated notification service and separate core logic from AI intelligence and external integrations."
                  rows={5}
                  maxLength={2000}
                  disabled={refining}
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-3 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 resize-none"
                />
                <div className={`flex justify-between items-center text-[10px] font-mono ${
                  refineInstruction.trim().length > MAX_REFINEMENT_LENGTH ? 'text-red-400' : 'text-slate-500'
                }`}>
                  <span>{refineInstruction.trim().length}/2000 characters</span>
                  <span>
                    {refineInstruction.trim().length > MAX_REFINEMENT_LENGTH
                      ? 'Exceeds 2000 characters'
                      : refineInstruction.trim()
                      ? 'Will create a new DRAFT version'
                      : 'Required'}
                  </span>
                </div>
              </div>

              <div className="flex space-x-2 pt-2">
                <button
                  type="button"
                  onClick={() => setIsRefineOpen(false)}
                  disabled={refining}
                  className="flex-1 border border-slate-700 bg-slate-800 text-slate-300 py-2 rounded-lg text-xs font-semibold hover:bg-slate-700 hover:text-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={refining}
                  className="flex items-center justify-center space-x-2 flex-1 bg-blue-600 text-white py-2 rounded-lg text-xs font-bold hover:bg-blue-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {refining ? (
                    <>
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      <span>Refining Architecture...</span>
                    </>
                  ) : (
                    <>
                      <Wrench className="h-3.5 w-3.5" />
                      <span>Refine Architecture</span>
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* COMPONENT EDIT MODAL */}
      {editingComp && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-[#0f172a] border border-[#1e293b] w-full max-w-md rounded-2xl overflow-hidden shadow-2xl">
            <div className="p-6 border-b border-[#1e293b] flex justify-between items-center">
              <div className="space-y-1">
                <span className="text-[10px] text-slate-400 font-mono block">{editingComp.component_code}</span>
                <h4 className="text-base font-bold text-white">Refine Component Details</h4>
              </div>
              <button
                onClick={() => setEditingComp(null)}
                className="text-slate-400 hover:text-white transition-colors"
              >
                <XCircle className="h-5 w-5" />
              </button>
            </div>

            <form onSubmit={handleSaveComponent} className="p-6 space-y-4">
              {saveError && (
                <div className="p-3 bg-red-950/20 border border-red-900/30 text-red-400 rounded-lg text-xs font-mono">
                  {saveError}
                </div>
              )}

              <div className="space-y-1">
                <label className="text-[10px] font-semibold text-slate-300 block">Component Name</label>
                <input
                  type="text"
                  value={editCompName}
                  onChange={(e) => setEditCompName(e.target.value)}
                  required
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-semibold text-slate-300 block">Component Type</label>
                <input
                  type="text"
                  value={editCompType}
                  onChange={(e) => setEditCompType(e.target.value)}
                  required
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 font-mono"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-semibold text-slate-300 block">Description</label>
                <textarea
                  value={editCompDesc}
                  onChange={(e) => setEditCompDesc(e.target.value)}
                  required
                  rows={2}
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 resize-none"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-semibold text-slate-300 block">Technology Stack</label>
                <input
                  type="text"
                  value={editCompTech}
                  onChange={(e) => setEditCompTech(e.target.value)}
                  required
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 font-mono"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-semibold text-slate-300 block">Responsibilities (one per line)</label>
                <textarea
                  value={editCompResp}
                  onChange={(e) => setEditCompResp(e.target.value)}
                  required
                  rows={3}
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 resize-none"
                />
              </div>

              <div className="flex space-x-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditingComp(null)}
                  className="flex-1 border border-slate-700 bg-slate-800 text-slate-300 py-2 rounded-lg text-xs font-semibold hover:bg-slate-700 hover:text-white transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="flex-1 bg-blue-600 text-white py-2 rounded-lg text-xs font-bold hover:bg-blue-700 transition-colors"
                >
                  Save Changes
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* REJECTION REASON MODAL */}
      {isRejectOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-[#0f172a] border border-[#1e293b] w-full max-w-md rounded-2xl overflow-hidden shadow-2xl">
            <div className="p-6 border-b border-[#1e293b] flex justify-between items-center">
              <h4 className="text-base font-bold text-white">Reject Architecture Proposal</h4>
              <button
                onClick={() => setIsRejectOpen(false)}
                className="text-slate-400 hover:text-white transition-colors"
              >
                <XCircle className="h-5 w-5" />
              </button>
            </div>

            <div className="p-6 space-y-4">
              <div className="space-y-1">
                <label className="text-[10px] font-semibold text-slate-300 block">Provide Rejection Feedback (Optional)</label>
                <textarea
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  placeholder="Explain why this proposal is unsuitable. Feedback will help refine subsequent generative executions."
                  rows={4}
                  className="w-full bg-[#0c101f] border border-[#1e293b] rounded-lg p-3 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 resize-none"
                />
              </div>

              <div className="flex space-x-2 pt-2">
                <button
                  type="button"
                  onClick={() => setIsRejectOpen(false)}
                  className="flex-1 border border-slate-700 bg-slate-800 text-slate-300 py-2 rounded-lg text-xs font-semibold hover:bg-slate-700 hover:text-white transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleReject}
                  className="flex-1 bg-red-600 text-white py-2 rounded-lg text-xs font-bold hover:bg-red-700 transition-colors"
                >
                  Confirm Rejection
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
