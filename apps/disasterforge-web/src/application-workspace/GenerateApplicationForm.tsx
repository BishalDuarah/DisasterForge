import { useState } from 'react';
import { CheckCircle2, Loader2, Rocket, XCircle } from 'lucide-react';
import { apiService, type GenerationRequest } from '../services/api';
import { safeErrorMessage } from './presentation';

const USER_REQUEST_MAX = 2000;
const UUID_PATTERN = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;

interface GenerateApplicationFormProps {
  projectId: string;
  onGenerated: (applicationId: string, generationId: string) => void;
}

function validateUuid(value: string, label: string): string | null {
  if (!value) return `${label} is required.`;
  if (!UUID_PATTERN.test(value)) return `${label} must be a valid UUID.`;
  return null;
}

export default function GenerateApplicationForm({ projectId, onGenerated }: GenerateApplicationFormProps) {
  const [sourcePlanId, setSourcePlanId] = useState('');
  const [templateId, setTemplateId] = useState('');
  const [technologyProfileId, setTechnologyProfileId] = useState('');
  const [userRequest, setUserRequest] = useState('');
  const [phase, setPhase] = useState<'idle' | 'submitting' | 'waiting' | 'success' | 'error'>('idle');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const remaining = USER_REQUEST_MAX - userRequest.length;

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setErrorMessage(null);

    const sourcePlanError = validateUuid(sourcePlanId.trim(), 'Source Plan ID');
    const templateError = validateUuid(templateId.trim(), 'Template ID');
    const profileError = validateUuid(technologyProfileId.trim(), 'Technology Profile ID');
    if (sourcePlanError || templateError || profileError) {
      setPhase('error');
      setErrorMessage(sourcePlanError ?? templateError ?? profileError);
      return;
    }
    if (!userRequest.trim()) {
      setPhase('error');
      setErrorMessage('Please describe what you want the application to do.');
      return;
    }

    const requestBody: GenerationRequest = {
      source_plan_id: sourcePlanId.trim(),
      template_id: templateId.trim(),
      technology_profile_id: technologyProfileId.trim(),
      user_request: userRequest.trim().slice(0, USER_REQUEST_MAX),
    };

    setPhase('submitting');
    try {
      const response = await apiService.generateApplication(projectId, requestBody);
      setPhase('waiting');
      await new Promise<void>((resolve) => {
        // Brief pause so the "Submission accepted — waiting for the service"
        // state is perceptible before reads are refreshed as authoritative.
        setTimeout(resolve, 150);
      });
      setPhase('success');
      setSourcePlanId('');
      setTemplateId('');
      setTechnologyProfileId('');
      setUserRequest('');
      onGenerated(response.application.id, response.generation.id);
    } catch (err) {
      const status = (err as { status?: number })?.status;
      setPhase('error');
      setErrorMessage(safeErrorMessage(status, 'The generation request failed. Please try again.'));
    }
  }

  const inputClass =
    'w-full bg-[#0a0e1a] border border-slate-800 rounded-lg px-3 py-2 text-sm text-white placeholder-slate-600 focus:outline-none focus:ring-2 focus:ring-blue-600/40 focus:border-blue-500 font-mono';

  return (
    <section className="bg-[#0c101f] border border-[#1e293b] rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-[#1e293b] flex items-center space-x-2">
        <Rocket className="h-4.5 w-4.5 text-blue-500" />
        <h4 className="text-sm font-bold text-white">Generate a New Application</h4>
      </div>

      <form onSubmit={handleSubmit} noValidate className="px-5 py-4 space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label htmlFor="source-plan-id" className="block text-[10px] uppercase tracking-wider text-slate-500 font-bold mb-1.5">
              Source Plan ID
            </label>
            <input
              id="source-plan-id"
              type="text"
              value={sourcePlanId}
              onChange={(e) => setSourcePlanId(e.target.value)}
              placeholder="00000000-0000-0000-0000-000000000000"
              required
              className={inputClass}
            />
          </div>
          <div>
            <label htmlFor="template-id" className="block text-[10px] uppercase tracking-wider text-slate-500 font-bold mb-1.5">
              Template ID
            </label>
            <input
              id="template-id"
              type="text"
              value={templateId}
              onChange={(e) => setTemplateId(e.target.value)}
              placeholder="00000000-0000-0000-0000-000000000000"
              required
              className={inputClass}
            />
          </div>
          <div>
            <label htmlFor="technology-profile-id" className="block text-[10px] uppercase tracking-wider text-slate-500 font-bold mb-1.5">
              Technology Profile ID
            </label>
            <input
              id="technology-profile-id"
              type="text"
              value={technologyProfileId}
              onChange={(e) => setTechnologyProfileId(e.target.value)}
              placeholder="00000000-0000-0000-0000-000000000000"
              required
              className={inputClass}
            />
          </div>
        </div>

        <div>
          <div className="flex items-center justify-between mb-1.5">
            <label htmlFor="user-request" className="text-[10px] uppercase tracking-wider text-slate-500 font-bold">
              What should the application do?
            </label>
            <span
              className={`text-[10px] font-mono ${remaining < 0 ? 'text-red-400' : 'text-slate-500'}`}
              data-testid="user-request-remaining"
            >
              {remaining} chars left
            </span>
          </div>
          <textarea
            id="user-request"
            value={userRequest}
            onChange={(e) => {
              if (e.target.value.length <= USER_REQUEST_MAX) setUserRequest(e.target.value);
            }}
            maxLength={USER_REQUEST_MAX}
            rows={4}
            placeholder="Describe the public-facing behavior you want generated. For example: a flood-risk alerting dashboard with a public feed of warnings and an admin review queue."
            className="w-full bg-[#0a0e1a] border border-slate-800 rounded-lg px-3 py-2 text-sm text-white placeholder-slate-600 focus:outline-none focus:ring-2 focus:ring-blue-600/40 focus:border-blue-500 resize-y"
          />
        </div>

        {phase === 'error' && errorMessage && (
          <div className="bg-red-950/20 border border-red-900/40 text-red-400 text-xs p-3 rounded flex items-center space-x-2">
            <XCircle className="h-3.5 w-3.5 shrink-0" />
            <span data-testid="generate-error">{errorMessage}</span>
          </div>
        )}

        {phase === 'success' && (
          <div className="bg-emerald-950/20 border border-emerald-900/40 text-emerald-400 text-xs p-3 rounded flex items-center space-x-2">
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
            <span>Generation submitted. Results are being loaded below.</span>
          </div>
        )}

        {(phase === 'submitting' || phase === 'waiting') && (
          <div className="bg-blue-950/20 border border-blue-900/40 text-blue-400 text-xs p-3 rounded flex items-center space-x-2">
            <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
            <span>
              {phase === 'submitting'
                ? 'Submitting your request to the generation service...'
                : 'Submission accepted — waiting for the service to complete...'}
            </span>
          </div>
        )}

        <div className="flex items-center justify-between pt-1">
          <p className="text-[10px] text-slate-500">
            Generation happens asynchronously; reuse the form to start another run.
          </p>
          <button
            type="submit"
            disabled={phase === 'submitting' || phase === 'waiting'}
            className="bg-blue-600 hover:bg-blue-500 disabled:bg-slate-700 disabled:text-slate-400 disabled:cursor-not-allowed text-white text-sm font-semibold px-4 py-2 rounded-lg transition-colors flex items-center space-x-2"
          >
            {(phase === 'submitting' || phase === 'waiting') && (
              <Loader2 className="h-4 w-4 animate-spin" />
            )}
            <span>{phase === 'submitting' || phase === 'waiting' ? 'Generating...' : 'Generate Application'}</span>
          </button>
        </div>
      </form>
    </section>
  );
}