import { Fragment, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  ExternalLink,
  Pause,
  Play,
  Plus,
  RotateCcw,
  ShieldCheck,
  Trash2,
  Workflow as WorkflowIcon,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { del, get, post, put } from "@/lib/api";
import type {
  ApprovalRequest,
  AutomationJob,
  AutomationSummary,
  Workflow,
  WorkflowRun,
} from "@/lib/types";
import { cn, formatDateTime, relativeTime, titleCase } from "@/lib/utils";
import { PageHeader } from "@/components/app/page-header";
import { Button } from "@/components/ui/button";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { ConfirmDialog, Modal } from "@/components/ui/dialog";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { FormField, Input, Select, Textarea } from "@/components/ui/input";
import { Table, TableShell, TD, TH, THead, TR } from "@/components/ui/table";

interface Template {
  name: string;
  description: string;
  trigger: string;
  schedule: string;
  timezone?: string;
  actions: { type: string; days?: number; message?: string; limit?: number }[];
}

const ACTION_TYPES = [
  { key: "discover_tenders", label: "Discover procurement tenders (Olostep)" },
  { key: "discover_b2b_companies", label: "Discover B2B buyer accounts (Crustdata)" },
  { key: "qualify_opportunity", label: "Qualify & score open opportunities" },
  { key: "scan_deadlines", label: "Scan tender deadlines & create reminders" },
  { key: "identify_missing_requirements", label: "Identify missing certifications & documents" },
  { key: "proposal_approval", label: "Check pending proposal approvals" },
  { key: "create_follow_up_task", label: "Queue CRM lead follow-up tasks" },
  { key: "update_opportunity_statuses", label: "Archive expired unpursued opportunities" },
  { key: "generate_weekly_bd_report", label: "Compile Weekly BD Executive Report" },
  { key: "notify_dashboard", label: "Dispatch dashboard notification" },
];

const TIMEZONES = [
  "Asia/Kolkata",
  "UTC",
  "Asia/Singapore",
  "Asia/Dubai",
  "Europe/London",
  "America/New_York",
];

const EMPTY_WORKFLOW = {
  name: "",
  description: "",
  trigger: "schedule",
  schedule: "Every day at 09:00",
  timezone: "Asia/Kolkata",
  actionType: "scan_deadlines",
  days: "10",
  message: "",
  status: "draft",
  assignee_name: "",
};

type TabKey = "workflows" | "monitor" | "approvals";

export default function Automation() {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabKey>("workflows");
  const [editorOpen, setEditorOpen] = useState(false);
  const [editing, setEditing] = useState<Workflow | null>(null);
  const [draft, setDraft] = useState(EMPTY_WORKFLOW);
  const [deleteTarget, setDeleteTarget] = useState<Workflow | null>(null);
  const [expandedRun, setExpandedRun] = useState<string | null>(null);
  const [approvalFilter, setApprovalFilter] = useState<string>("pending");
  const [reviewComments, setReviewComments] = useState<Record<string, string>>({});

  const workflows = useQuery({
    queryKey: ["workflows"],
    queryFn: () =>
      get<{
        items: Workflow[];
        templates: Template[];
        actions: string[];
        summary: AutomationSummary;
      }>("/automation/workflows"),
  });

  const runs = useQuery({
    queryKey: ["workflow-runs"],
    queryFn: () => get<{ items: WorkflowRun[] }>("/automation/executions"),
  });

  const jobs = useQuery({
    queryKey: ["automation-jobs"],
    queryFn: () => get<{ items: AutomationJob[]; summary: AutomationSummary }>("/automation/jobs"),
  });

  const approvals = useQuery({
    queryKey: ["automation-approvals", approvalFilter],
    queryFn: () =>
      get<{ items: ApprovalRequest[]; counts: Record<string, number> }>(
        `/automation/approvals${approvalFilter ? `?status_filter=${approvalFilter}` : ""}`,
      ),
  });

  function refreshAll() {
    void queryClient.invalidateQueries({ queryKey: ["workflows"] });
    void queryClient.invalidateQueries({ queryKey: ["workflow-runs"] });
    void queryClient.invalidateQueries({ queryKey: ["automation-jobs"] });
    void queryClient.invalidateQueries({ queryKey: ["automation-approvals"] });
  }

  const save = useMutation({
    mutationFn: () => {
      const action = {
        type: draft.actionType,
        ...(draft.actionType === "scan_deadlines" ||
        draft.actionType === "create_follow_up_task" ||
        draft.actionType === "follow_up_leads"
          ? { days: Number(draft.days) || 7 }
          : {}),
        ...(draft.actionType === "notify_dashboard" || draft.actionType === "notify"
          ? { message: draft.message || "Workflow completed" }
          : {}),
      };
      const payload: Record<string, unknown> = {
        name: draft.name,
        description: draft.description,
        trigger: draft.trigger,
        schedule: draft.schedule,
        timezone: draft.timezone,
        status: draft.status,
        executor: "native",
        assignee_name: draft.assignee_name,
        actions: editing ? [action, ...editing.actions.slice(1)] : [action],
      };
      return editing
        ? put(`/automation/workflows/${editing.id}`, payload)
        : post("/automation/workflows", payload);
    },
    onSuccess: () => {
      toast.success(editing ? "Workflow updated" : "Workflow created");
      setEditorOpen(false);
      setEditing(null);
      setDraft(EMPTY_WORKFLOW);
      refreshAll();
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not save workflow"),
  });

  const runWorkflow = useMutation({
    mutationFn: ({ id, enqueue }: { id: string; enqueue?: boolean }) =>
      post<{ id?: string; status?: string; error?: string; queued?: boolean; job?: AutomationJob }>(
        `/automation/workflows/${id}/run${enqueue ? "?enqueue=true" : ""}`,
      ),
    onSuccess: (data) => {
      if (data.queued) {
        toast.success("Job queued for worker execution");
        setActiveTab("monitor");
      } else if (data.status === "completed") {
        toast.success("Workflow completed");
        if (data.id) setExpandedRun(data.id);
      } else {
        toast.error(data.error || "Workflow failed");
        if (data.id) setExpandedRun(data.id);
      }
      refreshAll();
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Workflow could not run"),
  });

  const retryRun = useMutation({
    mutationFn: (runId: string) => post<WorkflowRun>(`/automation/runs/${runId}/retry`),
    onSuccess: (data) => {
      if (data.status === "completed") toast.success("Retry succeeded");
      else toast.error(data.error || "Retry failed");
      refreshAll();
      setExpandedRun(data.id);
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not retry run"),
  });

  const cancelJob = useMutation({
    mutationFn: (jobId: string) => post<AutomationJob>(`/automation/jobs/${jobId}/cancel`),
    onSuccess: () => {
      toast.success("Queued job cancelled");
      refreshAll();
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not cancel job"),
  });

  const retryJob = useMutation({
    mutationFn: (jobId: string) => post<AutomationJob>(`/automation/jobs/${jobId}/retry`),
    onSuccess: () => {
      toast.success("Job re-queued");
      refreshAll();
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not retry job"),
  });

  const approveReq = useMutation({
    mutationFn: ({ id, comment }: { id: string; comment: string }) =>
      post(`/automation/approvals/${id}/approve`, { comment, execute_now: true }),
    onSuccess: () => {
      toast.success("Approval authorised and executed");
      refreshAll();
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not approve request"),
  });

  const rejectReq = useMutation({
    mutationFn: ({ id, comment }: { id: string; comment: string }) =>
      post(`/automation/approvals/${id}/reject`, { comment }),
    onSuccess: () => {
      toast.success("Approval request rejected");
      refreshAll();
    },
    onError: (error) => toast.error(error instanceof Error ? error.message : "Could not reject request"),
  });

  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: string; status: string }) =>
      put(`/automation/workflows/${id}`, { status }),
    onSuccess: () => {
      toast.success("Workflow status updated");
      refreshAll();
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => del(`/automation/workflows/${id}`),
    onSuccess: () => {
      toast.success("Workflow deleted");
      setDeleteTarget(null);
      refreshAll();
    },
  });

  function createFromTemplate(template: Template) {
    const first = template.actions[0];
    setEditing(null);
    setDraft({
      name: template.name,
      description: template.description,
      trigger: template.trigger,
      schedule: template.schedule,
      timezone: template.timezone || "Asia/Kolkata",
      actionType: first?.type ?? "scan_deadlines",
      days: String(first?.days ?? 10),
      message: first?.message ?? "",
      status: "draft",
      assignee_name: "",
    });
    setEditorOpen(true);
  }

  function editWorkflow(workflow: Workflow) {
    const first = workflow.actions[0] as { type?: string; days?: number; message?: string } | undefined;
    setEditing(workflow);
    setDraft({
      name: workflow.name,
      description: workflow.description,
      trigger: workflow.trigger,
      schedule: workflow.schedule,
      timezone: workflow.timezone || "Asia/Kolkata",
      actionType: first?.type ?? "scan_deadlines",
      days: String(first?.days ?? 10),
      message: first?.message ?? "",
      status: workflow.status,
      assignee_name: workflow.assignee_name ?? "",
    });
    setEditorOpen(true);
  }

  const items = workflows.data?.items ?? [];
  const summary = workflows.data?.summary ?? jobs.data?.summary;
  const approvalCounts = approvals.data?.counts ?? {};
  const pendingApprovalCount = summary?.pending_approvals ?? approvalCounts.pending ?? 0;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Automation Engine"
        description="Self-contained recurring workflows, background job queue and human approval governance."
        actions={
          <Button
            size="sm"
            variant="primary"
            onClick={() => {
              setEditing(null);
              setDraft(EMPTY_WORKFLOW);
              setEditorOpen(true);
            }}
          >
            <Plus className="h-3.5 w-3.5" /> New workflow
          </Button>
        }
      />

      {/* Native Engine KPI Summary */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Card className="p-3.5">
          <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-muted">Active workflows</p>
          <p className="mt-1 text-xl font-semibold text-ink">{summary?.active_workflows ?? items.filter((w) => w.status === "active").length}</p>
          <p className="mt-0.5 text-[11px] text-muted">{summary?.total_workflows ?? items.length} configured</p>
        </Card>
        <Card className="p-3.5">
          <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-muted">Queued / Running</p>
          <p className="mt-1 text-xl font-semibold text-ink">
            {(summary?.queued_jobs ?? 0) + (summary?.running_jobs ?? 0)}
          </p>
          <p className="mt-0.5 text-[11px] text-muted">{summary?.running_jobs ?? 0} running now</p>
        </Card>
        <Card className="p-3.5">
          <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-muted">Jobs completed</p>
          <p className="mt-1 text-xl font-semibold text-success">{summary?.completed_jobs ?? 0}</p>
          <p className="mt-0.5 text-[11px] text-muted">{summary?.failed_jobs ?? 0} failed</p>
        </Card>
        <button
          type="button"
          onClick={() => setActiveTab("approvals")}
          className="text-left"
        >
          <Card className={cn("p-3.5 transition-colors hover:border-accent/40", pendingApprovalCount > 0 && "border-warning/40 bg-warning/[0.03]")}>
            <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-muted">Pending approvals</p>
            <p className={cn("mt-1 text-xl font-semibold", pendingApprovalCount > 0 ? "text-warning" : "text-ink")}>
              {pendingApprovalCount}
            </p>
            <p className="mt-0.5 text-[11px] text-muted">Human sign-off gates</p>
          </Card>
        </button>
        <Card className="p-3.5">
          <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-muted">Next scheduled run</p>
          <p className="mt-1 truncate text-[13px] font-semibold text-ink">
            {summary?.next_scheduled_run ? relativeTime(summary.next_scheduled_run) : "On demand"}
          </p>
          <p className="mt-0.5 truncate text-[11px] text-muted">
            {summary?.next_scheduled_run ? formatDateTime(summary.next_scheduled_run) : "Activate a scheduled workflow"}
          </p>
        </Card>
      </div>

      {/* Native Engine Status Banner + Tab Bar */}
      <div className="flex flex-col gap-3 rounded-xl border border-line bg-panel p-3.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-start gap-2.5">
          <Cpu className="mt-0.5 h-4 w-4 shrink-0 text-success" />
          <div>
            <p className="text-[12.5px] font-medium text-ink">Native Autonomous Execution Engine active</p>
            <p className="text-[11.5px] text-muted">
              Workflows execute natively with database-backed job locking, automatic retries, timezone scheduling and human approvals.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-line bg-canvas p-1">
          {([
            { id: "workflows", label: "Workflows" },
            { id: "monitor", label: "Execution Monitor" },
            { id: "approvals", label: `Approval Centre${pendingApprovalCount > 0 ? ` (${pendingApprovalCount})` : ""}` },
          ] as { id: TabKey; label: string }[]).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                "rounded-md px-2.5 py-1 text-[11.5px] font-medium transition-colors",
                activeTab === tab.id ? "bg-panel text-ink shadow-xs" : "text-muted hover:text-ink",
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* TAB 1: WORKFLOWS & TEMPLATES */}
      {activeTab === "workflows" && (
        <>
          {workflows.isLoading ? (
            <div className="grid gap-3 lg:grid-cols-2">
              {Array.from({ length: 4 }).map((_, index) => (
                <Skeleton key={index} className="h-[160px]" />
              ))}
            </div>
          ) : workflows.isError ? (
            <ErrorState
              message={workflows.error instanceof Error ? workflows.error.message : "Could not load workflows."}
              onRetry={() => workflows.refetch()}
            />
          ) : items.length === 0 ? (
            <div className="surface">
              <EmptyState
                title="No workflows yet"
                description="Start from a native template below or build a custom BD workflow."
                icon={<WorkflowIcon />}
                action={
                  <Button size="sm" variant="primary" onClick={() => setEditorOpen(true)}>
                    Create workflow
                  </Button>
                }
              />
            </div>
          ) : (
            <div className="grid gap-3 lg:grid-cols-2">
              {items.map((workflow) => (
                <Card key={workflow.id} className="flex flex-col">
                  <div className="flex items-start justify-between gap-3 p-4">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <p className="truncate text-[13px] font-semibold text-ink">{workflow.name}</p>
                        <StatusBadge status={workflow.status} />
                      </div>
                      <p className="mt-1 text-[11.5px] leading-5 text-muted">{workflow.description}</p>
                    </div>
                    <Badge tone="neutral">{workflow.executor || "native"}</Badge>
                  </div>
                  <div className="grid grid-cols-3 gap-2 px-4">
                    <div className="rounded-md border border-line bg-canvas/40 px-2 py-1.5">
                      <p className="text-[9.5px] uppercase tracking-[0.05em] text-muted">Trigger</p>
                      <p className="truncate text-[11px] font-medium text-ink">{titleCase(workflow.trigger)}</p>
                    </div>
                    <div className="rounded-md border border-line bg-canvas/40 px-2 py-1.5">
                      <p className="text-[9.5px] uppercase tracking-[0.05em] text-muted">Schedule</p>
                      <p className="truncate text-[11px] font-medium text-ink">
                        {workflow.schedule || "On demand"}
                      </p>
                    </div>
                    <div className="rounded-md border border-line bg-canvas/40 px-2 py-1.5">
                      <p className="text-[9.5px] uppercase tracking-[0.05em] text-muted">Runs</p>
                      <p className="text-[11px] font-medium text-ink">{workflow.run_count}</p>
                    </div>
                  </div>
                  <div className="mt-2 px-4 text-[10.5px] text-muted">
                    Last run {workflow.last_run_at ? relativeTime(workflow.last_run_at) : "never"}
                    {workflow.next_run_at ? ` · Next ${relativeTime(workflow.next_run_at)}` : ""}
                    {workflow.timezone ? ` (${workflow.timezone})` : ""}
                    {workflow.assignee_name ? ` · Owner: ${workflow.assignee_name}` : ""}
                    {" · "}Actions:{" "}
                    {workflow.actions.map((action) => titleCase(String(action.type || ""))).join(" → ") || "none"}
                  </div>
                  <div className="mt-auto flex flex-wrap items-center gap-1.5 border-t border-line p-3">
                    <Button
                      size="sm"
                      variant="primary"
                      loading={runWorkflow.isPending && runWorkflow.variables?.id === workflow.id && !runWorkflow.variables?.enqueue}
                      onClick={() => runWorkflow.mutate({ id: workflow.id, enqueue: false })}
                    >
                      <Play className="h-3 w-3" /> Run now
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      loading={runWorkflow.isPending && runWorkflow.variables?.id === workflow.id && Boolean(runWorkflow.variables?.enqueue)}
                      onClick={() => runWorkflow.mutate({ id: workflow.id, enqueue: true })}
                    >
                      <Clock className="h-3 w-3" /> Queue job
                    </Button>
                    <Button size="sm" variant="secondary" onClick={() => editWorkflow(workflow)}>
                      Edit
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        setStatus.mutate({
                          id: workflow.id,
                          status: workflow.status === "active" ? "paused" : "active",
                        })
                      }
                    >
                      {workflow.status === "active" ? (
                        <>
                          <Pause className="h-3 w-3" /> Pause
                        </>
                      ) : (
                        <>
                          <Play className="h-3 w-3" /> Activate
                        </>
                      )}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="ml-auto text-danger hover:bg-danger/10"
                      onClick={() => setDeleteTarget(workflow)}
                    >
                      <Trash2 className="h-3 w-3" />
                    </Button>
                  </div>
                </Card>
              ))}
            </div>
          )}

          {workflows.data?.templates.length ? (
            <Card>
              <CardHeader
                title="Native workflow templates"
                description="Pre-built Indian MSME business development pipelines you can customise"
              />
              <div className="grid gap-2 p-4 sm:grid-cols-2 lg:grid-cols-3">
                {workflows.data.templates.map((template) => (
                  <button
                    key={template.name}
                    type="button"
                    onClick={() => createFromTemplate(template)}
                    className="rounded-lg border border-line bg-canvas/40 p-3 text-left transition-colors hover:border-accent/30 hover:bg-panel"
                  >
                    <p className="text-[12px] font-medium text-ink">{template.name}</p>
                    <p className="mt-0.5 text-[11px] leading-5 text-muted">{template.description}</p>
                    <p className="mt-1.5 text-[10px] text-muted">{template.schedule || "On demand"}</p>
                  </button>
                ))}
              </div>
            </Card>
          ) : null}
        </>
      )}

      {/* TAB 2: EXECUTION MONITOR (JOBS QUEUE + WORKFLOW RUN HISTORY) */}
      {activeTab === "monitor" && (
        <div className="space-y-4">
          <TableShell>
            <CardHeader
              title="Background Job Queue"
              description="Queued, retrying, running and completed worker jobs with idempotency and lease recovery"
            />
            {jobs.isLoading ? (
              <div className="space-y-2 p-4">
                {Array.from({ length: 4 }).map((_, index) => (
                  <Skeleton key={index} className="h-9" />
                ))}
              </div>
            ) : (jobs.data?.items ?? []).length === 0 ? (
              <EmptyState
                title="No queued jobs"
                description="Use 'Queue job' on any workflow to schedule it for the background worker."
              />
            ) : (
              <Table>
                <THead>
                  <tr>
                    <TH>Job</TH>
                    <TH>Type</TH>
                    <TH>Priority</TH>
                    <TH>Status</TH>
                    <TH>Attempts</TH>
                    <TH>Scheduled</TH>
                    <TH className="text-right">Controls</TH>
                  </tr>
                </THead>
                <tbody>
                  {(jobs.data?.items ?? []).map((job) => (
                    <TR key={job.id}>
                      <TD>
                        <p className="font-medium text-ink">{job.name}</p>
                        {job.last_error ? (
                          <p className="mt-0.5 max-w-md truncate text-[11px] text-danger">{job.last_error}</p>
                        ) : job.current_step ? (
                          <p className="mt-0.5 text-[11px] text-muted">{job.current_step}</p>
                        ) : null}
                      </TD>
                      <TD>
                        <Badge tone="neutral">{job.job_type}</Badge>
                      </TD>
                      <TD>
                        <span className="text-[11.5px] text-muted">P{job.priority}</span>
                      </TD>
                      <TD>
                        <StatusBadge status={job.status} />
                      </TD>
                      <TD>
                        <span className="text-[11.5px] text-muted">
                          {job.attempts}/{job.max_attempts}
                        </span>
                      </TD>
                      <TD>
                        <span className="text-[11.5px] text-muted">
                          {job.scheduled_at ? formatDateTime(job.scheduled_at) : "Immediate"}
                        </span>
                      </TD>
                      <TD className="text-right">
                        <div className="flex justify-end gap-1.5">
                          {(job.status === "queued" || job.status === "retrying") && (
                            <Button
                              size="sm"
                              variant="ghost"
                              loading={cancelJob.isPending && cancelJob.variables === job.id}
                              onClick={() => cancelJob.mutate(job.id)}
                            >
                              Cancel
                            </Button>
                          )}
                          {(job.status === "failed" || job.status === "cancelled") && (
                            <Button
                              size="sm"
                              variant="secondary"
                              loading={retryJob.isPending && retryJob.variables === job.id}
                              onClick={() => retryJob.mutate(job.id)}
                            >
                              <RotateCcw className="h-3 w-3" /> Retry
                            </Button>
                          )}
                        </div>
                      </TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
            )}
          </TableShell>

          <TableShell>
            <CardHeader
              title="Workflow execution history"
              description="Every workflow execution with duration, status and step-by-step audit log"
            />
            {runs.isLoading ? (
              <div className="space-y-2 p-4">
                {Array.from({ length: 4 }).map((_, index) => (
                  <Skeleton key={index} className="h-9" />
                ))}
              </div>
            ) : (runs.data?.items ?? []).length === 0 ? (
              <EmptyState title="No executions yet" description="Run a workflow to see its execution log." />
            ) : (
              <Table>
                <THead>
                  <tr>
                    <TH></TH>
                    <TH>Workflow</TH>
                    <TH>Engine</TH>
                    <TH>Trigger</TH>
                    <TH>Status</TH>
                    <TH>Duration</TH>
                    <TH>Started</TH>
                  </tr>
                </THead>
                <tbody>
                  {(runs.data?.items ?? []).map((run) => (
                    <Fragment key={run.id}>
                      <TR
                        onClick={() => setExpandedRun(expandedRun === run.id ? null : run.id)}
                        className="cursor-pointer"
                      >
                        <TD className="w-6">
                          {expandedRun === run.id ? (
                            <ChevronDown className="h-3.5 w-3.5 text-muted" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5 text-muted" />
                          )}
                        </TD>
                        <TD>
                          <span className="font-medium text-ink">{run.workflow_name}</span>
                        </TD>
                        <TD>
                          <Badge tone="neutral">{run.executor || "native"}</Badge>
                        </TD>
                        <TD>
                          <span className="text-[11.5px] text-muted">{titleCase(run.trigger)}</span>
                        </TD>
                        <TD>
                          <StatusBadge status={run.status} />
                        </TD>
                        <TD>
                          <span className="text-[11.5px] text-muted">{run.duration_ms}ms</span>
                        </TD>
                        <TD>
                          <span className="text-[11.5px] text-muted">{formatDateTime(run.created_at)}</span>
                        </TD>
                      </TR>
                      {expandedRun === run.id ? (
                        <tr>
                          <td colSpan={7} className="bg-canvas/40 px-4 py-3">
                            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                              {run.error ? (
                                <p className="text-[11.5px] text-danger">{run.error}</p>
                              ) : (
                                <span className="text-[11px] text-muted">
                                  {run.result_summary || "Execution step log"}
                                  {run.job_id ? ` · Job ${run.job_id.slice(0, 8)}` : ""}
                                </span>
                              )}
                              {run.status === "failed" ? (
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  loading={retryRun.isPending && retryRun.variables === run.id}
                                  onClick={() => retryRun.mutate(run.id)}
                                >
                                  <RotateCcw className="h-3 w-3" /> Retry
                                </Button>
                              ) : null}
                            </div>
                            <ol className="space-y-1">
                              {run.log.map((entry, index) => (
                                <li key={index} className="flex items-start gap-2 text-[11px]">
                                  <span
                                    className={cn(
                                      "mt-1 h-1.5 w-1.5 shrink-0 rounded-full",
                                      entry.status === "failed"
                                        ? "bg-danger"
                                        : entry.status === "skipped"
                                          ? "bg-warning"
                                          : "bg-success",
                                    )}
                                  />
                                  <span className="text-ink">{entry.name}</span>
                                  {entry.detail ? <span className="text-muted">— {entry.detail}</span> : null}
                                </li>
                              ))}
                            </ol>
                            {run.log.length === 0 ? (
                              <p className="text-[11px] text-muted">No log entries recorded.</p>
                            ) : null}
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  ))}
                </tbody>
              </Table>
            )}
          </TableShell>
        </div>
      )}

      {/* TAB 3: APPROVAL CENTRE */}
      {activeTab === "approvals" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              {[
                { key: "pending", label: "Pending" },
                { key: "executed", label: "Executed" },
                { key: "rejected", label: "Rejected" },
                { key: "", label: "All" },
              ].map((pill) => (
                <button
                  key={pill.key || "all"}
                  type="button"
                  onClick={() => setApprovalFilter(pill.key)}
                  className={cn(
                    "rounded-full border px-3 py-1 text-[11.5px] font-medium transition-colors",
                    approvalFilter === pill.key
                      ? "border-accent bg-accent/10 text-ink"
                      : "border-line bg-panel text-muted hover:text-ink",
                  )}
                >
                  {pill.label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-1.5 text-[11px] text-muted">
              <ShieldCheck className="h-3.5 w-3.5 text-success" />
              External communications &amp; submissions remain blocked until human sign-off.
            </div>
          </div>

          {approvals.isLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 3 }).map((_, idx) => (
                <Skeleton key={idx} className="h-32" />
              ))}
            </div>
          ) : (approvals.data?.items ?? []).length === 0 ? (
            <div className="surface">
              <EmptyState
                title="No approval requests in this view"
                description="Sensitive actions queued by autonomous agents will appear here for manager or owner verification."
                icon={<ShieldCheck />}
              />
            </div>
          ) : (
            <div className="space-y-3">
              {(approvals.data?.items ?? []).map((req) => (
                <Card key={req.id} className="p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-[13px] font-semibold text-ink">{req.title}</p>
                        <StatusBadge status={req.status} />
                        <Badge tone="neutral">{titleCase(req.action_type)}</Badge>
                      </div>
                      {req.reason ? (
                        <p className="mt-1 text-[11.5px] leading-5 text-muted">{req.reason}</p>
                      ) : null}
                      <p className="mt-1 text-[10.5px] text-muted">
                        Requested by {req.requested_by || "Automation Engine"} ·{" "}
                        {req.requested_at ? formatDateTime(req.requested_at) : ""}
                        {req.expires_at ? ` · Expires ${relativeTime(req.expires_at)}` : ""}
                      </p>
                    </div>
                    <span className="rounded border border-line bg-canvas px-2 py-0.5 font-mono text-[10px] text-muted">
                      SHA256 {req.payload_hash.slice(0, 10)}
                    </span>
                  </div>

                  <div className="mt-3 grid gap-3 lg:grid-cols-2">
                    <div className="rounded-lg border border-line bg-canvas/50 p-3">
                      <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-muted">
                        Proposed Payload
                      </p>
                      <pre className="mt-1.5 overflow-x-auto text-[11px] leading-5 text-ink">
                        {JSON.stringify(req.proposed_payload, null, 2)}
                      </pre>
                    </div>
                    <div className="space-y-2 rounded-lg border border-line bg-canvas/50 p-3">
                      <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-muted">
                        Risks &amp; Evidence
                      </p>
                      {req.risks.length > 0 ? (
                        <ul className="space-y-1 text-[11px] text-warning">
                          {req.risks.map((risk, idx) => (
                            <li key={idx}>• {risk}</li>
                          ))}
                        </ul>
                      ) : (
                        <p className="text-[11px] text-muted">No special risk warnings attached.</p>
                      )}
                      {req.evidence_links.length > 0 && (
                        <div className="flex flex-wrap gap-2 pt-1">
                          {req.evidence_links.map((ev, idx) => (
                            <a
                              key={idx}
                              href={ev.url || "#"}
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-accent hover:underline"
                            >
                              {ev.label || "View evidence"} <ExternalLink className="h-3 w-3" />
                            </a>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>

                  {req.status === "pending" ? (
                    <div className="mt-3 flex flex-col gap-2 border-t border-line pt-3 sm:flex-row sm:items-center">
                      <Input
                        value={reviewComments[req.id] ?? ""}
                        onChange={(e) =>
                          setReviewComments({ ...reviewComments, [req.id]: e.target.value })
                        }
                        placeholder="Optional review note (recorded in audit log)..."
                        className="sm:flex-1"
                      />
                      <div className="flex items-center gap-2">
                        <Button
                          size="sm"
                          variant="primary"
                          loading={approveReq.isPending && approveReq.variables?.id === req.id}
                          onClick={() =>
                            approveReq.mutate({ id: req.id, comment: reviewComments[req.id] ?? "" })
                          }
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" /> Approve &amp; Execute
                        </Button>
                        <Button
                          size="sm"
                          variant="danger"
                          loading={rejectReq.isPending && rejectReq.variables?.id === req.id}
                          onClick={() =>
                            rejectReq.mutate({ id: req.id, comment: reviewComments[req.id] ?? "" })
                          }
                        >
                          <XCircle className="h-3.5 w-3.5" /> Reject
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <div className="mt-3 border-t border-line pt-2 text-[11px] text-muted">
                      Reviewed by <span className="font-medium text-ink">{req.reviewed_by || "Manager"}</span>
                      {req.reviewed_at ? ` on ${formatDateTime(req.reviewed_at)}` : ""}
                      {req.review_comment ? ` — “${req.review_comment}”` : ""}
                    </div>
                  )}
                </Card>
              ))}
            </div>
          )}
        </div>
      )}

      {/* WORKFLOW EDITOR MODAL */}
      <Modal
        open={editorOpen}
        onClose={() => {
          setEditorOpen(false);
          setEditing(null);
        }}
        title={editing ? "Edit workflow" : "Create workflow"}
        description="Define a trigger, timezone-aware schedule and native action."
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setEditorOpen(false);
                setEditing(null);
              }}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={!draft.name.trim()}
              loading={save.isPending}
              onClick={() => save.mutate()}
            >
              {editing ? "Save workflow" : "Create workflow"}
            </Button>
          </>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="Workflow name" className="sm:col-span-2">
            <Input
              value={draft.name}
              onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              placeholder="Tender deadline reminder"
            />
          </FormField>
          <FormField label="Description" className="sm:col-span-2">
            <Textarea
              value={draft.description}
              onChange={(event) => setDraft({ ...draft, description: event.target.value })}
              placeholder="What should this workflow do and why?"
            />
          </FormField>
          <FormField label="Trigger">
            <Select
              value={draft.trigger}
              onChange={(event) => setDraft({ ...draft, trigger: event.target.value })}
            >
              {["schedule", "event", "manual"].map((trigger) => (
                <option key={trigger} value={trigger}>
                  {titleCase(trigger)}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Schedule">
            <Input
              value={draft.schedule}
              onChange={(event) => setDraft({ ...draft, schedule: event.target.value })}
              placeholder="Every day at 09:00"
            />
          </FormField>
          <FormField label="Timezone">
            <Select
              value={draft.timezone}
              onChange={(event) => setDraft({ ...draft, timezone: event.target.value })}
            >
              {TIMEZONES.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Status">
            <Select
              value={draft.status}
              onChange={(event) => setDraft({ ...draft, status: event.target.value })}
            >
              {["draft", "active", "paused"].map((status) => (
                <option key={status} value={status}>
                  {titleCase(status)}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label="Primary action" className="sm:col-span-2">
            <Select
              value={draft.actionType}
              onChange={(event) => setDraft({ ...draft, actionType: event.target.value })}
            >
              {ACTION_TYPES.map((action) => (
                <option key={action.key} value={action.key}>
                  {action.label}
                </option>
              ))}
              {!ACTION_TYPES.some((a) => a.key === draft.actionType) && (
                <option value={draft.actionType}>{titleCase(draft.actionType)}</option>
              )}
            </Select>
          </FormField>
          {draft.actionType === "scan_deadlines" ||
          draft.actionType === "create_follow_up_task" ||
          draft.actionType === "follow_up_leads" ? (
            <FormField label="Look-ahead window (days)">
              <Input
                inputMode="numeric"
                value={draft.days}
                onChange={(event) =>
                  setDraft({ ...draft, days: event.target.value.replace(/\D/g, "") })
                }
              />
            </FormField>
          ) : null}
          {draft.actionType === "notify_dashboard" || draft.actionType === "notify" ? (
            <FormField label="Notification message" className="sm:col-span-2">
              <Input
                value={draft.message}
                onChange={(event) => setDraft({ ...draft, message: event.target.value })}
                placeholder="Proposal awaiting approval"
              />
            </FormField>
          ) : null}
          <FormField label="Workflow owner" className="sm:col-span-2">
            <Input
              value={draft.assignee_name}
              onChange={(event) => setDraft({ ...draft, assignee_name: event.target.value })}
              placeholder="Ananya Deshpande"
            />
          </FormField>
          <p className="text-[11px] leading-5 text-muted sm:col-span-2">
            Executed natively by the OpportunityOS worker with retry recovery and Approval Centre enforcement for external actions.
          </p>
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
        title="Delete this workflow?"
        description={
          deleteTarget
            ? `“${deleteTarget.name}” and its schedule will be removed. Execution history is retained.`
            : ""
        }
        confirmLabel="Delete workflow"
        destructive
        loading={remove.isPending}
      />
    </div>
  );
}
