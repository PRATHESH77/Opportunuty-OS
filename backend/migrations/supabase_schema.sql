-- OpportunityOS PostgreSQL Schema for Supabase (generated from Alembic migrations)
-- Run once in Supabase SQL Editor on an empty public schema.

BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> f9db93cd08be

CREATE TABLE agent_runs (
    business_id VARCHAR(36) NOT NULL, 
    agent_id VARCHAR(36) NOT NULL, 
    agent_key VARCHAR(60), 
    request TEXT, 
    input JSON, 
    steps JSON, 
    output JSON, 
    evidence JSON, 
    status VARCHAR(30), 
    error TEXT, 
    duration_ms INTEGER, 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_agent_runs_agent_id ON agent_runs (agent_id);

CREATE INDEX ix_agent_runs_business_id ON agent_runs (business_id);

CREATE INDEX ix_agent_runs_created_at ON agent_runs (created_at);

CREATE INDEX ix_agent_runs_status ON agent_runs (status);

CREATE TABLE agents (
    key VARCHAR(60) NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    description TEXT, 
    status VARCHAR(30), 
    provider VARCHAR(60), 
    current_task VARCHAR(255), 
    last_run_at TIMESTAMP WITHOUT TIME ZONE, 
    total_runs INTEGER, 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_agents_business_id ON agents (business_id);

CREATE INDEX ix_agents_created_at ON agents (created_at);

CREATE INDEX ix_agents_key ON agents (key);

CREATE TABLE audit_logs (
    business_id VARCHAR(36), 
    user_id VARCHAR(36), 
    actor_name VARCHAR(160), 
    action VARCHAR(120), 
    entity VARCHAR(80), 
    entity_id VARCHAR(36), 
    meta JSON, 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_audit_logs_business_id ON audit_logs (business_id);

CREATE INDEX ix_audit_logs_created_at ON audit_logs (created_at);

CREATE TABLE business_certifications (
    business_id VARCHAR(36) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    issuer VARCHAR(160), 
    valid_until VARCHAR(40), 
    document_url VARCHAR(500), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_business_certifications_business_id ON business_certifications (business_id);

CREATE INDEX ix_business_certifications_created_at ON business_certifications (created_at);

CREATE TABLE business_documents (
    business_id VARCHAR(36) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    kind VARCHAR(60), 
    file_url VARCHAR(500), 
    size_kb INTEGER, 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_business_documents_business_id ON business_documents (business_id);

CREATE INDEX ix_business_documents_created_at ON business_documents (created_at);

CREATE TABLE business_products (
    business_id VARCHAR(36) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    description TEXT, 
    category VARCHAR(120), 
    target_industry VARCHAR(120), 
    keywords JSON, 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_business_products_business_id ON business_products (business_id);

CREATE INDEX ix_business_products_created_at ON business_products (created_at);

CREATE TABLE business_services (
    business_id VARCHAR(36) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    description TEXT, 
    category VARCHAR(120), 
    target_industry VARCHAR(120), 
    keywords JSON, 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_business_services_business_id ON business_services (business_id);

CREATE INDEX ix_business_services_created_at ON business_services (created_at);

CREATE TABLE businesses (
    name VARCHAR(200) NOT NULL, 
    slug VARCHAR(220) NOT NULL, 
    website VARCHAR(255), 
    email VARCHAR(255), 
    phone VARCHAR(40), 
    country VARCHAR(80), 
    state VARCHAR(80), 
    city VARCHAR(80), 
    registration_number VARCHAR(120), 
    gstin VARCHAR(40), 
    industry VARCHAR(120), 
    category VARCHAR(120), 
    company_size VARCHAR(40), 
    year_established INTEGER, 
    description TEXT, 
    certifications JSON, 
    licenses JSON, 
    service_regions JSON, 
    manufacturing_capacity VARCHAR(255), 
    years_experience INTEGER, 
    previous_projects JSON, 
    available_documents JSON, 
    growth_objectives JSON, 
    onboarding_step INTEGER, 
    onboarding_complete BOOLEAN NOT NULL, 
    is_demo BOOLEAN NOT NULL, 
    plan VARCHAR(40), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_businesses_created_at ON businesses (created_at);

CREATE UNIQUE INDEX ix_businesses_slug ON businesses (slug);

CREATE TABLE companies (
    name VARCHAR(200) NOT NULL, 
    industry VARCHAR(120), 
    website VARCHAR(255), 
    hq VARCHAR(160), 
    size VARCHAR(60), 
    description TEXT, 
    signals JSON, 
    research_sources JSON, 
    source VARCHAR(80), 
    source_url VARCHAR(500), 
    data_confidence VARCHAR(30), 
    last_enriched_at VARCHAR(40), 
    fit_score INTEGER, 
    intelligence_report JSON, 
    is_demo VARCHAR(10), 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_companies_business_id ON companies (business_id);

CREATE INDEX ix_companies_created_at ON companies (created_at);

CREATE INDEX ix_companies_name ON companies (name);

CREATE TABLE discovery_jobs (
    business_id VARCHAR(36) NOT NULL, 
    mode VARCHAR(40), 
    params JSON, 
    status VARCHAR(30), 
    stage VARCHAR(80), 
    progress INTEGER, 
    stages JSON, 
    results_count INTEGER, 
    result_ids JSON, 
    error TEXT, 
    source_mode VARCHAR(40), 
    completed_at VARCHAR(40), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_discovery_jobs_business_id ON discovery_jobs (business_id);

CREATE INDEX ix_discovery_jobs_created_at ON discovery_jobs (created_at);

CREATE TABLE evidence_records (
    business_id VARCHAR(36) NOT NULL, 
    opportunity_id VARCHAR(36), 
    company_id VARCHAR(36), 
    field VARCHAR(120), 
    value TEXT, 
    source_url VARCHAR(700), 
    quote TEXT, 
    retrieved_at VARCHAR(40), 
    last_checked_at VARCHAR(40), 
    status VARCHAR(30), 
    provider VARCHAR(60), 
    confidence FLOAT, 
    is_ai_interpreted BOOLEAN, 
    history JSON, 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_evidence_records_business_id ON evidence_records (business_id);

CREATE INDEX ix_evidence_records_company_id ON evidence_records (company_id);

CREATE INDEX ix_evidence_records_created_at ON evidence_records (created_at);

CREATE INDEX ix_evidence_records_opportunity_id ON evidence_records (opportunity_id);

CREATE TABLE integrations (
    provider VARCHAR(60) NOT NULL, 
    status VARCHAR(30), 
    credentials TEXT, 
    config JSON, 
    last_success_at VARCHAR(40), 
    last_error TEXT, 
    last_tested_at VARCHAR(40), 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_integrations_business_id ON integrations (business_id);

CREATE INDEX ix_integrations_created_at ON integrations (created_at);

CREATE INDEX ix_integrations_provider ON integrations (provider);

CREATE TABLE leads (
    name VARCHAR(160) NOT NULL, 
    company_name VARCHAR(200), 
    company_id VARCHAR(36), 
    job_title VARCHAR(160), 
    email VARCHAR(255), 
    phone VARCHAR(40), 
    website VARCHAR(255), 
    industry VARCHAR(120), 
    location VARCHAR(160), 
    source VARCHAR(80), 
    score INTEGER, 
    stage VARCHAR(40), 
    estimated_value FLOAT, 
    currency VARCHAR(8), 
    owner_id VARCHAR(36), 
    owner_name VARCHAR(160), 
    notes TEXT, 
    last_interaction_at VARCHAR(40), 
    next_follow_up_at VARCHAR(40), 
    is_demo VARCHAR(10), 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_leads_business_id ON leads (business_id);

CREATE INDEX ix_leads_company_id ON leads (company_id);

CREATE INDEX ix_leads_created_at ON leads (created_at);

CREATE INDEX ix_leads_name ON leads (name);

CREATE INDEX ix_leads_stage ON leads (stage);

CREATE TABLE notifications (
    business_id VARCHAR(36) NOT NULL, 
    user_id VARCHAR(36), 
    title VARCHAR(200), 
    body TEXT, 
    kind VARCHAR(40), 
    read BOOLEAN NOT NULL, 
    link VARCHAR(300), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_notifications_business_id ON notifications (business_id);

CREATE INDEX ix_notifications_created_at ON notifications (created_at);

CREATE INDEX ix_notifications_user_id ON notifications (user_id);

CREATE TABLE opportunities (
    title VARCHAR(300) NOT NULL, 
    organization VARCHAR(200), 
    reference_number VARCHAR(120), 
    category VARCHAR(80), 
    industry VARCHAR(120), 
    location VARCHAR(160), 
    description TEXT, 
    scope_of_work TEXT, 
    contact_details TEXT, 
    submission_details TEXT, 
    deadline VARCHAR(40), 
    published_at VARCHAR(40), 
    budget_min FLOAT, 
    budget_max FLOAT, 
    currency VARCHAR(8), 
    status VARCHAR(40), 
    match_score INTEGER, 
    eligibility VARCHAR(30), 
    source_name VARCHAR(120), 
    source_url VARCHAR(700), 
    last_verified_at VARCHAR(40), 
    is_demo BOOLEAN, 
    archived BOOLEAN, 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_opportunities_business_id ON opportunities (business_id);

CREATE INDEX ix_opportunities_category ON opportunities (category);

CREATE INDEX ix_opportunities_created_at ON opportunities (created_at);

CREATE INDEX ix_opportunities_reference_number ON opportunities (reference_number);

CREATE INDEX ix_opportunities_status ON opportunities (status);

CREATE INDEX ix_opportunities_title ON opportunities (title);

CREATE TABLE opportunity_matches (
    opportunity_id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    overall INTEGER, 
    product_score INTEGER, 
    location_score INTEGER, 
    eligibility_score INTEGER, 
    capability_score INTEGER, 
    deadline_score INTEGER, 
    eligibility VARCHAR(30), 
    explanation TEXT, 
    missing_information JSON, 
    recommendations JSON, 
    dimensions JSON, 
    checks JSON, 
    engine VARCHAR(40), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_opportunity_matches_business_id ON opportunity_matches (business_id);

CREATE INDEX ix_opportunity_matches_created_at ON opportunity_matches (created_at);

CREATE INDEX ix_opportunity_matches_opportunity_id ON opportunity_matches (opportunity_id);

CREATE TABLE opportunity_requirements (
    opportunity_id VARCHAR(36) NOT NULL, 
    label VARCHAR(240) NOT NULL, 
    value TEXT, 
    kind VARCHAR(40), 
    mandatory BOOLEAN, 
    category VARCHAR(60), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_opportunity_requirements_created_at ON opportunity_requirements (created_at);

CREATE INDEX ix_opportunity_requirements_opportunity_id ON opportunity_requirements (opportunity_id);

CREATE TABLE opportunity_sources (
    opportunity_id VARCHAR(36) NOT NULL, 
    provider VARCHAR(60), 
    url VARCHAR(700), 
    title VARCHAR(300), 
    published_at VARCHAR(40), 
    retrieved_at VARCHAR(40), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_opportunity_sources_created_at ON opportunity_sources (created_at);

CREATE INDEX ix_opportunity_sources_opportunity_id ON opportunity_sources (opportunity_id);

CREATE TABLE proposal_versions (
    proposal_id VARCHAR(36) NOT NULL, 
    version INTEGER, 
    sections JSON, 
    note VARCHAR(255), 
    author_name VARCHAR(160), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_proposal_versions_created_at ON proposal_versions (created_at);

CREATE INDEX ix_proposal_versions_proposal_id ON proposal_versions (proposal_id);

CREATE TABLE proposals (
    title VARCHAR(300) NOT NULL, 
    opportunity_id VARCHAR(36), 
    lead_id VARCHAR(36), 
    company_id VARCHAR(36), 
    status VARCHAR(30), 
    value FLOAT, 
    currency VARCHAR(8), 
    version INTEGER, 
    sections JSON, 
    placeholders JSON, 
    generated_by VARCHAR(40), 
    created_by_name VARCHAR(160), 
    approved_by_name VARCHAR(160), 
    submitted_at VARCHAR(40), 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_proposals_business_id ON proposals (business_id);

CREATE INDEX ix_proposals_company_id ON proposals (company_id);

CREATE INDEX ix_proposals_created_at ON proposals (created_at);

CREATE INDEX ix_proposals_lead_id ON proposals (lead_id);

CREATE INDEX ix_proposals_opportunity_id ON proposals (opportunity_id);

CREATE INDEX ix_proposals_status ON proposals (status);

CREATE TABLE saved_searches (
    name VARCHAR(200) NOT NULL, 
    mode VARCHAR(40), 
    dataset VARCHAR(40), 
    params JSON, 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_saved_searches_business_id ON saved_searches (business_id);

CREATE INDEX ix_saved_searches_created_at ON saved_searches (created_at);

CREATE TABLE tasks (
    title VARCHAR(240) NOT NULL, 
    description TEXT, 
    priority VARCHAR(20), 
    due_date VARCHAR(40), 
    status VARCHAR(20), 
    kind VARCHAR(40), 
    lead_id VARCHAR(36), 
    opportunity_id VARCHAR(36), 
    proposal_id VARCHAR(36), 
    assignee_name VARCHAR(160), 
    completed_at VARCHAR(40), 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_tasks_business_id ON tasks (business_id);

CREATE INDEX ix_tasks_created_at ON tasks (created_at);

CREATE INDEX ix_tasks_lead_id ON tasks (lead_id);

CREATE INDEX ix_tasks_opportunity_id ON tasks (opportunity_id);

CREATE INDEX ix_tasks_priority ON tasks (priority);

CREATE INDEX ix_tasks_status ON tasks (status);

CREATE TABLE users (
    email VARCHAR(255) NOT NULL, 
    password_hash VARCHAR(255) NOT NULL, 
    full_name VARCHAR(160) NOT NULL, 
    phone VARCHAR(40), 
    job_title VARCHAR(120), 
    avatar_color VARCHAR(20), 
    is_active BOOLEAN NOT NULL, 
    onboarding_complete BOOLEAN NOT NULL, 
    last_login_at VARCHAR(40), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_users_created_at ON users (created_at);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE workflow_runs (
    business_id VARCHAR(36) NOT NULL, 
    workflow_id VARCHAR(36) NOT NULL, 
    trigger VARCHAR(60), 
    status VARCHAR(30), 
    duration_ms INTEGER, 
    error TEXT, 
    log JSON, 
    executor VARCHAR(30), 
    execution_id VARCHAR(120), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_workflow_runs_business_id ON workflow_runs (business_id);

CREATE INDEX ix_workflow_runs_created_at ON workflow_runs (created_at);

CREATE INDEX ix_workflow_runs_workflow_id ON workflow_runs (workflow_id);

CREATE TABLE workflows (
    name VARCHAR(200) NOT NULL, 
    description TEXT, 
    trigger VARCHAR(60), 
    conditions JSON, 
    actions JSON, 
    schedule VARCHAR(120), 
    status VARCHAR(30), 
    executor VARCHAR(30), 
    assignee_name VARCHAR(160), 
    next_run_at TIMESTAMP WITHOUT TIME ZONE, 
    last_run_at TIMESTAMP WITHOUT TIME ZONE, 
    run_count INTEGER, 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_workflows_business_id ON workflows (business_id);

CREATE INDEX ix_workflows_created_at ON workflows (created_at);

CREATE INDEX ix_workflows_status ON workflows (status);

CREATE TABLE business_members (
    business_id VARCHAR(36) NOT NULL, 
    user_id VARCHAR(36) NOT NULL, 
    role VARCHAR(30) NOT NULL, 
    status VARCHAR(20), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(business_id) REFERENCES businesses (id) ON DELETE CASCADE, 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_business_members_business_id ON business_members (business_id);

CREATE INDEX ix_business_members_created_at ON business_members (created_at);

CREATE INDEX ix_business_members_user_id ON business_members (user_id);

CREATE TABLE lead_interactions (
    lead_id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    kind VARCHAR(40), 
    summary TEXT, 
    detail JSON, 
    author_name VARCHAR(160), 
    id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(lead_id) REFERENCES leads (id) ON DELETE CASCADE
);

CREATE INDEX ix_lead_interactions_business_id ON lead_interactions (business_id);

CREATE INDEX ix_lead_interactions_created_at ON lead_interactions (created_at);

CREATE INDEX ix_lead_interactions_lead_id ON lead_interactions (lead_id);

INSERT INTO alembic_version (version_num) VALUES ('f9db93cd08be') RETURNING alembic_version.version_num;

-- Running upgrade f9db93cd08be -> e6fc54617305

CREATE TABLE approval_requests (
    action_type VARCHAR(80) NOT NULL, 
    title VARCHAR(240), 
    reason TEXT, 
    related_entity_type VARCHAR(60), 
    related_entity_id VARCHAR(36), 
    proposed_payload JSON, 
    payload_hash VARCHAR(64) NOT NULL, 
    evidence_links JSON, 
    risks JSON, 
    status VARCHAR(30), 
    requested_by VARCHAR(160), 
    reviewed_by VARCHAR(160), 
    review_comment TEXT, 
    requested_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    reviewed_at TIMESTAMP WITHOUT TIME ZONE, 
    executed_at TIMESTAMP WITHOUT TIME ZONE, 
    expires_at TIMESTAMP WITHOUT TIME ZONE, 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_approval_requests_action_type ON approval_requests (action_type);

CREATE INDEX ix_approval_requests_business_id ON approval_requests (business_id);

CREATE INDEX ix_approval_requests_created_at ON approval_requests (created_at);

CREATE INDEX ix_approval_requests_related_entity_id ON approval_requests (related_entity_id);

CREATE INDEX ix_approval_requests_status ON approval_requests (status);

CREATE TABLE automation_jobs (
    workflow_id VARCHAR(36), 
    job_type VARCHAR(80) NOT NULL, 
    name VARCHAR(200), 
    payload JSON, 
    status VARCHAR(30), 
    priority INTEGER, 
    scheduled_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    started_at TIMESTAMP WITHOUT TIME ZONE, 
    completed_at TIMESTAMP WITHOUT TIME ZONE, 
    attempts INTEGER, 
    max_attempts INTEGER, 
    last_error TEXT, 
    current_step VARCHAR(160), 
    result JSON, 
    idempotency_key VARCHAR(160), 
    locked_until TIMESTAMP WITHOUT TIME ZONE, 
    locked_by VARCHAR(120), 
    id VARCHAR(36) NOT NULL, 
    business_id VARCHAR(36) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_automation_jobs_business_id ON automation_jobs (business_id);

CREATE INDEX ix_automation_jobs_created_at ON automation_jobs (created_at);

CREATE INDEX ix_automation_jobs_idempotency_key ON automation_jobs (idempotency_key);

CREATE INDEX ix_automation_jobs_job_type ON automation_jobs (job_type);

CREATE INDEX ix_automation_jobs_locked_until ON automation_jobs (locked_until);

CREATE INDEX ix_automation_jobs_priority ON automation_jobs (priority);

CREATE INDEX ix_automation_jobs_scheduled_at ON automation_jobs (scheduled_at);

CREATE INDEX ix_automation_jobs_status ON automation_jobs (status);

CREATE INDEX ix_automation_jobs_workflow_id ON automation_jobs (workflow_id);

ALTER TABLE workflow_runs ADD COLUMN job_id VARCHAR(36);

ALTER TABLE workflow_runs ADD COLUMN started_at TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE workflow_runs ADD COLUMN completed_at TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE workflow_runs ADD COLUMN result_summary TEXT;

CREATE INDEX ix_workflow_runs_job_id ON workflow_runs (job_id);

CREATE INDEX ix_workflow_runs_status ON workflow_runs (status);

ALTER TABLE workflows ADD COLUMN timezone VARCHAR(80);

ALTER TABLE workflows ADD COLUMN requires_review BOOLEAN NOT NULL;

UPDATE alembic_version SET version_num='e6fc54617305' WHERE alembic_version.version_num = 'f9db93cd08be';

COMMIT;

