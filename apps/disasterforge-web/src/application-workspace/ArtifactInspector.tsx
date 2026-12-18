import { useEffect, useState } from 'react';
import { AlertOctagon, FileCode2, Loader2, X } from 'lucide-react';
import type { ApplicationArtifactContent } from '../services/api';
import { apiService } from '../services/api';
import { formatBytes, shortId } from './presentation';

interface ArtifactInspectorProps {
  projectId: string;
  applicationId: string;
  generationId: string;
  artifactId: string;
  artifactPath: string;
  onClose: () => void;
}

// User-safe, status-derived messages. Backend internals and physical paths are
// never surfaced to the inspector.
const INSPECT_ERRORS: Record<number, string> = {
  401: 'Your session has expired. Please sign in again.',
  403: 'You do not have access to this project.',
  404: 'This artifact is not available for inspection.',
  413: 'This artifact is too large to inspect.',
  415: 'This artifact is not readable as text.',
  422: 'This artifact cannot be inspected.',
  502: 'This artifact could not be read right now.',
  503: 'This artifact could not be read right now.',
};

function inspectErrorMessage(status: number | undefined): string {
  return INSPECT_ERRORS[status ?? 0] ?? 'This artifact could not be inspected.';
}

export default function ArtifactInspector({
  projectId,
  applicationId,
  generationId,
  artifactId,
  artifactPath,
  onClose,
}: ArtifactInspectorProps) {
  const [content, setContent] = useState<ApplicationArtifactContent | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setContent(null);
    apiService
      .getArtifactContent(projectId, applicationId, generationId, artifactId)
      .then((data) => {
        if (!cancelled) setContent(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(inspectErrorMessage((err as { status?: number })?.status));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, applicationId, generationId, artifactId]);

  return (
    <div className="mt-3 border border-[#1e293b] rounded-lg bg-slate-950/60 overflow-hidden">
      <div className="px-4 py-2.5 border-b border-[#1e293b] flex items-center justify-between gap-3">
        <div className="flex items-center space-x-2 min-w-0">
          <FileCode2 className="h-3.5 w-3.5 text-amber-400 shrink-0" />
          <p className="font-mono text-xs text-slate-300 truncate">{artifactPath}</p>
        </div>
        <button
          onClick={onClose}
          aria-label="Close inspection"
          className="text-slate-500 hover:text-slate-300 transition-colors shrink-0"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      {loading && (
        <div className="px-4 py-5 text-xs text-slate-500 font-mono flex items-center space-x-2">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          <span>Reading artifact text...</span>
        </div>
      )}

      {!loading && error && (
        <div className="px-4 py-5 flex items-start space-x-2 text-xs text-red-400 bg-red-950/20">
          <AlertOctagon className="h-3.5 w-3.5 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {!loading && !error && content && (
        <>
          <pre
            className="px-4 py-3 overflow-x-auto font-mono text-xs text-slate-300 whitespace-pre-wrap break-words leading-relaxed"
            data-testid="artifact-content"
          >
            {content.content}
          </pre>
          <div className="px-4 py-2 border-t border-slate-900/60 flex flex-wrap items-center gap-x-4 gap-y-1 text-[10px] text-slate-500 font-mono">
            <span>Size: {formatBytes(content.size)}</span>
            <span>SHA-256: {shortId(content.sha256)}</span>
            <span>UTF-8 text · read-only</span>
          </div>
        </>
      )}
    </div>
  );
}