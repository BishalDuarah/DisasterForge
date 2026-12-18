import { Boxes } from 'lucide-react';
import type { ApplicationModule } from '../services/api';
import { pluralize, shortId } from './presentation';

interface ModuleListProps {
  modules: ApplicationModule[];
}

export default function ModuleList({ modules }: ModuleListProps) {
  return (
    <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-[#1e293b] flex items-center space-x-2">
        <Boxes className="h-4 w-4 text-violet-400" />
        <h4 className="text-sm font-bold text-white">Modules</h4>
        <span className="text-xs text-slate-500">({modules.length} {pluralize(modules.length, 'module')})</span>
      </div>

      {modules.length === 0 ? (
        <div className="py-6 px-5 text-sm text-slate-500 bg-slate-900/20 border-t border-dashed border-slate-800">
          No module metadata is available for this generation.
        </div>
      ) : (
        <div className="divide-y divide-slate-900/60">
          {modules.map((module) => (
            <div key={module.id} className="px-5 py-3.5">
              <div className="flex items-center space-x-2.5">
                <span className="font-mono text-[10px] bg-slate-800 border border-slate-700 text-blue-400 px-2 py-0.5 rounded font-semibold">
                  {module.module_code}
                </span>
                <p className="font-semibold text-white text-sm">{module.name}</p>
                {module.module_type && (
                  <span className="text-[10px] text-slate-500 uppercase tracking-wider font-mono">
                    {module.module_type}
                  </span>
                )}
              </div>
              {module.description && (
                <p className="text-xs text-slate-400 mt-1.5">{module.description}</p>
              )}
              <p className="text-[10px] text-slate-500 font-mono mt-1.5">
                Module ID: {shortId(module.id)} · Source task:{' '}
                {module.source_task_id ? shortId(module.source_task_id) : '—'}
              </p>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}