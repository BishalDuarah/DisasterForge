import { PencilRuler } from 'lucide-react';
import type { ApplicationSummary } from '../services/api';
import { formatDateTime, shortId, statusClass, statusDotClass } from './presentation';

interface ApplicationDetailProps {
  application: ApplicationSummary;
  onBack: () => void;
}

export default function ApplicationDetail({ application, onBack }: ApplicationDetailProps) {
  return (
    <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl">
      <div className="px-5 py-4 border-b border-[#1e293b]">
        <button onClick={onBack} className="text-xs text-slate-400 hover:text-blue-400 transition-colors">
          ← Back to all applications
        </button>
        <div className="mt-3 flex items-center space-x-2.5">
          <PencilRuler className="h-4.5 w-4.5 text-blue-500" />
          <h3 className="text-base font-bold text-white">{application.name}</h3>
          <span
            className={`text-[9px] px-2 py-0.5 rounded-full font-semibold uppercase tracking-wider font-mono border flex items-center space-x-1 ${statusClass(application.status)}`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${statusDotClass(application.status)}`} />
            <span>{application.status}</span>
          </span>
        </div>
        <p className="text-sm text-slate-400 mt-1.5">
          {application.description || 'No description provided.'}
        </p>
      </div>

      <dl className="px-5 py-4 grid grid-cols-2 md:grid-cols-3 gap-x-6 gap-y-3">
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Application ID</dt>
          <dd className="mt-0.5 text-sm text-slate-300 font-mono truncate">{application.id}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Source Plan</dt>
          <dd className="mt-0.5 text-sm text-slate-300 font-mono truncate">
            {application.source_plan_id ? shortId(application.source_plan_id) : '—'}
          </dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Template</dt>
          <dd className="mt-0.5 text-sm text-slate-300 font-mono truncate">
            {application.template_id ? shortId(application.template_id) : '—'}
          </dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Technology Profile</dt>
          <dd className="mt-0.5 text-sm text-slate-300 font-mono truncate">
            {application.technology_profile_id ? shortId(application.technology_profile_id) : '—'}
          </dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Created By</dt>
          <dd className="mt-0.5 text-sm text-slate-300">{application.created_by ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">Last Updated</dt>
          <dd className="mt-0.5 text-sm text-slate-300">{formatDateTime(application.updated_at)}</dd>
        </div>
      </dl>
    </section>
  );
}