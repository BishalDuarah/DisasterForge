import { useState } from 'react';
import { Eye, FileText } from 'lucide-react';
import type { ApplicationArtifact } from '../services/api';
import { formatBytes, pluralize, shortId } from './presentation';
import ArtifactInspector from './ArtifactInspector';

interface ArtifactMetadataListProps {
  artifacts: ApplicationArtifact[];
  projectId: string;
  applicationId: string;
  generationId: string;
}

export default function ArtifactMetadataList({
  artifacts,
  projectId,
  applicationId,
  generationId,
}: ArtifactMetadataListProps) {
  const [inspectedId, setInspectedId] = useState<string | null>(null);

  return (
    <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-[#1e293b] flex items-center space-x-2">
        <FileText className="h-4 w-4 text-amber-400" />
        <h4 className="text-sm font-bold text-white">Artifacts</h4>
        <span className="text-xs text-slate-500">
          ({artifacts.length} {pluralize(artifacts.length, 'artifact')} · metadata + read-only text inspection)
        </span>
      </div>

      {artifacts.length === 0 ? (
        <div className="py-6 px-5 text-sm text-slate-500 bg-slate-900/20 border-t border-dashed border-slate-800">
          No artifact metadata is available for this generation.
        </div>
      ) : (
        <div className="divide-y divide-slate-900/60">
          {artifacts.map((artifact) => {
            const inspecting = inspectedId === artifact.id;
            return (
              <div key={artifact.id} className="px-5 py-3.5">
                <div className="flex items-center space-x-2.5">
                  <p className="font-mono text-xs text-slate-300 truncate">{artifact.artifact_path}</p>
                  <span className="text-[9px] px-2 py-0.5 rounded-full bg-slate-800 border border-slate-700 text-slate-400 uppercase tracking-wider font-mono">
                    {artifact.artifact_type ?? 'unknown'}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[10px] text-slate-500 font-mono">
                  <span>Size: {formatBytes(artifact.size)}</span>
                  <span>SHA-256: {artifact.sha256 ? shortId(artifact.sha256) : '—'}</span>
                  <span>Status: {artifact.status}</span>
                  {artifact.module_id && <span>Module: {shortId(artifact.module_id)}</span>}
                  <button
                    onClick={() => setInspectedId(inspecting ? null : artifact.id)}
                    className="inline-flex items-center space-x-1 px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-300 hover:text-white hover:border-slate-500 transition-colors uppercase tracking-wider"
                  >
                    <Eye className="h-3 w-3" />
                    <span>{inspecting ? 'Close' : 'Inspect'}</span>
                  </button>
                </div>
                {inspecting && (
                  <ArtifactInspector
                    projectId={projectId}
                    applicationId={applicationId}
                    generationId={generationId}
                    artifactId={artifact.id}
                    artifactPath={artifact.artifact_path}
                    onClose={() => setInspectedId(null)}
                  />
                )}
              </div>
            );
          })}
        </div>
      )}

      <div className="px-5 py-2 border-t border-slate-900/60 text-[10px] text-slate-500 bg-slate-900/20">
        Text inspection is read-only and never cached locally.
      </div>
    </section>
  );
}