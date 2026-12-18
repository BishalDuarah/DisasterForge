import type {
  ApplicationArtifact,
  ApplicationArtifactContent,
  ApplicationGenerationAudit,
  ApplicationGenerationDetail,
  ApplicationGenerationSummary,
  ApplicationModule,
  ApplicationSummary,
  GenerateApplicationResponse,
  GenerationSpecificationSummary,
} from '../../services/api';

export const PROJECT_ID = '00000000-0000-0000-0000-000000000001';

export const SOURCE_PLAN_ID = 'f0000000-0000-0000-0000-000000000001';
export const TEMPLATE_ID = 'e0000000-0000-0000-0000-000000000001';
export const TECHNOLOGY_PROFILE_ID = 'd0000000-0000-0000-0000-000000000001';

export const APPLICATION_ID = 'a0000000-0000-0000-0000-000000000001';
export const GENERATION_ID = 'g0000000-0000-0000-0000-000000000001';

export const APPLICATION: ApplicationSummary = {
  id: APPLICATION_ID,
  project_id: PROJECT_ID,
  source_plan_id: SOURCE_PLAN_ID,
  template_id: TEMPLATE_ID,
  technology_profile_id: TECHNOLOGY_PROFILE_ID,
  name: 'FloodShield Alerting App',
  description: 'Public flood-risk alerting dashboard.',
  status: 'GENERATED',
  created_by: 'owner@example.com',
  created_at: '2026-09-10T09:30:00Z',
  updated_at: '2026-09-10T09:45:00Z',
};

export const SECOND_APPLICATION: ApplicationSummary = {
  ...APPLICATION,
  id: 'a0000000-0000-0000-0000-000000000002',
  name: 'Emergency Dispatch Console',
  status: 'DRAFT',
};

export const GENERATION: ApplicationGenerationSummary = {
  id: GENERATION_ID,
  project_id: PROJECT_ID,
  source_plan_id: SOURCE_PLAN_ID,
  source_plan_version: 3,
  template_id: TEMPLATE_ID,
  technology_profile_id: TECHNOLOGY_PROFILE_ID,
  status: 'GENERATED',
  agent_type: 'application_generator',
  agent_version: '1.0.0',
  prompt_version: '1.2.0',
  provider: 'internal',
  model: 'disasterforge-llm',
  started_at: '2026-09-10T09:31:00Z',
  completed_at: '2026-09-10T09:41:00Z',
  latency_ms: 600000,
  created_by: 'owner@example.com',
  created_at: '2026-09-10T09:30:30Z',
  error_code: null,
};

export const GENERATION_AUDIT: ApplicationGenerationAudit = {
  ...GENERATION,
  user_request: 'Build a flood-risk alerting dashboard.',
  input_tokens: 1200,
  output_tokens: 3400,
  total_tokens: 4600,
  error_message: null,
};

export const MODULES: ApplicationModule[] = [
  {
    id: 'm0000000-0000-0000-0000-000000000001',
    application_id: APPLICATION_ID,
    module_code: 'MOD_WARNING_FEED',
    name: 'Warning Feed Public API',
    description: 'Public feed of issued flood warnings.',
    module_type: 'api',
    source_task_id: '00000000-0000-0000-0000-000000000011',
    created_at: '2026-09-10T09:35:00Z',
    updated_at: '2026-09-10T09:35:00Z',
  },
];

export const ARTIFACTS: ApplicationArtifact[] = [
  {
    id: 'af000000-0000-0000-0000-000000000001',
    application_id: APPLICATION_ID,
    generation_id: GENERATION_ID,
    module_id: MODULES[0].id,
    source_task_id: '00000000-0000-0000-0000-000000000011',
    artifact_path: 'apps/floodshield-web/src/api/warnings.ts',
    artifact_type: 'source',
    size: 18432,
    sha256: '4feb2de99a7d4a4c2b84f0a1e5c316d7',
    status: 'WRITTEN',
    created_at: '2026-09-10T09:39:00Z',
    updated_at: '2026-09-10T09:39:00Z',
  },
];

export const SPEC_SUMMARY: GenerationSpecificationSummary = {
  schema_version: '1.0',
  application_name: 'FloodShield Alerting App',
  application_code: 'floodshield-alerting',
  module_count: 1,
  artifact_count: 1,
  external_dependency_count: 2,
  has_traceability: true,
};

export const ARTIFACT_CONTENT: ApplicationArtifactContent = {
  id: ARTIFACTS[0].id,
  application_id: APPLICATION_ID,
  generation_id: GENERATION_ID,
  module_id: MODULES[0].id,
  artifact_path: 'apps/floodshield-web/src/api/warnings.ts',
  artifact_type: 'source',
  size: 44,
  sha256: 'a'.repeat(64),
  content: 'export const WARNINGS: Warning[] = [];\n',
};

export const DETAIL: ApplicationGenerationDetail = {
  application: APPLICATION,
  generation: GENERATION_AUDIT,
  specification_summary: SPEC_SUMMARY,
  modules: MODULES,
  artifacts: ARTIFACTS,
};

export const GENERATE_RESPONSE: GenerateApplicationResponse = {
  application: APPLICATION,
  generation: GENERATION_AUDIT,
  specification_summary: SPEC_SUMMARY,
  modules: MODULES,
  artifacts: ARTIFACTS,
  evaluation: { success: true },
};