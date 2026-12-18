import {
  AppWindow,
  ArrowDown,
  ChevronRight,
  FolderGit2,
  RefreshCw,
} from 'lucide-react';
import type { ApplicationSummary } from '../services/api';
import { formatDateTime, shortId, statusClass, statusDotClass } from './presentation';

interface ApplicationListProps {
  applications: ApplicationSummary[];
  loading: boolean;
  error: string | null;
  selectedId: string | null;
  emptyHint?: string;
  onSelect: (applicationId: string) => void;
  onRefresh: () => void;
}

export default function ApplicationList({
  applications,
  loading,
  error,
  selectedId,
  emptyHint,
  onSelect,
  onRefresh,
}: ApplicationListProps) {
  return (
    <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
      <div className="flex items-center justify-between px-5 py-4 border-b border-[#1e293b]">
        <div className="flex items-center space-x-2">
          <AppWindow className="h-4.5 w-4.5 text-blue-500" />
          <h3 className="text-sm font-bold text-white">
            Applications{' '}
            {!loading && !error && (
              <span className="text-slate-500 font-medium">({applications.length})</span>
            )}
          </h3>
        </div>
        <button
          onClick={onRefresh}
          disabled={loading}
          title="Refresh applications"
          className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 disabled:opacity-50 transition-colors"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      <div>
        {loading && applications.length === 0 && (
          <div className="py-12 text-center text-slate-500 font-mono text-xs">
            Loading applications...
          </div>
        )}

        {!loading && error && (
          <div className="m-4 bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded">
            {error}
          </div>
        )}

        {!loading && !error && applications.length === 0 && (
          <div className="py-12 px-6 text-center bg-slate-900/20 border-t border-dashed border-slate-800">
            <FolderGit2 className="h-8 w-8 text-slate-500 mx-auto mb-3" />
            <p className="text-sm text-slate-400">
              No applications have been generated for this project yet.
            </p>
            {emptyHint && (
              <p className="mt-1 text-xs text-slate-500">{emptyHint}</p>
            )}
          </div>
        )}

        {!loading && !error && applications.length > 0 && (
          <div className="divide-y divide-slate-900/60">
            <div className="px-5 py-2 text-[10px] font-bold text-slate-500 uppercase tracking-wider flex items-center space-x-1.5 border-b border-slate-900/60">
              <ArrowDown className="h-3 w-3" />
              <span>Newest first</span>
            </div>
            {applications.map((app) => {
              const isSelected = app.id === selectedId;
              return (
                <button
                  key={app.id}
                  onClick={() => onSelect(app.id)}
                  className={`w-full text-left px-5 py-4 transition-colors flex items-center justify-between gap-3 ${
                    isSelected
                      ? 'bg-blue-600/5'
                      : 'hover:bg-slate-900/40'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center space-x-2.5">
                      <p className="font-semibold text-white text-sm truncate">
                        {app.name}
                      </p>
                      <span
                        className={`text-[9px] px-2 py-0.5 rounded-full font-semibold uppercase tracking-wider font-mono border flex items-center space-x-1 ${statusClass(app.status)}`}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${statusDotClass(app.status)}`} />
                        <span>{app.status}</span>
                      </span>
                    </div>
                    <p className="text-xs text-slate-400 mt-1 truncate">
                      {app.description || 'No description provided.'}
                    </p>
                    <p className="text-[10px] text-slate-500 font-mono mt-1">
                      ID: {shortId(app.id)} · Created {formatDateTime(app.created_at)}
                    </p>
                  </div>
                  <ChevronRight
                    className={`h-4 w-4 shrink-0 ${
                      isSelected ? 'text-blue-400' : 'text-slate-600'
                    }`}
                  />
                </button>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}