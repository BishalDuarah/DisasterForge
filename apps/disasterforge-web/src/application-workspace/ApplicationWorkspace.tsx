import { useCallback, useEffect, useState } from 'react';
import { MousePointerClick } from 'lucide-react';
import { apiService, type ApplicationSummary } from '../services/api';
import { safeErrorMessage } from './presentation';
import ApplicationList from './ApplicationList';
import ApplicationDetail from './ApplicationDetail';
import GenerationHistory from './GenerationHistory';
import GenerationDetail from './GenerationDetail';
import GenerateApplicationForm from './GenerateApplicationForm';

interface ApplicationWorkspaceProps {
  projectId: string;
}

export default function ApplicationWorkspace({ projectId }: ApplicationWorkspaceProps) {
  const [applications, setApplications] = useState<ApplicationSummary[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedApplicationId, setSelectedApplicationId] = useState<string | null>(null);
  const [selectedGenerationId, setSelectedGenerationId] = useState<string | null>(null);

  const refreshApplications = useCallback(() => {
    setLoading(true);
    setListError(null);
    apiService
      .listApplications(projectId)
      .then((data) => {
        setApplications(data);
        setLoading(false);
      })
      .catch((err: unknown) => {
        setListError(safeErrorMessage((err as { status?: number })?.status, 'Could not load applications.'));
        setLoading(false);
      });
  }, [projectId]);

  useEffect(() => {
    refreshApplications();
  }, [refreshApplications]);

  const selectedApplication = applications?.find((app) => app.id === selectedApplicationId) ?? null;

  function handleSelectApplication(applicationId: string) {
    setSelectedApplicationId(applicationId);
    if (applicationId !== selectedApplicationId) {
      setSelectedGenerationId(null);
    }
  }

  function handleGenerated(applicationId: string, generationId: string) {
    refreshApplications();
    setSelectedApplicationId(applicationId);
    setSelectedGenerationId(generationId);
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-bold text-white flex items-center space-x-2">
          <MousePointerClick className="h-5 w-5 text-blue-500" />
          <span>Application Workspace</span>
        </h2>
        <p className="text-sm text-slate-400 mt-1">
          Review generated applications, their generation history, modules, artifacts and specification
          summaries.
        </p>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,360px)_minmax(0,1fr)] gap-6 items-start">
        <div className="space-y-6 xl:space-y-4">
          <ApplicationList
            applications={applications ?? []}
            loading={loading}
            error={listError}
            selectedId={selectedApplicationId}
            emptyHint="Use the form below to generate the first application."
            onSelect={handleSelectApplication}
            onRefresh={refreshApplications}
          />
          <GenerateApplicationForm projectId={projectId} onGenerated={handleGenerated} />
        </div>

        <div className="space-y-4">
          {!selectedApplication ? (
            <section className="bg-[#0c101f] border border-dashed border-[#1e293b] rounded-xl py-16 text-center">
              <p className="text-sm text-slate-500">
                Select an application from the list to view its details, generation history, and
                artifacts.
              </p>
            </section>
          ) : (
            <>
              <ApplicationDetail
                application={selectedApplication}
                onBack={() => {
                  setSelectedApplicationId(null);
                  setSelectedGenerationId(null);
                }}
              />
              <GenerationHistory
                projectId={projectId}
                applicationId={selectedApplication.id}
                selectedGenerationId={selectedGenerationId}
                onSelectGeneration={(generationId) => setSelectedGenerationId(generationId)}
              />
              {selectedGenerationId && (
                <GenerationDetail
                  projectId={projectId}
                  applicationId={selectedApplication.id}
                  generationId={selectedGenerationId}
                  onBack={() => setSelectedGenerationId(null)}
                />
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}