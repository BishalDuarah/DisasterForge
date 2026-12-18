import { History } from 'lucide-react';
import { useEffect, useState } from 'react';
import { apiService, type ApplicationGenerationSummary } from '../services/api';
import { formatDateTime, safeErrorMessage, shortId, statusClass, statusDotClass } from './presentation';

interface GenerationHistoryProps {
  projectId: string;
  applicationId: string;
  selectedGenerationId: string | null;
  onSelectGeneration: (generationId: string) => void;
}

export default function GenerationHistory({
  projectId,
  applicationId,
  selectedGenerationId,
  onSelectGeneration,
}: GenerationHistoryProps) {
  const [generations, setGenerations] = useState<ApplicationGenerationSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setGenerations(null);
    setError(null);
    apiService
      .listApplicationGenerations(projectId, applicationId)
      .then((data) => {
        if (!cancelled) setGenerations(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(safeErrorMessage((err as { status?: number })?.status, 'Could not load generations.'));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, applicationId]);

  return (
    <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-[#1e293b] flex items-center space-x-2">
        <History className="h-4.5 w-4.5 text-blue-500" />
        <h3 className="text-sm font-bold text-white">Generation History</h3>
        {generations && (
          <span className="text-xs text-slate-500 font-medium">({generations.length})</span>
        )}
      </div>

      <div>
        {generations === null && !error && (
          <div className="py-10 text-center text-slate-500 font-mono text-xs">
            Loading generations...
          </div>
        )}

        {error && (
          <div className="m-4 bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded">
            {error}
          </div>
        )}

        {generations?.length === 0 && (
          <div className="py-10 px-6 text-center bg-slate-900/20 border-t border-dashed border-slate-800">
            <p className="text-sm text-slate-400">No generations exist for this application yet.</p>
          </div>
        )}

        {generations && generations.length > 0 && (
          <div className="divide-y divide-slate-900/60">
            {generations.map((gen, index) => {
              const isSelected = gen.id === selectedGenerationId;
              return (
                <button
                  key={gen.id}
                  onClick={() => onSelectGeneration(gen.id)}
                  className={`w-full text-left px-5 py-3.5 transition-colors flex items-center justify-between gap-3 ${
                    isSelected ? 'bg-blue-600/5' : 'hover:bg-slate-900/40'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center space-x-2.5">
                      <p className="font-semibold text-white text-sm">Generation {index + 1}</p>
                      <span
                        className={`text-[9px] px-2 py-0.5 rounded-full font-semibold uppercase tracking-wider font-mono border flex items-center space-x-1 ${statusClass(gen.status)}`}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${statusDotClass(gen.status)}`} />
                        <span>{gen.status}</span>
                      </span>
                    </div>
                    <p className="text-[10px] text-slate-500 font-mono mt-1">
                      {shortId(gen.id)} · Created {formatDateTime(gen.created_at)}
                    </p>
                  </div>
                  <span className="text-[10px] text-slate-500">newest first</span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}