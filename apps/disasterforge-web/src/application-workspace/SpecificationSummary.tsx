import { ClipboardList } from 'lucide-react';
import type { GenerationSpecificationSummary } from '../services/api';

interface SpecificationSummaryProps {
  specification: GenerationSpecificationSummary | null | undefined;
}

export default function SpecificationSummary({ specification }: SpecificationSummaryProps) {
  return (
    <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-[#1e293b] flex items-center space-x-2">
        <ClipboardList className="h-4 w-4 text-cyan-400" />
        <h4 className="text-sm font-bold text-white">Generated Specification Summary</h4>
      </div>

      {!specification ? (
        <div className="py-6 px-5 text-sm text-slate-500 bg-slate-900/20 border-t border-dashed border-slate-800">
          The specification summary is unavailable for this generation.
        </div>
      ) : (
        <dl className="px-5 py-4 grid grid-cols-2 md:grid-cols-3 gap-x-6 gap-y-3">
          <div>
            <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Schema Version</dt>
            <dd className="mt-0.5 text-sm text-slate-300 font-mono">{specification.schema_version}</dd>
          </div>
          <div>
            <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Application Name</dt>
            <dd className="mt-0.5 text-sm text-slate-300">{specification.application_name ?? '—'}</dd>
          </div>
          <div>
            <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Application Code</dt>
            <dd className="mt-0.5 text-sm text-slate-300 font-mono">{specification.application_code ?? '—'}</dd>
          </div>
          <div>
            <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Modules</dt>
            <dd className="mt-0.5 text-sm text-slate-300">{specification.module_count}</dd>
          </div>
          <div>
            <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Artifacts</dt>
            <dd className="mt-0.5 text-sm text-slate-300">{specification.artifact_count}</dd>
          </div>
          <div>
            <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">External Dependencies</dt>
            <dd className="mt-0.5 text-sm text-slate-300">{specification.external_dependency_count}</dd>
          </div>
          <div className="col-span-2 md:col-span-3">
            <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Traceability</dt>
            <dd className="mt-0.5 text-sm text-slate-300">
              {specification.has_traceability
                ? 'Requirements are traceable to generated artifacts'
                : 'No traceability registered'}
            </dd>
          </div>
        </dl>
      )}
    </section>
  );
}