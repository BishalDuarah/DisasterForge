const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
}

export interface ReadyResponse {
  status: string;
  database: string;
  service: string;
  version: string;
}

export interface UserResponse {
  id: string;
  name: string;
  email: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

export interface OrganizationResponse {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface OrganizationMemberResponse {
  user_id: string;
  organization_id: string;
  role: 'OWNER' | 'ADMIN' | 'MEMBER';
  name: string;
  email: string;
  created_at: string;
}

export interface ProjectResponse {
  id: string;
  organization_id: string;
  name: string;
  description: string | null;
  disaster_type: string;
  status: 'ACTIVE' | 'ARCHIVED';
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectMemberResponse {
  user_id: string;
  project_id: string;
  role: 'OWNER' | 'MANAGER' | 'DEVELOPER' | 'RESEARCHER' | 'REVIEWER';
  name: string;
  email: string;
  created_at: string;
}

export interface RequirementResponse {
  id: string;
  project_id: string;
  requirement_code: string;
  title: string;
  description: string;
  requirement_type: 'FUNCTIONAL' | 'NON_FUNCTIONAL' | 'CONSTRAINT';
  priority: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
  source: 'AI_GENERATED' | 'HUMAN_CREATED' | 'AI_REFINED' | 'HUMAN_REFINED';
  status: 'DRAFT' | 'IN_REVIEW' | 'APPROVED' | 'REJECTED';
  confidence: number | null;
  created_by: string | null;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface RequirementGenerationResponse {
  id: string;
  project_id: string;
  agent_type: string;
  agent_version: string;
  prompt_version: string;
  model_provider: string;
  model_name: string;
  status: 'RUNNING' | 'GENERATED' | 'FAILED';
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  input_payload: any;
  output_payload: any | null;
  error_code: string | null;
  error_message: string | null;
  created_by: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface RequirementAnalysisResponse {
  generation_id: string;
  status: 'GENERATED' | 'FAILED';
  agent_type: string;
  agent_version: string;
  prompt_version: string;
  model_provider: string;
  model_name: string;
  latency_ms: number;
  analysis: {
    actors: any[];
    functional_requirements: any[];
    non_functional_requirements: any[];
    constraints: any[];
    use_cases: any[];
    user_stories: any[];
    assumptions: string[];
    ambiguities: string[];
    risks: string[];
  };
}

export interface ProjectActorResponse {
  id: string;
  project_id: string;
  name: string;
  description: string;
  actor_type: 'HUMAN' | 'ORGANIZATION' | 'SYSTEM' | 'EXTERNAL_SERVICE';
  source: string;
  created_at: string;
  updated_at: string;
}

export interface UseCaseResponse {
  id: string;
  project_id: string;
  actor_id: string | null;
  use_case_code: string;
  title: string;
  description: string;
  priority: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
  source: string;
  created_at: string;
  updated_at: string;
  requirements: RequirementResponse[];
}

export interface AcceptanceCriterionResponse {
  id: string;
  user_story_id: string;
  criterion: string;
  order_index: number;
  created_at: string;
  updated_at: string;
}

export interface UserStoryResponse {
  id: string;
  project_id: string;
  requirement_id: string | null;
  story_code: string;
  title: string;
  story: string;
  priority: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
  status: string;
  created_at: string;
  updated_at: string;
  acceptance_criteria: AcceptanceCriterionResponse[];
}

export interface ArchitectureComponentResponse {
  id: string;
  architecture_id: string;
  component_code: string;
  name: string;
  component_type: string;
  description: string;
  responsibilities: string[];
  technology: string;
  source: string;
  created_at: string;
  updated_at: string;
  requirements: RequirementResponse[];
}

export interface ComponentRelationshipResponse {
  id: string;
  architecture_id: string;
  source_component_id: string;
  target_component_id: string;
  relationship_type: string;
  description: string;
  created_at: string;
  updated_at: string;
}

export interface ArchitectureDataEntityResponse {
  id: string;
  architecture_id: string;
  entity_code: string;
  name: string;
  description: string;
  attributes: Record<string, string>;
  source: string;
  created_at: string;
  updated_at: string;
  requirements: RequirementResponse[];
}

export interface ArchitectureApiResponse {
  id: string;
  architecture_id: string;
  api_code: string;
  name: string;
  method: string;
  path: string;
  description: string;
  request_schema: any | null;
  response_schema: any | null;
  authentication_required: boolean;
  source: string;
  created_at: string;
  updated_at: string;
  requirements: RequirementResponse[];
}

export interface ArchitectureDecisionResponse {
  id: string;
  architecture_id: string;
  decision_code: string;
  title: string;
  context: string;
  decision: string;
  rationale: string;
  alternatives: string;
  consequences: string;
  source: string;
  created_at: string;
  updated_at: string;
  requirements: RequirementResponse[];
}

export interface ArchitectureResponse {
  id: string;
  project_id: string;
  version: number;
  title: string;
  description: string;
  architecture_style: string;
  status: 'DRAFT' | 'APPROVED' | 'REJECTED';
  source: string;
  created_by: string | null;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
  components: ArchitectureComponentResponse[];
  component_relationships: ComponentRelationshipResponse[];
  data_entities: ArchitectureDataEntityResponse[];
  apis: ArchitectureApiResponse[];
  decisions: ArchitectureDecisionResponse[];
}

export interface ArchitectureGenerationResponse {
  id: string;
  project_id: string;
  architecture_id: string | null;
  agent_type: string;
  agent_version: string;
  prompt_version: string;
  input_payload: any;
  approved_requirement_snapshot: any[];
  output_payload: any | null;
  model_provider: string;
  model_name: string;
  status: 'RUNNING' | 'GENERATED' | 'FAILED';
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  created_by: string | null;
  created_at: string;
  completed_at: string | null;
  error_code: string | null;
  error_message: string | null;
}

export interface ArchitectureAnalysisResponse {
  generation_id: string;
  status: 'GENERATED' | 'FAILED';
  architecture_id: string | null;
  result: any;
}

export interface ArchitectureRefinementResponse {
  generation_id: string;
  status: 'GENERATED' | 'FAILED';
  architecture_id: string;
  version: number;
  architecture_status: 'DRAFT' | 'APPROVED' | 'REJECTED';
  source: string;
  coverage_percentage: number;
  result: any;
}

// =====================================================================
// Sprint 6.1 / 6.3 — Application Workspace contracts
//
// Only the fields the UI actually consumes are modelled. Fields such as
// workspace_root / physical paths / artifact content are NOT part of the
// backend contract and therefore do not exist as frontend expectations.
// =====================================================================

export interface ApplicationSummary {
  id: string;
  project_id: string;
  source_plan_id: string | null;
  template_id: string | null;
  technology_profile_id: string | null;
  name: string;
  description: string | null;
  status: string;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApplicationGenerationSummary {
  id: string;
  project_id: string;
  source_plan_id: string;
  source_plan_version: number;
  template_id: string;
  technology_profile_id: string;
  status: string;
  agent_type: string;
  agent_version: string;
  prompt_version: string;
  provider: string;
  model: string;
  started_at: string | null;
  completed_at: string | null;
  latency_ms: number | null;
  created_by: string | null;
  created_at: string;
  error_code: string | null;
}

export interface ApplicationGenerationAudit {
  id: string;
  project_id: string;
  source_plan_id: string;
  source_plan_version: number;
  template_id: string;
  technology_profile_id: string;
  status: string;
  agent_type: string;
  agent_version: string;
  prompt_version: string;
  provider: string;
  model: string;
  user_request: string;
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  error_code: string | null;
  error_message: string | null;
  created_by: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface ApplicationModule {
  id: string;
  application_id: string;
  module_code: string;
  name: string;
  description: string | null;
  module_type: string | null;
  source_task_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApplicationArtifact {
  id: string;
  application_id: string;
  generation_id: string | null;
  module_id: string | null;
  source_task_id: string | null;
  artifact_path: string;
  artifact_type: string | null;
  size: number | null;
  sha256: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface GenerationSpecificationSummary {
  schema_version: string;
  application_name: string | null;
  application_code: string | null;
  module_count: number;
  artifact_count: number;
  external_dependency_count: number;
  has_traceability: boolean;
}

export interface ApplicationGenerationDetail {
  application: ApplicationSummary;
  generation: ApplicationGenerationAudit;
  specification_summary: GenerationSpecificationSummary | null;
  modules: ApplicationModule[];
  artifacts: ApplicationArtifact[];
}

export interface GenerationRequest {
  source_plan_id: string;
  template_id: string;
  technology_profile_id: string;
  user_request: string;
}

export interface GenerateApplicationResponse {
  application: ApplicationSummary;
  generation: ApplicationGenerationAudit;
  specification_summary: GenerationSpecificationSummary | null;
  modules: ApplicationModule[];
  artifacts: ApplicationArtifact[];
  evaluation: { success: boolean } | null;
}

// Sprint 6.5 — bounded, read-only artifact text inspection. Only the logical
// relative path and the served payload metadata (size / sha256) are exposed;
// physical server placement is never part of the contract.
export interface ApplicationArtifactContent {
  id: string;
  application_id: string;
  generation_id: string | null;
  module_id: string | null;
  artifact_path: string;
  artifact_type: string | null;
  size: number;
  sha256: string;
  content: string;
}

// =====================================================================
// Sprint 7 — Project Planning Workspace contracts.
//
// Mirrors the backend ProjectPlanResponse / ProjectPlanSummary /
// PlanStatusTransitionResponse / PlanGenerationRequest schemas. Only the
// fields the UI consumes are modelled. UUIDs and datetimes travel as
// strings. Plan generation audit records (PlanGenerationResponse) have no
// HTTP list endpoint, so no list type is modelled here.
// =====================================================================

export interface RequirementRef {
  id: string;
  requirement_code: string;
}

export interface ComponentRef {
  id: string;
  component_code: string;
  name: string;
}

export interface ApiRef {
  id: string;
  api_code: string;
  name: string;
}

export interface DataEntityRef {
  id: string;
  entity_code: string;
  name: string;
}

export interface PlanTaskResponse {
  id: string;
  plan_id: string;
  epic_id: string | null;
  parent_task_id: string | null;
  task_code: string;
  title: string;
  description: string;
  task_type: string;
  priority: string;
  status: string;
  estimated_effort: number;
  effort_unit: string;
  order_index: number;
  source: string;
  created_at: string;
  updated_at: string;
  requirements: RequirementRef[];
  components: ComponentRef[];
  apis: ApiRef[];
  data_entities: DataEntityRef[];
}

export interface PlanDependencyResponse {
  id: string;
  plan_id: string;
  predecessor_task_id: string;
  successor_task_id: string;
  dependency_type: string;
  description: string;
  created_at: string;
}

export interface PlanEpicResponse {
  id: string;
  plan_id: string;
  milestone_id: string | null;
  epic_code: string;
  name: string;
  description: string;
  priority: string;
  order_index: number;
  source: string;
  created_at: string;
  updated_at: string;
  requirements: RequirementRef[];
  tasks: PlanTaskResponse[];
}

export interface PlanMilestoneResponse {
  id: string;
  plan_id: string;
  milestone_code: string;
  name: string;
  description: string;
  order_index: number;
  target_description: string;
  source: string;
  created_at: string;
  updated_at: string;
  requirements: RequirementRef[];
  epics: PlanEpicResponse[];
}

export type PlanStatus = 'DRAFT' | 'IN_REVIEW' | 'APPROVED' | 'REJECTED';

export interface ProjectPlanResponse {
  id: string;
  project_id: string;
  version: number;
  title: string;
  description: string;
  status: PlanStatus;
  source: string;
  source_architecture_id: string;
  source_architecture_version: number;
  created_by: string | null;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
  milestones: PlanMilestoneResponse[];
  dependencies: PlanDependencyResponse[];
}

export interface ProjectPlanSummary {
  id: string;
  project_id: string;
  version: number;
  title: string;
  status: PlanStatus;
  source: string;
  created_at: string;
  updated_at: string;
}

export interface PlanStatusTransitionResponse {
  id: string;
  project_id: string;
  version: number;
  title: string;
  status: PlanStatus;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PlanGenerationRequest {
  project_id: string;
  user_request: string;
}

// ApiError carries the HTTP status so callers can map failures to
// user-safe messages without leaking backend internals.
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string, fallback: string) {
    super(detail && status < 500 ? detail : fallback);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

// Public routes render without authentication. A 401 must not bounce a
// visitor away from these routes; only protected routes redirect to login.
const PUBLIC_ROUTE_PATHS = ['/', '/login', '/register'];

export function shouldRedirectToLogin(pathname: string): boolean {
  const normalized =
    pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname;
  return !PUBLIC_ROUTE_PATHS.includes(normalized);
}

// Helper to make authenticated requests
async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem('token');
  const headers = new Headers(options.headers || {});

  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  if (!(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (response.status === 401) {
    localStorage.removeItem('token');
    // Only redirect from protected routes. Public routes such as the landing
    // page stay put so first-time visitors are never forced to sign in.
    if (shouldRedirectToLogin(window.location.pathname)) {
      window.location.href = '/login';
    }
    throw new ApiError(401, 'Unauthorized', 'Your session has expired. Please sign in again.');
  }

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    const detail = typeof errorData.detail === 'string' ? errorData.detail : '';
    throw new ApiError(
      response.status,
      detail,
      `Request failed with status ${response.status}`,
    );
  }

  if (response.status === 240 || response.status === 204) {
    return {} as T;
  }

  return response.json();
}

export const apiService = {
  // --- Health Checks ---
  async getHealth(): Promise<HealthResponse> {
    const response = await fetch(`${API_BASE_URL}/api/v1/health`);
    if (!response.ok) {
      throw new Error(`Liveness health check failed: ${response.status}`);
    }
    return response.json();
  },

  async getReady(): Promise<ReadyResponse> {
    const response = await fetch(`${API_BASE_URL}/api/v1/health/ready`);
    if (!response.ok) {
      throw new Error(`Readiness check failed: ${response.status}`);
    }
    return response.json();
  },

  // --- Authentication ---
  async register(name: string, email: string, password: string): Promise<UserResponse> {
    return request<UserResponse>('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify({ name, email, password }),
    });
  },

  async login(email: string, password: string): Promise<TokenResponse> {
    const resp = await request<TokenResponse>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
    localStorage.setItem('token', resp.access_token);
    return resp;
  },

  async getMe(): Promise<UserResponse> {
    return request<UserResponse>('/api/v1/auth/me');
  },

  logout(): void {
    localStorage.removeItem('token');
    window.location.href = '/';
  },

  isAuthenticated(): boolean {
    return !!localStorage.getItem('token');
  },

  // --- Organizations ---
  async listOrganizations(): Promise<OrganizationResponse[]> {
    return request<OrganizationResponse[]>('/api/v1/organizations');
  },

  async getOrganization(orgId: string): Promise<OrganizationResponse> {
    return request<OrganizationResponse>(`/api/v1/organizations/${orgId}`);
  },

  async createOrganization(name: string, description?: string): Promise<OrganizationResponse> {
    return request<OrganizationResponse>('/api/v1/organizations', {
      method: 'POST',
      body: JSON.stringify({ name, description }),
    });
  },

  async updateOrganization(orgId: string, name?: string, description?: string): Promise<OrganizationResponse> {
    return request<OrganizationResponse>(`/api/v1/organizations/${orgId}`, {
      method: 'PATCH',
      body: JSON.stringify({ name, description }),
    });
  },

  async listOrganizationMembers(orgId: string): Promise<OrganizationMemberResponse[]> {
    return request<OrganizationMemberResponse[]>(`/api/v1/organizations/${orgId}/members`);
  },

  async addOrganizationMember(orgId: string, userId: string, role: string): Promise<OrganizationMemberResponse> {
    return request<OrganizationMemberResponse>(`/api/v1/organizations/${orgId}/members`, {
      method: 'POST',
      body: JSON.stringify({ user_id: userId, role }),
    });
  },

  async updateOrganizationMember(orgId: string, userId: string, role: string): Promise<OrganizationMemberResponse> {
    return request<OrganizationMemberResponse>(`/api/v1/organizations/${orgId}/members/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    });
  },

  async removeOrganizationMember(orgId: string, userId: string): Promise<void> {
    return request<void>(`/api/v1/organizations/${orgId}/members/${userId}`, {
      method: 'DELETE',
    });
  },

  // --- Projects ---
  async listProjects(orgId?: string): Promise<ProjectResponse[]> {
    const url = orgId ? `/api/v1/projects?organization_id=${orgId}` : '/api/v1/projects';
    return request<ProjectResponse[]>(url);
  },

  async getProject(projectId: string): Promise<ProjectResponse> {
    return request<ProjectResponse>(`/api/v1/projects/${projectId}`);
  },

  async createProject(name: string, description: string | undefined, disasterType: string, orgId: string): Promise<ProjectResponse> {
    return request<ProjectResponse>('/api/v1/projects', {
      method: 'POST',
      body: JSON.stringify({
        name,
        description,
        disaster_type: disasterType,
        organization_id: orgId,
      }),
    });
  },

  async updateProject(projectId: string, name?: string, description?: string, disasterType?: string, status?: string): Promise<ProjectResponse> {
    return request<ProjectResponse>(`/api/v1/projects/${projectId}`, {
      method: 'PATCH',
      body: JSON.stringify({ name, description, disaster_type: disasterType, status }),
    });
  },

  async archiveProject(projectId: string): Promise<ProjectResponse> {
    return request<ProjectResponse>(`/api/v1/projects/${projectId}/archive`, {
      method: 'POST',
    });
  },

  async listProjectMembers(projectId: string): Promise<ProjectMemberResponse[]> {
    return request<ProjectMemberResponse[]>(`/api/v1/projects/${projectId}/members`);
  },

  async addProjectMember(projectId: string, userId: string, role: string): Promise<ProjectMemberResponse> {
    return request<ProjectMemberResponse>(`/api/v1/projects/${projectId}/members`, {
      method: 'POST',
      body: JSON.stringify({ user_id: userId, role }),
    });
  },

  async updateProjectMember(projectId: string, userId: string, role: string): Promise<ProjectMemberResponse> {
    return request<ProjectMemberResponse>(`/api/v1/projects/${projectId}/members/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    });
  },

  async removeProjectMember(projectId: string, userId: string): Promise<void> {
    return request<void>(`/api/v1/projects/${projectId}/members/${userId}`, {
      method: 'DELETE',
    });
  },

  // --- Requirements & AI Engineering ---
  async analyzeRequirements(projectId: string, description: string): Promise<RequirementAnalysisResponse> {
    return request<RequirementAnalysisResponse>(`/api/v1/projects/${projectId}/requirements/analyze`, {
      method: 'POST',
      body: JSON.stringify({ description }),
    });
  },

  async listGenerations(projectId: string): Promise<RequirementGenerationResponse[]> {
    return request<RequirementGenerationResponse[]>(`/api/v1/projects/${projectId}/requirements/generations`);
  },

  async getGeneration(projectId: string, genId: string): Promise<RequirementGenerationResponse> {
    return request<RequirementGenerationResponse>(`/api/v1/projects/${projectId}/requirements/generations/${genId}`);
  },

  async listRequirements(projectId: string, filters?: { type?: string; status?: string; priority?: string }): Promise<RequirementResponse[]> {
    let query = '';
    if (filters) {
      const parts = [];
      if (filters.type) parts.push(`requirement_type=${filters.type}`);
      if (filters.status) parts.push(`requirement_status=${filters.status}`);
      if (filters.priority) parts.push(`priority=${filters.priority}`);
      if (parts.length > 0) query = '?' + parts.join('&');
    }
    return request<RequirementResponse[]>(`/api/v1/projects/${projectId}/requirements${query}`);
  },

  async createRequirement(projectId: string, data: { requirement_code: string; title: string; description: string; requirement_type: string; priority: string }): Promise<RequirementResponse> {
    return request<RequirementResponse>(`/api/v1/projects/${projectId}/requirements`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async getRequirement(projectId: string, reqId: string): Promise<RequirementResponse> {
    return request<RequirementResponse>(`/api/v1/projects/${projectId}/requirements/${reqId}`);
  },

  async updateRequirement(projectId: string, reqId: string, data: { title?: string; description?: string; requirement_type?: string; priority?: string; status?: string }): Promise<RequirementResponse> {
    return request<RequirementResponse>(`/api/v1/projects/${projectId}/requirements/${reqId}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  async approveRequirement(projectId: string, reqId: string): Promise<RequirementResponse> {
    return request<RequirementResponse>(`/api/v1/projects/${projectId}/requirements/${reqId}/approve`, {
      method: 'POST',
    });
  },

  async rejectRequirement(projectId: string, reqId: string): Promise<RequirementResponse> {
    return request<RequirementResponse>(`/api/v1/projects/${projectId}/requirements/${reqId}/reject`, {
      method: 'POST',
    });
  },

  // --- Traceability metadata ---
  async listProjectActors(projectId: string): Promise<ProjectActorResponse[]> {
    return request<ProjectActorResponse[]>(`/api/v1/projects/${projectId}/requirements-metadata/actors`);
  },

  async listProjectUseCases(projectId: string): Promise<UseCaseResponse[]> {
    return request<UseCaseResponse[]>(`/api/v1/projects/${projectId}/requirements-metadata/use-cases`);
  },

  async listProjectUserStories(projectId: string): Promise<UserStoryResponse[]> {
    return request<UserStoryResponse[]>(`/api/v1/projects/${projectId}/requirements-metadata/user-stories`);
  },

  // --- Architectures ---
  async analyzeArchitecture(projectId: string, userRequest: string): Promise<ArchitectureAnalysisResponse> {
    return request<ArchitectureAnalysisResponse>(`/api/v1/projects/${projectId}/architectures/analyze`, {
      method: 'POST',
      body: JSON.stringify({ user_request: userRequest }),
    });
  },

  async refineArchitecture(projectId: string, baseArchitectureId: string, refinementInstruction: string): Promise<ArchitectureRefinementResponse> {
    return request<ArchitectureRefinementResponse>(`/api/v1/projects/${projectId}/architectures/refine`, {
      method: 'POST',
      body: JSON.stringify({
        base_architecture_id: baseArchitectureId,
        refinement_instruction: refinementInstruction,
      }),
    });
  },

  async listArchitectureGenerations(projectId: string): Promise<ArchitectureGenerationResponse[]> {
    return request<ArchitectureGenerationResponse[]>(`/api/v1/projects/${projectId}/architectures/generations`);
  },

  async getArchitectureGeneration(projectId: string, genId: string): Promise<ArchitectureGenerationResponse> {
    return request<ArchitectureGenerationResponse>(`/api/v1/projects/${projectId}/architectures/generations/${genId}`);
  },

  async listArchitectures(projectId: string): Promise<ArchitectureResponse[]> {
    return request<ArchitectureResponse[]>(`/api/v1/projects/${projectId}/architectures`);
  },

  async getArchitecture(projectId: string, archId: string): Promise<ArchitectureResponse> {
    return request<ArchitectureResponse>(`/api/v1/projects/${projectId}/architectures/${archId}`);
  },

  async updateArchitectureComponent(
    projectId: string,
    archId: string,
    compId: string,
    data: { name?: string; component_type?: string; description?: string; responsibilities?: string[]; technology?: string }
  ): Promise<ArchitectureComponentResponse> {
    return request<ArchitectureComponentResponse>(`/api/v1/projects/${projectId}/architectures/${archId}/components/${compId}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  async approveArchitecture(projectId: string, archId: string): Promise<ArchitectureResponse> {
    return request<ArchitectureResponse>(`/api/v1/projects/${projectId}/architectures/${archId}/approve`, {
      method: 'POST',
    });
  },

  async rejectArchitecture(projectId: string, archId: string, reason?: string): Promise<ArchitectureResponse> {
    const url = reason ? `/api/v1/projects/${projectId}/architectures/${archId}/reject?rejection_reason=${encodeURIComponent(reason)}` : `/api/v1/projects/${projectId}/architectures/${archId}/reject`;
    return request<ArchitectureResponse>(url, {
      method: 'POST',
    });
  },

  async getArchitectureCoverage(projectId: string, archId: string): Promise<{ coverage_percentage: number }> {
    return request<{ coverage_percentage: number }>(`/api/v1/projects/${projectId}/architectures/${archId}/coverage`);
  },

  // --- Application Workspace (Sprint 6.4) ---
  async listApplications(projectId: string): Promise<ApplicationSummary[]> {
    return request<ApplicationSummary[]>(`/api/v1/projects/${projectId}/applications`);
  },

  async getApplication(projectId: string, applicationId: string): Promise<ApplicationSummary> {
    return request<ApplicationSummary>(`/api/v1/projects/${projectId}/applications/${applicationId}`);
  },

  async listApplicationGenerations(projectId: string, applicationId: string): Promise<ApplicationGenerationSummary[]> {
    return request<ApplicationGenerationSummary[]>(
      `/api/v1/projects/${projectId}/applications/${applicationId}/generations`,
    );
  },

  async getApplicationGeneration(projectId: string, applicationId: string, generationId: string): Promise<ApplicationGenerationDetail> {
    return request<ApplicationGenerationDetail>(
      `/api/v1/projects/${projectId}/applications/${applicationId}/generations/${generationId}`,
    );
  },

  async getArtifactContent(
    projectId: string,
    applicationId: string,
    generationId: string,
    artifactId: string,
  ): Promise<ApplicationArtifactContent> {
    return request<ApplicationArtifactContent>(
      `/api/v1/projects/${projectId}/applications/${applicationId}/generations/${generationId}/artifacts/${artifactId}/content`,
    );
  },

  async generateApplication(projectId: string, requestBody: GenerationRequest): Promise<GenerateApplicationResponse> {
    return request<GenerateApplicationResponse>(`/api/v1/projects/${projectId}/applications/generate`, {
      method: 'POST',
      body: JSON.stringify(requestBody),
    });
  },

  // --- Project Planning (Sprint 7) ---
  async generatePlan(projectId: string, userRequest: string): Promise<ProjectPlanResponse> {
    const body: PlanGenerationRequest = { project_id: projectId, user_request: userRequest };
    return request<ProjectPlanResponse>(`/api/v1/projects/${projectId}/plans/generate`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },

  async listPlans(projectId: string): Promise<ProjectPlanSummary[]> {
    return request<ProjectPlanSummary[]>(`/api/v1/projects/${projectId}/plans`);
  },

  async getLatestPlan(projectId: string): Promise<ProjectPlanResponse> {
    return request<ProjectPlanResponse>(`/api/v1/projects/${projectId}/plans/latest`);
  },

  async getPlanByVersion(projectId: string, version: number): Promise<ProjectPlanResponse> {
    return request<ProjectPlanResponse>(`/api/v1/projects/${projectId}/plans/versions/${version}`);
  },

  async getPlan(projectId: string, planId: string): Promise<ProjectPlanResponse> {
    return request<ProjectPlanResponse>(`/api/v1/projects/${projectId}/plans/${planId}`);
  },

  async submitPlanForReview(projectId: string, planId: string): Promise<PlanStatusTransitionResponse> {
    return request<PlanStatusTransitionResponse>(`/api/v1/projects/${projectId}/plans/${planId}/review`, {
      method: 'POST',
    });
  },

  async approvePlan(projectId: string, planId: string): Promise<PlanStatusTransitionResponse> {
    return request<PlanStatusTransitionResponse>(`/api/v1/projects/${projectId}/plans/${planId}/approve`, {
      method: 'POST',
    });
  },

  async rejectPlan(projectId: string, planId: string): Promise<PlanStatusTransitionResponse> {
    return request<PlanStatusTransitionResponse>(`/api/v1/projects/${projectId}/plans/${planId}/reject`, {
      method: 'POST',
    });
  },
};
