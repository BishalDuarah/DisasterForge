import { useEffect, useState } from 'react';
import { AlertOctagon, Cpu, Loader2 } from 'lucide-react';
import type { ApplicationGenerationDetail } from '../services/api';
import { apiService } from '../services/api';
import { formatDateTime, safeErrorMessage, shortId, statusClass, statusDotClass } from './presentation';
import ModuleList from './ModuleList';
import ArtifactMetadataList from './ArtifactMetadataList';
import SpecificationSummary from './SpecificationSummary';

interface GenerationDetailProps {
  projectId: string;
  applicationId: string;
  generationId: string | null;
  onBack: () => void;
}

export default function GenerationDetail({
  projectId,
  applicationId,
  generationId,
  onBack,
}: GenerationDetailProps) {
  const [detail, setDetail] = useState<ApplicationGenerationDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setDetail(null);
    setError(null);
    if (!generationId) return;
    apiService
      .getApplicationGeneration(projectId, applicationId, generationId)
      .then((data) => {
        if (!cancelled) setDetail(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(safeErrorMessage((err as { status?: number })?.status, 'Could not load generation details.'));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, applicationId, generationId]);

  if (!generationId) {
    return (
      <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl">
        <div className="py-16 text-center text-slate-500 text-sm">
          Select a generation above to view its details.
        </div>
      </section>
    );
  }

  if (!detail && !error) {
    return (
      <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl">
        <div className="py-16 text-center text-slate-500 font-mono text-xs flex items-center justify-center space-x-2">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          <span>Loading generation details...</span>
        </div>
      </section>
    );
  }

  if (error) {
    return (
      <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl">
        <div className="m-4 bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded flex items-center space-x-2">
          <AlertOctagon className="h-3.5 w-3.5" />
          <span>{error}</span>
        </div>
      </section>
    );
  }

  const gen = detail!.generation;

  return (
    <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-[#1e293b]">
        <button onClick={onBack} className="text-xs text-slate-400 hover:text-blue-400 transition-colors">
          ← Back to generation history
        </button>
        <div className="mt-3 flex items-center space-x-2.5">
          <Cpu className="h-4.5 w-4.5 text-blue-500" />
          <h3 className="text-base font-bold text-white">Generation Details</h3>
          <span
            className={`text-[9px] px-2 py-0.5 rounded-full font-semibold uppercase tracking-wider font-mono border flex items-center space-x-1 ${statusClass(gen.status)}`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${statusDotClass(gen.status)}`} />
            <span>{gen.status}</span>
          </span>
        </div>
        <p className="text-[10px] text-slate-500 font-mono mt-1.5">
          Generation {shortId(gen.id)} · Source plan v{gen.source_plan_version} · Created{' '}
          {formatDateTime(gen.created_at)}
        </p>
      </div>

      {gen.error_code && (
        <div className="mx-5 mt-4 bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded">
          Generation failed ({gen.status === 'FAILED' ? gen.error_code : 'Rejected'}).
        </div>
      )}

      <dl className="px-5 py-4 grid grid-cols-2 md:grid-cols-3 gap-x-6 gap-y-3 border-b border-slate-900/60">
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Generation ID</dt>
          <dd className="mt-0.5 text-sm text-slate-300 font-mono">{gen.id}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Source Plan</dt>
          <dd className="mt-0.5 text-sm text-slate-300 font-mono">{shortId(gen.source_plan_id)}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Source Plan Version</dt>
          <dd className="mt-0.5 text-sm text-slate-300">v{gen.source_plan_version}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Template</dt>
          <dd className="mt-0.5 text-sm text-slate-300 font-mono">{shortId(gen.template_id)}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Technology Profile</dt>
          <dd className="mt-0.5 text-sm text-slate-300 font-mono">{shortId(gen.technology_profile_id)}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Provider</dt>
          <dd className="mt-0.5 text-sm text-slate-300">{gen.provider}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Model</dt>
          <dd className="mt-0.5 text-sm text-slate-300">{gen.model}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Started</dt>
          <dd className="mt-0.5 text-sm text-slate-300">{formatDateTime(gen.started_at)}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Completed</dt>
          <dd className="mt-0.5 text-sm text-slate-300">{formatDateTime(gen.completed_at)}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Latency</dt>
          <dd className="mt-0.5 text-sm text-slate-300">
            {gen.latency_ms === null ? '—' : `${gen.latency_ms.toLocaleString()} ms`}
          </dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Tokens</dt>
          <dd className="mt-0.5 text-sm text-slate-300">
            {gen.total_tokens === null
              ? '—'
              : `${gen.total_tokens.toLocaleString()} total (${gen.input_tokens?.toLocaleString() ?? 0} in · ${gen.output_tokens?.toLocaleString() ?? 0} out)`}
          </dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Created By</dt>
          <dd className="mt-0.5 text-sm text-slate-300">{gen.created_by ?? '—'}</dd>
        </div>
      </dl>

      {gen.user_request && (
        <div className="px-5 py-4 border-b border-slate-900/60">
          <p className="text-[10px] uppercase tracking-wider text-slate-500 font-bold mb-1.5">
            User Request
          </p>
          <p className="text-sm text-slate-300 whitespace-pre-wrap">{gen.user_request}</p>
        </div>
      )}

      <div className="p-5 space-y-4">
        <SpecificationSummary specification={detail!.specification_summary} />
        <ModuleList modules={detail!.modules} />
        <ArtifactMetadataList
          artifacts={detail!.artifacts}
          projectId={projectId}
          applicationId={applicationId}
          generationId={generationId}
        />
      </div>
    </section>
  );
}