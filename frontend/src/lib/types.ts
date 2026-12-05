export type Role = "owner" | "administrator" | "manager" | "member";

export interface User {
  id: string;
  email: string;
  full_name: string;
  phone: string;
  job_title: string;
  avatar_color: string;
  onboarding_complete: boolean;
  created_at: string;
}

export interface Business {
  id: string;
  name: string;
  slug: string;
  website: string;
  email: string;
  phone: string;
  country: string;
  state: string;
  city: string;
  registration_number: string;
  gstin: string;
  industry: string;
  category: string;
  company_size: string;
  year_established: number | null;
  description: string;
  certifications: string[];
  licenses: string[];
  service_regions: string[];
  manufacturing_capacity: string;
  years_experience: number | null;
  previous_projects: { name?: string; client?: string; year?: number }[];
  available_documents: string[];
  growth_objectives: string[];
  onboarding_step: number;
  onboarding_complete: boolean;
  is_demo: boolean;
  plan: string;
  created_at: string;
}

export interface Session {
  user: User;
  business: Business | null;
  role: Role | null;
  access_token?: string;
}

export interface WorkspaceEntry {
  business: Business;
  role: Role;
}

export interface BusinessProfileResponse {
  business: Business;
  role: Role;
  products: CatalogItem[];
  services: CatalogItem[];
  certifications: { id: string; name: string; issuer: string; valid_until: string }[];
  documents: { id: string; name: string; kind: string; size_kb: number }[];
}

export interface CatalogItem {
  id: string;
  name: string;
  description: string;
  category: string;
  target_industry: string;
  keywords: string[];
}

export interface Requirement {
  id: string;
  label: string;
  value: string;
  kind: string;
  mandatory: boolean;
  category: string;
}

export interface MatchDimension {
  key: string;
  label: string;
  score: number;
  weight: number;
  note: string;
}

export interface MatchCheck {
  requirement_id: string;
  label: string;
  requirement: string;
  kind: string;
  mandatory: boolean;
  state: "matched" | "not_matched" | "needs_verification" | "unknown";
  evidence: string;
}

export interface MatchResult {
  id?: string;
  overall: number;
  product_score?: number;
  location_score?: number;
  eligibility_score?: number;
  capability_score?: number;
  deadline_score?: number;
  eligibility: EligibilityState;
  explanation: string;
  matched_requirements?: string[];
  failed_requirements?: string[];
  missing_documents?: string[];
  missing_information: string[];
  recommendations: string[];
  recommended_next_action?: string;
  dimensions: MatchDimension[];
  checks?: MatchCheck[];
  engine: string;
  scored_at?: string;
}

export type EligibilityState = "matched" | "not_matched" | "needs_verification" | "unknown";

export interface Opportunity {
  id: string;
  title: string;
  organization: string;
  reference_number?: string;
  category: string;
  industry: string;
  location: string;
  description: string;
  scope_of_work: string;
  contact_details?: string;
  submission_details?: string;
  deadline: string | null;
  published_at: string | null;
  budget_min: number | null;
  budget_max: number | null;
  currency: string;
  status: string;
  match_score: number;
  eligibility: EligibilityState;
  source_name: string;
  source_url: string;
  last_verified_at: string | null;
  is_demo: boolean;
  archived: boolean;
  created_at: string;
  requirements?: Requirement[];
}

export interface OpportunityDetail extends Opportunity {
  match: MatchResult | null;
  evidence: EvidenceRecord[];
  sources: { id: string; provider: string; url: string; title: string; published_at: string; retrieved_at: string }[];
  proposals: Proposal[];
  activity: { id: string; action: string; at: string; actor: string }[];
}

export interface EvidenceHistoryEntry {
  at: string;
  actor: string;
  from_status?: string;
  to_status?: string;
  from_value?: string;
  to_value?: string;
  note?: string;
}

export interface EvidenceRecord {
  id: string;
  field: string;
  value: string;
  source_url: string;
  quote: string;
  retrieved_at: string;
  last_checked_at?: string;
  status: string;
  provider: string;
  confidence?: number | null;
  is_ai_interpreted?: boolean;
  history?: EvidenceHistoryEntry[];
  opportunity_id: string | null;
  company_id: string | null;
}

export interface Lead {
  id: string;
  name: string;
  company_name: string;
  company_id: string | null;
  job_title: string;
  email: string;
  phone: string;
  website: string;
  industry: string;
  location: string;
  source: string;
  score: number;
  stage: string;
  estimated_value: number | null;
  currency: string;
  owner_name: string;
  notes: string;
  last_interaction_at: string | null;
  next_follow_up_at: string | null;
  is_demo: boolean;
  created_at: string;
}

export interface LeadDetail extends Lead {
  company: {
    id: string;
    name: string;
    industry: string;
    website: string;
    hq: string;
    size: string;
    description: string;
    signals: { label: string; value: string; source?: string }[];
  } | null;
  interactions: { id: string; kind: string; summary: string; author_name: string; created_at: string }[];
  tasks: Task[];
  proposals: Proposal[];
  activity?: { id: string; action: string; actor: string; at: string; meta?: Record<string, unknown> }[];
}

export interface CompanyIntelligenceReport {
  fit_score?: number;
  summary?: string;
  matched_terms?: string[];
  industry_match?: boolean;
  region_match?: boolean;
  data_gaps?: string[];
  generated_at?: string;
}

export interface Company {
  id: string;
  name: string;
  industry: string;
  website: string;
  hq: string;
  size: string;
  description: string;
  signals: { label: string; value: string; source?: string }[];
  research_sources: { label: string; url: string; retrieved_at?: string }[];
  source: string;
  source_url: string;
  data_confidence: string;
  last_enriched_at: string | null;
  fit_score?: number | null;
  intelligence_report?: CompanyIntelligenceReport;
  is_demo: boolean;
  created_at: string;
}

export interface CompanyDetail extends Company {
  leads: Lead[];
  opportunities: Opportunity[];
  evidence?: EvidenceRecord[];
  crustdata_connected: boolean;
}

export interface ProposalSection {
  key: string;
  title: string;
  content: string;
  placeholder: boolean;
}

export interface Proposal {
  id: string;
  title: string;
  opportunity_id: string | null;
  lead_id: string | null;
  company_id: string | null;
  status: string;
  value: number | null;
  currency: string;
  version: number;
  generated_by: string;
  created_by_name: string;
  approved_by_name: string;
  submitted_at: string | null;
  placeholders: string[];
  section_count: number;
  updated_at: string;
  created_at: string;
  sections?: ProposalSection[];
}

export interface ProposalDetail extends Proposal {
  versions: { id: string; version: number; note: string; author_name: string; created_at: string; section_count: number; sections?: ProposalSection[] }[];
  opportunity: { id: string; title: string; organization: string; deadline: string } | null;
  lead: { id: string; name: string; company_name: string } | null;
}

export interface Agent {
  id: string;
  key: string;
  name: string;
  description: string;
  status: string;
  provider: string;
  current_task: string;
  last_run_at: string | null;
  total_runs: number;
  success_rate: number | null;
  avg_duration_ms: number | null;
  last_status: string | null;
}

export interface AgentStep {
  name: string;
  status: string;
  detail: string;
  at: string;
  elapsed_ms?: number;
}

export interface AgentRun {
  id: string;
  agent_id: string;
  agent_key: string;
  request: string;
  input: Record<string, unknown>;
  steps: AgentStep[];
  output: Record<string, unknown>;
  evidence: { type?: string; url?: string; title?: string }[];
  status: string;
  error: string;
  duration_ms: number;
  created_at: string;
}

export interface Workflow {
  id: string;
  name: string;
  description: string;
  trigger: string;
  conditions: { field?: string; operator?: string; value?: string }[];
  actions: Record<string, unknown>[];
  schedule: string;
  timezone: string;
  status: string;
  executor: string;
  requires_review?: boolean;
  assignee_name?: string;
  next_run_at?: string | null;
  last_run_at: string | null;
  run_count: number;
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  job_id?: string | null;
  workflow_name?: string;
  trigger: string;
  status: string;
  duration_ms: number;
  error: string;
  result_summary?: string;
  log: { name: string; status: string; detail: string; at: string }[];
  executor: string;
  execution_id?: string;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
}

export interface AutomationJob {
  id: string;
  workflow_id: string | null;
  name: string;
  job_type: string;
  payload: Record<string, unknown>;
  status: string;
  priority: number;
  attempts: number;
  max_attempts: number;
  last_error: string;
  current_step: string;
  idempotency_key: string;
  locked_by: string;
  result: Record<string, unknown>;
  scheduled_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  locked_until: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalRequest {
  id: string;
  action_type: string;
  title: string;
  reason: string;
  related_entity_type: string;
  related_entity_id: string | null;
  proposed_payload: Record<string, unknown>;
  payload_hash: string;
  evidence_links: { label?: string; url?: string }[];
  risks: string[];
  status: string;
  requested_by: string;
  reviewed_by: string;
  review_comment: string;
  requested_at: string | null;
  reviewed_at: string | null;
  executed_at: string | null;
  expires_at: string | null;
}

export interface AutomationSummary {
  active_workflows: number;
  total_workflows: number;
  queued_jobs: number;
  running_jobs: number;
  completed_jobs: number;
  failed_jobs: number;
  pending_approvals: number;
  next_scheduled_run: string | null;
}

export interface Task {
  id: string;
  title: string;
  description: string;
  priority: string;
  due_date: string | null;
  status: string;
  kind: string;
  lead_id: string | null;
  opportunity_id: string | null;
  proposal_id: string | null;
  assignee_name: string;
  completed_at: string | null;
  created_at: string;
}

export interface Notification {
  id: string;
  title: string;
  body: string;
  kind: string;
  read: boolean;
  link: string;
  created_at: string;
}

export interface IntegrationField {
  key: string;
  label: string;
  secret: boolean;
  placeholder: string;
  env: string | null;
  value: string;
  masked: string;
  satisfied: boolean;
}

export interface Integration {
  provider: string;
  name: string;
  description: string;
  category: string;
  docs_url: string;
  status: string;
  configured?: boolean;
  connected: boolean;
  env_configured: boolean;
  fields: IntegrationField[];
  config: Record<string, unknown>;
  last_success_at: string;
  last_tested_at: string;
  last_error: string;
  last_response?: string;
  last_execution_id?: string;
}

export interface DiscoveryStage {
  key: string;
  label: string;
  status: string;
  detail: string;
}

export interface DiscoveryJob {
  id: string;
  mode: string;
  status: string;
  stage: string;
  progress: number;
  stages: DiscoveryStage[];
  results_count: number;
  result_ids?: string[];
  error: string;
  source_mode: string;
  params: Record<string, unknown>;
  created_at: string;
  completed_at: string | null;
}

export interface SavedSearch {
  id: string;
  name: string;
  mode: "procurement" | "b2b";
  dataset: "live" | "sample";
  params: Record<string, string>;
  created_at: string;
}

export interface DashboardData {
  greeting_name: string;
  business: { id: string; name: string; is_demo: boolean; plan: string };
  kpis: {
    total_opportunities: number;
    qualified_opportunities: number;
    needs_verification?: number;
    active_leads: number;
    proposals_created: number;
    proposals_in_progress?: number;
    pending_follow_ups: number;
    approaching_deadlines?: number;
    trends: { opportunities: number | null; leads: number | null; proposals: number | null };
  };
  pipeline: { stage: string; key: string; count: number }[];
  recent_opportunities: Opportunity[];
  lead_pipeline: { stage: string; key: string; count: number }[];
  agents: {
    id: string;
    name: string;
    key: string;
    status: string;
    current_task: string;
    last_run_at: string | null;
    last_result: string | null;
    recent_runs: number;
  }[];
  deadlines: { type: string; title: string; date: string; href: string }[];
  activity: { kind: string; title: string; at: string; actor: string }[];
  insights: string[];
  analytics: AnalyticsData;
  integration_health?: {
    provider: string;
    name: string;
    status: string;
    connected: boolean;
    configured: boolean;
    last_tested_at: string;
    last_error: string;
  }[];
  onboarding_complete: boolean;
}

export interface AnalyticsData {
  range_days: number;
  totals: {
    opportunities: number;
    discovered_in_range: number;
    qualified: number;
    needs_verification?: number;
    approaching_deadlines?: number;
    qualified_percentage: number;
    leads: number;
    proposals: number;
    proposals_in_progress?: number;
    lead_to_proposal_rate?: number;
    won_business_value: number | null;
    conversion_rate: number;
    follow_up_completion: number | null;
    avg_response_hours: number | null;
  };
  lead_funnel: { stage: string; count: number }[];
  opportunity_categories: { name: string; value: number }[];
  lead_sources: { name: string; value: number }[];
  proposal_pipeline: { status: string; count: number }[];
  proposal_success_rate: number | null;
  discovery_trend: { week: string; discovered: number; qualified: number }[];
  agent_performance: { agent: string; runs: number; success_rate: number | null; avg_duration_ms: number | null }[];
}

export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface SearchGroup {
  label: string;
  items: { id: string; title: string; subtitle: string; href: string }[];
}
