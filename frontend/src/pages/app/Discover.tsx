import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  Bookmark,
  Building2,
  CheckCircle2,
  Clock,
  Compass,
  ExternalLink,
  FileText,
  Filter,
  Globe,
  Grid2X2,
  Loader2,
  MapPin,
  Radar,
  Rows3,
  Search,
  SlidersHorizontal,
  UserPlus,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { del, get, post } from "@/lib/api";
import type { Company, DiscoveryJob, Opportunity, Paginated, SavedSearch } from "@/lib/types";
import { budgetLabel, cn, deadlineLabel, formatDate, relativeTime, titleCase } from "@/lib/utils";
import { PageHeader } from "@/components/app/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge, EligibilityBadge, MatchScore, StatusBadge } from "@/components/ui/badge";
import { EmptyState, ErrorState, Pagination, Progress, Skeleton } from "@/components/ui/feedback";
import { FormField, Input, Select } from "@/components/ui/input";
import { Segmented } from "@/components/ui/dropdown";

type Mode = "procurement" | "b2b";
type Dataset = "live" | "sample";

interface SearchForm {
  industry: string;
  product_service: string;
  location: string;
  opportunity_type: string;
  keywords: string;
  budget_min: string;
  budget_max: string;
  deadline_from: string;
  deadline_to: string;
  source: string;
  published_from: string;
  published_to: string;
}

const EMPTY_FORM: SearchForm = {
  industry: "",
  product_service: "",
  location: "",
  opportunity_type: "",
  keywords: "",
  budget_min: "",
  budget_max: "",
  deadline_from: "",
  deadline_to: "",
  source: "",
  published_from: "",
  published_to: "",
};

interface DiscoveryResultsPayload {
  items: (Opportunity | Company)[];
  companies?: Company[];
  total: number;
  page: number;
  page_size: number;
  mode?: Mode;
  source_mode?: string;
}

export default function Discover() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<Mode>("procurement");
  const [dataset, setDataset] = useState<Dataset>("sample");
  const [form, setForm] = useState<SearchForm>(EMPTY_FORM);
  const [advanced, setAdvanced] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [view, setView] = useState<"grid" | "list">("list");
  const [sort, setSort] = useState("relevance");
  const [page, setPage] = useState(1);
  const [showResults, setShowResults] = useState(false);
  const [minScore, setMinScore] = useState(0);
  const [eligibilityFilter, setEligibilityFilter] = useState("");

  const capabilities = useQuery({
    queryKey: ["discovery-capabilities"],
    queryFn: () => get<{ olostep_connected: boolean; crustdata_connected: boolean; llm_connected: boolean }>("/discovery/capabilities"),
  });

  const savedSearchesQuery = useQuery({
    queryKey: ["discovery-saved-searches"],
    queryFn: () => get<{ items: SavedSearch[] }>("/discovery/saved-searches"),
  });

  useEffect(() => {
    if (!capabilities.data) return;
    if (mode === "procurement" && !capabilities.data.olostep_connected) setDataset("sample");
    if (mode === "b2b" && !capabilities.data.crustdata_connected) setDataset("sample");
  }, [capabilities.data, mode]);

  const job = useQuery({
    queryKey: ["discovery-job", jobId],
    queryFn: () => get<DiscoveryJob>(`/discovery/jobs/${jobId}`),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const data = query.state.data as DiscoveryJob | undefined;
      return data && (data.status === "queued" || data.status === "running") ? 900 : false;
    },
  });

  const history = useQuery({
    queryKey: ["discovery-jobs"],
    queryFn: () => get<{ items: DiscoveryJob[] }>("/discovery/jobs"),
  });

  function validateFilters(): string | null {
    if (mode === "procurement") {
      if (form.budget_min && form.budget_max && Number(form.budget_min) > Number(form.budget_max)) {
        return "Minimum budget cannot exceed maximum budget.";
      }
      if (form.deadline_from && form.deadline_to && form.deadline_from > form.deadline_to) {
        return "Deadline from cannot be after deadline to.";
      }
      if (form.published_from && form.published_to && form.published_from > form.published_to) {
        return "Published from cannot be after published to.";
      }
    }
    return null;
  }

  const startSearch = useMutation({
    mutationFn: () => {
      const err = validateFilters();
      if (err) throw new Error(err);
      return post<DiscoveryJob>("/discovery/search", {
        mode,
        industry: form.industry,
        product_service: form.product_service,
        location: form.location,
        opportunity_type: mode === "procurement" ? form.opportunity_type : "",
        keywords: form.keywords,
        budget_min: mode === "procurement" && form.budget_min ? Number(form.budget_min) : null,
        budget_max: mode === "procurement" && form.budget_max ? Number(form.budget_max) : null,
        deadline_from: mode === "procurement" ? form.deadline_from : "",
        deadline_to: mode === "procurement" ? form.deadline_to : "",
        source: mode === "procurement" ? form.source : "",
        published_from: mode === "procurement" ? form.published_from : "",
        published_to: mode === "procurement" ? form.published_to : "",
        min_score: minScore,
        eligibility: mode === "procurement" ? eligibilityFilter : "",
        dataset,
      });
    },
    onSuccess: (data) => {
      setJobId(data.id);
      setPage(1);
      setShowResults(false);
      void queryClient.invalidateQueries({ queryKey: ["discovery-jobs"] });
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not start discovery"),
  });

  useEffect(() => {
    if (job.data?.status === "succeeded" && !showResults) {
      setShowResults(true);
      void queryClient.invalidateQueries({ queryKey: ["opportunities"] });
      void queryClient.invalidateQueries({ queryKey: ["companies"] });
      toast.success(`Discovery finished · ${job.data.results_count} result(s)`);
    }
    if (job.data?.status === "failed") {
      toast.error(job.data.error || "Discovery failed.");
    }
  }, [job.data?.status, job.data?.error, job.data?.results_count, showResults, queryClient]);

  const browseQuery = useMemo(() => {
    const params = new URLSearchParams();
    if (form.industry) params.set("industry", form.industry);
    if (form.product_service) params.set("product_service", form.product_service);
    if (form.location) params.set("location", form.location);
    if (form.opportunity_type) params.set("opportunity_type", form.opportunity_type);
    if (form.keywords) params.set("keywords", form.keywords);
    if (form.budget_min) params.set("budget_min", form.budget_min);
    if (form.budget_max) params.set("budget_max", form.budget_max);
    if (form.deadline_from) params.set("deadline_from", form.deadline_from);
    if (form.deadline_to) params.set("deadline_to", form.deadline_to);
    if (form.source) params.set("source", form.source);
    if (form.published_from) params.set("published_from", form.published_from);
    if (form.published_to) params.set("published_to", form.published_to);
    params.set("sort", sort);
    params.set("page", String(page));
    params.set("page_size", "20");
    if (minScore) params.set("min_score", String(minScore));
    if (eligibilityFilter) params.set("eligibility", eligibilityFilter);
    return params.toString();
  }, [form, sort, page, minScore, eligibilityFilter]);

  const jobResultsQuery = useMemo(() => {
    const params = new URLSearchParams({
      job_id: jobId ?? "",
      sort,
      page: String(page),
      page_size: "20",
    });
    if (minScore) params.set("min_score", String(minScore));
    if (eligibilityFilter) params.set("eligibility", eligibilityFilter);
    if (form.source) params.set("source", form.source);
    return params.toString();
  }, [jobId, sort, page, minScore, eligibilityFilter, form.source]);

  const results = useQuery({
    queryKey: ["discovery-results", showResults ? "job" : "browse", showResults ? jobResultsQuery : browseQuery],
    queryFn: () =>
      showResults && jobId
        ? get<DiscoveryResultsPayload>(`/discovery/results?${jobResultsQuery}`)
        : get<Paginated<Opportunity>>(`/opportunities?${browseQuery}`),
    enabled: showResults ? Boolean(jobId) : true,
  });

  const saveSearchMutation = useMutation({
    mutationFn: () => {
      const name = form.keywords || form.industry || form.location || `${titleCase(mode)} search`;
      return post<SavedSearch>("/discovery/saved-searches", { name, mode, dataset, params: form });
    },
    onSuccess: () => {
      toast.success("Search saved to workspace");
      void queryClient.invalidateQueries({ queryKey: ["discovery-saved-searches"] });
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not save search"),
  });

  const removeSavedSearch = useMutation({
    mutationFn: (id: string) => del(`/discovery/saved-searches/${id}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["discovery-saved-searches"] });
    },
  });

  const qualify = useMutation({
    mutationFn: (id: string) => post(`/opportunities/${id}/qualify`),
    onSuccess: () => {
      toast.success("Qualification complete");
      void queryClient.invalidateQueries({ queryKey: ["discovery-results"] });
      void queryClient.invalidateQueries({ queryKey: ["opportunities"] });
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Qualification failed"),
  });

  const saveOpportunity = useMutation({
    mutationFn: (id: string) => post(`/opportunities/${id}/save`),
    onSuccess: () => {
      toast.success("Opportunity saved");
      void queryClient.invalidateQueries({ queryKey: ["discovery-results"] });
      void queryClient.invalidateQueries({ queryKey: ["opportunities"] });
    },
  });

  const createProposal = useMutation({
    mutationFn: (id: string) => post<{ id: string }>("/proposals", { opportunity_id: id }),
    onSuccess: (data) => navigate(`/app/proposals/${data.id}`),
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not create proposal"),
  });

  const convertCompanyLead = useMutation({
    mutationFn: (companyId: string) => post<{ id: string; detail: string }>(`/companies/${companyId}/convert-to-lead`),
    onSuccess: (data) => {
      toast.success(data.detail || "Lead created from company");
      navigate(`/app/leads/${data.id}`);
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not convert company"),
  });

  const running = job.data && (job.data.status === "queued" || job.data.status === "running");
  const olostepConnected = capabilities.data?.olostep_connected ?? false;
  const crustdataConnected = capabilities.data?.crustdata_connected ?? false;
  const activeProviderConnected = mode === "procurement" ? olostepConnected : crustdataConnected;
  const activeProviderName = mode === "procurement" ? "Olostep" : "Crustdata";
  const isB2BResults = showResults && job.data?.mode === "b2b";
  const savedSearches = savedSearchesQuery.data?.items ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Discover"
        description="Run Procurement Radar (tenders, RFPs, grants) or B2B Customer Radar against your saved business profile."
        actions={
          <div className="flex items-center gap-2">
            <Badge tone={olostepConnected ? "success" : "warning"}>
              {olostepConnected ? "Olostep connected" : "Olostep not connected"}
            </Badge>
            <Badge tone={crustdataConnected ? "success" : "warning"}>
              {crustdataConnected ? "Crustdata connected" : "Crustdata not connected"}
            </Badge>
            <Link to="/app/integrations"><Button size="sm" variant="secondary">Manage integrations</Button></Link>
          </div>
        }
      />

      <div className="grid gap-4 xl:grid-cols-[380px_1fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader
              title="Search criteria"
              description="Separate Procurement & B2B workflows"
              action={<Segmented options={[{ key: "procurement", label: "Procurement" }, { key: "b2b", label: "B2B buyers" }]} value={mode} onChange={(next) => { setMode(next); setShowResults(false); setJobId(null); }} />}
            />
            <div className="space-y-3 p-4">
              <div>
                <p className="label-caps mb-1.5">Data source</p>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setDataset("live")}
                    className={cn(
                      "rounded-lg border px-2.5 py-2 text-left transition-colors",
                      dataset === "live" ? "border-accent/40 bg-accent/[0.05]" : "border-line hover:bg-canvas",
                    )}
                  >
                    <span className="block text-[11.5px] font-medium text-ink">Live web</span>
                    <span className="block text-[10px] text-muted">Requires {activeProviderName}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setDataset("sample")}
                    className={cn(
                      "rounded-lg border px-2.5 py-2 text-left transition-colors",
                      dataset === "sample" ? "border-accent/40 bg-accent/[0.05]" : "border-line hover:bg-canvas",
                    )}
                  >
                    <span className="block text-[11.5px] font-medium text-ink">Sample dataset</span>
                    <span className="block text-[10px] text-muted">Labelled demo records</span>
                  </button>
                </div>
                {dataset === "live" && !activeProviderConnected ? (
                  <p className="mt-2 flex gap-1.5 text-[10.5px] leading-4 text-warning">
                    <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                    Live {mode === "procurement" ? "procurement" : "B2B"} discovery will fail until {activeProviderName} is connected. Nothing is simulated.
                  </p>
                ) : null}
              </div>

              <FormField label="Industry" htmlFor="industry">
                <Input id="industry" value={form.industry} onChange={(event) => { setForm({ ...form, industry: event.target.value }); setPage(1); }} placeholder="Electrical Equipment" />
              </FormField>
              <FormField label="Product or service" htmlFor="product">
                <Input id="product" value={form.product_service} onChange={(event) => { setForm({ ...form, product_service: event.target.value }); setPage(1); }} placeholder="LT distribution panels" />
              </FormField>
              <FormField label="Location" htmlFor="location">
                <Input id="location" value={form.location} onChange={(event) => { setForm({ ...form, location: event.target.value }); setPage(1); }} placeholder="Maharashtra" />
              </FormField>

              {advanced ? (
                <>
                  <FormField label="Keywords" htmlFor="keywords">
                    <Input id="keywords" value={form.keywords} onChange={(event) => { setForm({ ...form, keywords: event.target.value }); setPage(1); }} placeholder="panel, switchgear, substation" />
                  </FormField>
                  {mode === "procurement" ? (
                    <>
                      <FormField label="Opportunity type" htmlFor="type">
                        <Select id="type" value={form.opportunity_type} onChange={(event) => { setForm({ ...form, opportunity_type: event.target.value }); setPage(1); }}>
                          <option value="">Any type</option>
                          {["tender", "rfp", "rfq", "grant", "b2b", "partnership"].map((type) => (
                            <option key={type} value={type}>{titleCase(type)}</option>
                          ))}
                        </Select>
                      </FormField>
                      <FormField label="Source" htmlFor="source">
                        <Input id="source" value={form.source} onChange={(event) => { setForm({ ...form, source: event.target.value }); setPage(1); }} placeholder="Olostep, GeM, e-Tender..." />
                      </FormField>
                      <div className="grid grid-cols-2 gap-2">
                        <FormField label="Budget from" htmlFor="budget-min">
                          <Input id="budget-min" inputMode="numeric" value={form.budget_min} onChange={(event) => { setForm({ ...form, budget_min: event.target.value.replace(/\D/g, "") }); setPage(1); }} placeholder="1000000" />
                        </FormField>
                        <FormField label="Budget to" htmlFor="budget-max">
                          <Input id="budget-max" inputMode="numeric" value={form.budget_max} onChange={(event) => { setForm({ ...form, budget_max: event.target.value.replace(/\D/g, "") }); setPage(1); }} placeholder="6000000" />
                        </FormField>
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <FormField label="Deadline from" htmlFor="deadline-from">
                          <Input id="deadline-from" type="date" value={form.deadline_from} onChange={(event) => { setForm({ ...form, deadline_from: event.target.value }); setPage(1); }} />
                        </FormField>
                        <FormField label="Deadline to" htmlFor="deadline-to">
                          <Input id="deadline-to" type="date" value={form.deadline_to} onChange={(event) => { setForm({ ...form, deadline_to: event.target.value }); setPage(1); }} />
                        </FormField>
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <FormField label="Published from" htmlFor="pub-from">
                          <Input id="pub-from" type="date" value={form.published_from} onChange={(event) => { setForm({ ...form, published_from: event.target.value }); setPage(1); }} />
                        </FormField>
                        <FormField label="Published to" htmlFor="pub-to">
                          <Input id="pub-to" type="date" value={form.published_to} onChange={(event) => { setForm({ ...form, published_to: event.target.value }); setPage(1); }} />
                        </FormField>
                      </div>
                    </>
                  ) : null}
                </>
              ) : null}

              <div className="flex items-center justify-between">
                <button type="button" onClick={() => setAdvanced((value) => !value)} className="flex items-center gap-1.5 text-[11.5px] font-medium text-accent hover:underline">
                  <SlidersHorizontal className="h-3 w-3" /> {advanced ? "Hide advanced filters" : "Advanced filters"}
                </button>
                <button type="button" onClick={() => { setForm(EMPTY_FORM); setMinScore(0); setEligibilityFilter(""); setShowResults(false); setJobId(null); setPage(1); }} className="text-[11px] text-muted hover:text-ink">
                  Reset
                </button>
              </div>

              <div className="flex gap-2 pt-1">
                <Button variant="primary" className="flex-1" loading={startSearch.isPending || Boolean(running)} onClick={() => startSearch.mutate()}>
                  {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
                  {running ? "Searching…" : mode === "b2b" ? "Search B2B companies" : "Search opportunities"}
                </Button>
                <Button variant="secondary" onClick={() => saveSearchMutation.mutate()} loading={saveSearchMutation.isPending} aria-label="Save search" title="Save search to workspace">
                  <Bookmark className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          </Card>

          {savedSearches.length ? (
            <Card>
              <CardHeader title="Saved searches" description="Saved in this workspace" compact />
              <div className="divide-y divide-line">
                {savedSearches.map((saved) => (
                  <div key={saved.id} className="flex items-center gap-2 px-4 py-2">
                    <button
                      type="button"
                      className="min-w-0 flex-1 text-left"
                      onClick={() => {
                        setMode(saved.mode);
                        setDataset(saved.dataset);
                        setForm({ ...EMPTY_FORM, ...saved.params });
                        setShowResults(false);
                        setPage(1);
                        toast.success("Saved search loaded");
                      }}
                    >
                      <span className="block truncate text-[12px] font-medium text-ink">{saved.name}</span>
                      <span className="block text-[10.5px] text-muted">{titleCase(saved.mode)} · {titleCase(saved.dataset)}</span>
                    </button>
                    <button
                      type="button"
                      aria-label={`Remove ${saved.name}`}
                      onClick={() => removeSavedSearch.mutate(saved.id)}
                      className="rounded p-1 text-muted hover:bg-canvas hover:text-ink"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            </Card>
          ) : null}

          <Card>
            <CardHeader title="Recent searches" description="Server-side discovery jobs" compact />
            <div className="divide-y divide-line">
              {(history.data?.items ?? []).length === 0 ? (
                <p className="px-4 py-5 text-center text-[11.5px] text-muted">No discovery jobs yet.</p>
              ) : (
                (history.data?.items ?? []).slice(0, 5).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setMode(item.mode === "b2b" ? "b2b" : "procurement");
                      setJobId(item.id);
                      setPage(1);
                      setShowResults(item.status === "succeeded");
                    }}
                    className="flex w-full items-center gap-2 px-4 py-2 text-left hover:bg-canvas/60"
                  >
                    <StatusBadge status={item.status} />
                    <span className="min-w-0 flex-1 truncate text-[11.5px] text-ink">
                      {titleCase(item.mode)} · {item.source_mode === "sample" ? "Sample" : "Live"} ({item.results_count})
                    </span>
                    <span className="text-[10.5px] text-muted">{relativeTime(item.created_at)}</span>
                  </button>
                ))
              )}
            </div>
          </Card>
        </div>

        <div className="space-y-4">
          {job.data ? (
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-2">
                    {job.data.mode === "b2b" ? "B2B Customer Radar job" : "Procurement Radar job"}
                    <StatusBadge status={job.data.status} />
                    <Badge tone={job.data.source_mode === "sample" ? "warning" : "accent"}>
                      {job.data.source_mode === "sample" ? "Sample dataset" : "Live web"}
                    </Badge>
                  </span>
                }
                description={`Started ${relativeTime(job.data.created_at)}`}
                action={<span className="text-[11.5px] tabular-nums text-muted">{job.data.progress}%</span>}
              />
              <div className="px-4 pt-3"><Progress value={job.data.progress} tone={job.data.status === "failed" ? "danger" : job.data.status === "succeeded" ? "success" : "accent"} /></div>
              <ol className="grid gap-1.5 p-4 sm:grid-cols-2">
                {job.data.stages.map((stage) => (
                  <li key={stage.key} className="flex items-start gap-2 rounded-lg border border-line bg-canvas/40 px-2.5 py-2">
                    <span className="mt-0.5 shrink-0">
                      {stage.status === "done" ? <CheckCircle2 className="h-3.5 w-3.5 text-success" /> :
                        stage.status === "failed" ? <AlertTriangle className="h-3.5 w-3.5 text-danger" /> :
                          stage.status === "running" ? <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" /> :
                            <Clock className="h-3.5 w-3.5 text-muted/60" />}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[11.5px] font-medium text-ink">{stage.label}</span>
                      {stage.detail ? <span className="block text-[10.5px] leading-4 text-muted">{stage.detail}</span> : null}
                    </span>
                  </li>
                ))}
              </ol>
              {job.data.error ? (
                <div className="mx-4 mb-4 rounded-lg border border-danger/25 bg-danger/[0.05] p-3">
                  <p className="text-[11.5px] font-medium text-danger">This search did not complete</p>
                  <p className="mt-0.5 text-[11.5px] leading-5 text-muted">{job.data.error}</p>
                  <Link to="/app/integrations" className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-accent hover:underline">
                    Open integrations <ArrowRight className="h-3 w-3" />
                  </Link>
                </div>
              ) : null}
            </Card>
          ) : (
            <Card className="bg-panel">
              <div className="p-5">
                <div className="flex items-center gap-2 text-accent">
                  <Radar className="h-4 w-4" />
                  <p className="text-[11px] font-semibold uppercase tracking-[0.09em]">Two discovery modes</p>
                </div>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <div className="rounded-lg border border-line bg-canvas/40 p-3">
                    <p className="text-[12.5px] font-semibold text-ink">Procurement Radar (Olostep)</p>
                    <p className="mt-1 text-[11.5px] leading-5 text-muted">Searches tenders, RFPs, RFQs and grants, scrapes original pages, extracts structured criteria and records field evidence.</p>
                  </div>
                  <div className="rounded-lg border border-line bg-canvas/40 p-3">
                    <p className="text-[12.5px] font-semibold text-ink">B2B Customer Radar (Crustdata)</p>
                    <p className="mt-1 text-[11.5px] leading-5 text-muted">Searches and enriches target buyer organisations, scores offering fit and converts suitable accounts into CRM leads.</p>
                  </div>
                </div>
                <p className="mt-3 text-[11.5px] leading-5 text-muted">
                  Run a search to see stage-by-stage progress from the backend job. If a provider is missing, the job fails with a
                  specific message rather than returning fabricated results.
                </p>
              </div>
            </Card>
          )}

          <Card>
            <CardHeader
              title={isB2BResults ? "B2B customer results" : showResults ? "Discovery results" : "All workspace opportunities"}
              description={isB2BResults ? "Target organisations evaluated against your offering" : showResults ? "Opportunities matched by this discovery job" : "Browse tracked opportunities with live filtering"}
              action={
                <div className="flex items-center gap-2">
                  <Segmented options={[{ key: "list", label: <Rows3 className="h-3.5 w-3.5" /> }, { key: "grid", label: <Grid2X2 className="h-3.5 w-3.5" /> }]} value={view} onChange={setView} />
                </div>
              }
            />
            {!isB2BResults ? (
              <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
                <Select value={sort} onChange={(event) => { setSort(event.target.value); setPage(1); }} className="h-8 w-[150px] text-[12px]">
                  <option value="relevance">Relevance</option>
                  <option value="recent">Recently discovered</option>
                  <option value="deadline">Deadline</option>
                  <option value="budget">Budget</option>
                  <option value="published_at">Published date</option>
                </Select>
                <Select value={String(minScore)} onChange={(event) => { setMinScore(Number(event.target.value)); setPage(1); }} className="h-8 w-[140px] text-[12px]">
                  {[0, 40, 60, 75, 85].map((score) => <option key={score} value={score}>{score ? `Score ≥ ${score}` : "Any score"}</option>)}
                </Select>
                <Select value={eligibilityFilter} onChange={(event) => { setEligibilityFilter(event.target.value); setPage(1); }} className="h-8 w-[170px] text-[12px]">
                  <option value="">Any eligibility</option>
                  <option value="matched">Eligible</option>
                  <option value="needs_verification">Needs verification</option>
                  <option value="not_matched">Not eligible</option>
                  <option value="unknown">Unknown</option>
                </Select>
                <span className="ml-auto flex items-center gap-1 text-[11px] text-muted"><Filter className="h-3 w-3" /> {results.data?.total ?? 0} record(s)</span>
              </div>
            ) : (
              <div className="flex items-center justify-between border-b border-line px-4 py-2.5 text-[11px] text-muted">
                <span>B2B accounts from {job.data?.source_mode === "sample" ? "sample dataset" : "Crustdata"}</span>
                <span className="flex items-center gap-1"><Filter className="h-3 w-3" /> {results.data?.total ?? 0} company(ies)</span>
              </div>
            )}

            {results.isLoading ? (
              <div className="space-y-2 p-4">
                {Array.from({ length: 4 }).map((_, index) => <Skeleton key={index} className="h-14" />)}
              </div>
            ) : results.isError ? (
              <ErrorState message={results.error instanceof Error ? results.error.message : "Could not load results."} onRetry={() => results.refetch()} />
            ) : (results.data?.items ?? []).length === 0 ? (
              <EmptyState
                title={isB2BResults ? "No B2B companies matched these criteria" : "No opportunities match these filters"}
                description="Adjust the filters, or start a discovery search against your business profile."
                icon={<Compass />}
                action={<Button size="sm" variant="primary" onClick={() => startSearch.mutate()}>Run discovery</Button>}
              />
            ) : isB2BResults ? (
              <div className="divide-y divide-line">
                {((results.data?.items ?? []) as Company[]).map((company) => (
                  <div key={company.id} className="flex flex-col gap-3 px-4 py-3.5 transition-colors hover:bg-canvas/50 sm:flex-row sm:items-center">
                    <div className="flex min-w-0 flex-1 items-start gap-3">
                      <MatchScore score={company.fit_score ?? 50} size="sm" />
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <Link to={`/app/companies/${company.id}`} className="truncate text-[13px] font-medium text-ink hover:text-accent">
                            {company.name}
                          </Link>
                          <Badge tone={company.data_confidence === "verified" ? "success" : company.data_confidence === "sample" ? "warning" : "neutral"}>
                            {titleCase(company.data_confidence)}
                          </Badge>
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[10.5px] text-muted">
                          <span>{company.industry || "Industry not recorded"}</span>
                          <span>·</span>
                          <span className="flex items-center gap-0.5"><Building2 className="h-2.5 w-2.5" />{company.hq || "HQ unknown"}</span>
                          {company.size ? <><span>·</span><span>{company.size}</span></> : null}
                          {company.website ? (
                            <>
                              <span>·</span>
                              <a href={company.website} target="_blank" rel="noreferrer" className="flex items-center gap-0.5 text-accent hover:underline">
                                <Globe className="h-2.5 w-2.5" /> {company.website.replace(/^https?:\/\//, "")}
                              </a>
                            </>
                          ) : null}
                        </div>
                        {company.intelligence_report?.summary ? (
                          <p className="mt-1 text-[11px] leading-5 text-muted">{company.intelligence_report.summary}</p>
                        ) : company.description ? (
                          <p className="mt-1 line-clamp-2 text-[11px] leading-5 text-muted">{company.description}</p>
                        ) : null}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <Link to={`/app/companies/${company.id}`}>
                        <Button size="sm" variant="secondary">Report</Button>
                      </Link>
                      <Button
                        size="sm"
                        variant="primary"
                        loading={convertCompanyLead.isPending && convertCompanyLead.variables === company.id}
                        onClick={() => convertCompanyLead.mutate(company.id)}
                      >
                        <UserPlus className="h-3.5 w-3.5" /> Convert to lead
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            ) : view === "list" ? (
              <div className="divide-y divide-line">
                {((results.data?.items ?? []) as Opportunity[]).map((opportunity) => (
                  <div key={opportunity.id} className="flex flex-col gap-3 px-4 py-3 transition-colors hover:bg-canvas/50 sm:flex-row sm:items-center">
                    <div className="flex min-w-0 flex-1 items-start gap-3">
                      <MatchScore score={opportunity.match_score} size="sm" />
                      <div className="min-w-0">
                        <Link to={`/app/opportunities/${opportunity.id}`} className="block truncate text-[12.5px] font-medium text-ink hover:text-accent">
                          {opportunity.title}
                        </Link>
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[10.5px] text-muted">
                          <span>{opportunity.organization || "Unknown organisation"}</span>
                          {opportunity.reference_number ? <><span>·</span><span>Ref: {opportunity.reference_number}</span></> : null}
                          <span>·</span>
                          <span className="flex items-center gap-0.5"><MapPin className="h-2.5 w-2.5" />{opportunity.location || "Location not published"}</span>
                          <span>·</span>
                          <span>{budgetLabel(opportunity.budget_min, opportunity.budget_max, opportunity.currency)}</span>
                          {opportunity.is_demo ? <Badge tone="warning">Sample</Badge> : null}
                        </div>
                      </div>
                    </div>
                    <div className="flex shrink-0 flex-wrap items-center gap-2">
                      <div className="text-right">
                        <p className="text-[11px] text-ink">{formatDate(opportunity.deadline)}</p>
                        <p className="text-[10px] text-muted">{deadlineLabel(opportunity.deadline)}</p>
                      </div>
                      <EligibilityBadge state={opportunity.eligibility} />
                      <StatusBadge status={opportunity.status} />
                      <div className="flex items-center gap-1">
                        <Button size="sm" variant="ghost" onClick={() => saveOpportunity.mutate(opportunity.id)} title="Save">
                          <Bookmark className="h-3.5 w-3.5" />
                        </Button>
                        <Button size="sm" variant="secondary" onClick={() => qualify.mutate(opportunity.id)} loading={qualify.isPending && qualify.variables === opportunity.id}>
                          Qualify
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => createProposal.mutate(opportunity.id)} title="Generate proposal">
                          <FileText className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="grid gap-3 p-4 sm:grid-cols-2">
                {((results.data?.items ?? []) as Opportunity[]).map((opportunity) => (
                  <div key={opportunity.id} className="flex flex-col rounded-lg border border-line p-3.5">
                    <div className="flex items-start justify-between gap-2">
                      <MatchScore score={opportunity.match_score} size="sm" />
                      <div className="flex flex-wrap justify-end gap-1">
                        <EligibilityBadge state={opportunity.eligibility} />
                        {opportunity.is_demo ? <Badge tone="warning">Sample</Badge> : null}
                      </div>
                    </div>
                    <Link to={`/app/opportunities/${opportunity.id}`} className="mt-2 line-clamp-2 text-[12.5px] font-medium leading-5 text-ink hover:text-accent">
                      {opportunity.title}
                    </Link>
                    <p className="mt-1 text-[11px] text-muted">{opportunity.organization}</p>
                    <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[10.5px] text-muted">
                      <span>{opportunity.category}</span>
                      <span>{budgetLabel(opportunity.budget_min, opportunity.budget_max, opportunity.currency)}</span>
                      <span>{deadlineLabel(opportunity.deadline)}</span>
                    </div>
                    <div className="mt-auto flex items-center justify-between gap-2 pt-3">
                      <a href={opportunity.source_url || "#"} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-[10.5px] text-muted hover:text-accent">
                        <ExternalLink className="h-3 w-3" /> {opportunity.source_name || "Source"}
                      </a>
                      <Button size="sm" variant="secondary" onClick={() => qualify.mutate(opportunity.id)}>Qualify</Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
            {(results.data?.total ?? 0) > 20 ? (
              <Pagination page={results.data?.page ?? page} pageSize={results.data?.page_size ?? 20} total={results.data?.total ?? 0} onPage={setPage} />
            ) : null}
          </Card>
        </div>
      </div>
    </div>
  );
}
