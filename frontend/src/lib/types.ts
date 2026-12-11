export type Role = "viewer" | "member" | "admin" | "owner";

export interface User {
  id: string;
  email: string;
  full_name: string;
  last_workspace_id: string | null;
  created_at: string;
}

export interface Workspace {
  id: string;
  name: string;
  ai_enabled: boolean;
  role: Role;
  created_at: string;
}

export interface Member {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  created_at: string;
}

export interface AuditEvent {
  id: string;
  action: string;
  actor: string | null;
  target_type: string;
  target_id: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface Usage {
  ai_requests_today: number;
  ai_requests_per_day: number;
  runs_today: number;
}

export interface ActionInfo {
  action: StepAction;
  label: string;
  needs: ("selector" | "value")[];
  assertion: boolean;
}

export interface Meta {
  ai: { configured: boolean; provider: string | null; model: string | null; available_providers: string[]; message: string };
  browsers: string[];
  actions: ActionInfo[];
  verification: { path: string; allowlist_enabled: boolean };
  limits: Record<string, number>;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
  counts: Record<string, number>;
}

export type Priority = "low" | "medium" | "high" | "critical";
export type Category = "positive" | "negative" | "boundary" | "validation" | "regression" | "edge" | "functional" | "security" | "ui";
export type CaseStatus = "draft" | "ready" | "deprecated";
export type ResultStatus = "passed" | "failed" | "error" | "skipped" | "timed_out";
export type RunStatus = "queued" | "running" | "passed" | "failed" | "error" | "cancelled" | "timed_out";

export interface Requirement {
  id: string;
  key: string;
  title: string;
  kind: "user_story" | "functional" | "acceptance" | "description";
  body: string;
  acceptance_criteria: string;
  priority: Priority;
  case_count: number;
  created_at: string;
  updated_at: string;
}

export type StepAction =
  | "goto"
  | "click"
  | "hover"
  | "fill"
  | "press"
  | "select"
  | "check"
  | "uncheck"
  | "wait_for"
  | "wait"
  | "expect_visible"
  | "expect_hidden"
  | "expect_text"
  | "expect_value"
  | "expect_url"
  | "expect_title"
  | "expect_count"
  | "screenshot";

export interface AutomationStep {
  action: StepAction;
  selector?: string;
  value?: string;
  match?: "contains" | "equals";
  state?: "visible" | "hidden" | "attached" | "detached";
  timeout_ms?: number;
  description?: string;
}

export interface ManualStep {
  action: string;
  expected: string;
}

export interface TestCase {
  id: string;
  key: string;
  title: string;
  description: string;
  preconditions: string;
  steps: ManualStep[];
  expected_result: string;
  priority: Priority;
  category: Category;
  tags: string[];
  status: CaseStatus;
  source: "manual" | "ai" | "rules";
  requirement_id: string | null;
  requirement_key: string | null;
  automation: AutomationStep[] | null;
  automation_reviewed: boolean;
  last_result: ResultStatus | null;
  last_run_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface CaseList {
  total: number;
  items: TestCase[];
  tags: string[];
}

export interface DraftCase {
  title: string;
  description: string;
  preconditions: string;
  steps: ManualStep[];
  expected_result: string;
  priority: Priority;
  category: Category;
  tags: string[];
  automation: AutomationStep[] | null;
}

export interface Generation {
  requirement_id: string;
  source: "ai" | "rules";
  provider: string;
  model: string;
  warnings: string[];
  notice: string;
  cases: DraftCase[];
}

export interface Suite {
  id: string;
  name: string;
  description: string;
  case_ids: string[];
  case_count: number;
  created_at: string;
  updated_at: string;
}

export interface Variable {
  name: string;
  value: string;
  secret: boolean;
  is_set?: boolean;
  needs_reentry?: boolean;
}

export interface Environment {
  id: string;
  name: string;
  kind: "demo" | "url";
  base_url: string;
  extra_hosts: string[];
  browser: string;
  viewport_width: number;
  viewport_height: number;
  step_timeout_ms: number;
  test_timeout_seconds: number;
  variables: Variable[];
  verified: boolean;
  verified_host: string | null;
  verified_at: string | null;
  verification_method: string | null;
  created_at: string;
}

export interface Run {
  id: string;
  name: string;
  suite_id: string | null;
  environment_id: string | null;
  environment_name: string;
  browser: string;
  status: RunStatus;
  stage: string;
  total: number;
  completed: number;
  passed: number;
  failed: number;
  errored: number;
  skipped: number;
  pass_rate: number | null;
  duration_ms: number | null;
  error: string;
  runner_log: string[];
  cancel_requested: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  project_id?: string;
  project_name?: string;
}

export interface ResultSummary {
  id: string;
  run_id: string;
  test_case_id: string | null;
  case_key: string;
  case_title: string;
  status: ResultStatus;
  duration_ms: number;
  error_type: string;
  error_message: string;
  failed_step: number | null;
  screenshot_id: string | null;
  created_at: string;
}

export interface RunDetail extends Run {
  project_id: string;
  results: ResultSummary[];
  cases: { key: string; title: string }[];
}

export interface StepLogEntry {
  index: number;
  action: string;
  detail?: string;
  description?: string;
  status: "passed" | "failed" | "skipped";
  duration_ms?: number;
  error?: string;
  note?: string;
}

export interface Analysis {
  id: string;
  result_id: string;
  evidence: Record<string, unknown> & {
    status?: string;
    error_type?: string;
    error_message?: string;
    failed_step?: StepLogEntry | null;
    console_errors?: { type: string; text: string }[];
    blocked_requests?: string[];
    final_url?: string;
  };
  hypothesis: {
    summary: string;
    root_cause: string;
    reproduction_steps: string[];
    suggested_fix: string;
    confidence: "low" | "medium" | "high";
    category: string;
  };
  source: "rules" | "ai";
  provider: string;
  model: string;
  warnings: string[];
  created_at: string;
}

export interface ResultDetail extends ResultSummary {
  step_log: StepLogEntry[];
  console_log: { type: string; text: string }[];
  blocked_requests: string[];
  final_url: string;
  automation: AutomationStep[];
  project_id: string | null;
  run: Run | null;
  screenshots: { id: string; label: string }[];
  analyses: Analysis[];
  history: { id: string; status: ResultStatus; duration_ms: number; created_at: string; run_id: string }[];
}

export type Severity = "low" | "medium" | "high" | "critical";
export type BugStatus = "open" | "in_progress" | "resolved" | "closed";

export interface Bug {
  id: string;
  key: string;
  project_id: string;
  result_id: string | null;
  title: string;
  description: string;
  steps_to_reproduce: string[];
  expected_behaviour: string;
  actual_behaviour: string;
  environment: string;
  error_logs: string;
  screenshot_ids: string[];
  severity: Severity;
  suggested_fix: string;
  suggested_fix_is_hypothesis: boolean;
  status: BugStatus;
  created_at: string;
  updated_at: string;
}

export interface Dashboard {
  window_days: number;
  cases: { total: number; automated: number; last_passed: number; last_failed: number; never_run: number };
  results: {
    total: number;
    passed: number;
    failed: number;
    errored: number;
    skipped: number;
    pass_rate: number | null;
    avg_test_ms: number | null;
  };
  runs: { count: number; avg_duration_ms: number | null };
  open_bugs: number;
  trend: { date: string; passed: number; failed: number; errored: number }[];
  top_failures: { key: string; title: string; failures: number }[];
  recent_runs: Run[];
}
