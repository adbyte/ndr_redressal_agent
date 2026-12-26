export type RangeInfo = {
  key: string;
  label: string;
  start: string | null;
  end: string | null;
  timezone: string;
};

export type MetricStatus = "actual" | "estimated" | "unavailable";

export type MetricMeta = {
  value: number | string | null;
  status: MetricStatus;
  time_range: string;
  definition: string;
};

export type CostComponent = {
  key: string;
  label: string;
  rate_inr: number | null;
  unit: string;
  quantity: number;
  basis: string;
  assumption: string;
  configured: boolean;
  cost_inr: number | null;
};

export type CostSummary = {
  components: CostComponent[];
  configured_components: number;
  total_component_count: number;
  total_cost_inr: number | null;
  verified_rescued: number;
  cost_per_verified_rescue_inr: number | null;
  cost_per_verified_rescue_status: string;
  status: string;
  formula: string;
  note: string;
  contacted: number;
  outbound_messages: number;
  human_reviews: number;
  tms_requests: number;
  retries: number;
  actions: number;
  benchmark: {
    amount_inr: number;
    is_review_benchmark: boolean;
    exceeded: boolean | null;
    note: string;
  };
};

export type Overview = {
  range: RangeInfo;
  total_open_ndrs: number;
  total_ndrs: number;
  contacted: number;
  responded: number;
  customer_response_rate: number | null;
  resolved: number;
  recovery_actions_completed: number;
  verified_rescued: number;
  rescued: number;
  rescued_percent: number;
  human_handoffs: number;
  pending_human: number;
  median_time_to_resolve_seconds: number | null;
  reattempt_success_percent: number | null;
  cost_per_rescued_inr: number | null;
  cost_per_verified_rescue_inr: number | null;
  opt_out_count: number;
  failed_actions: number;
  unknown_actions: number;
  definitions: Record<string, string>;
  metric_metadata: Record<string, MetricMeta>;
  cost: CostSummary;
  generated_at: string;
  channel_mode: string;
  channel_note: string;
};

export type ReasonRow = {
  reason_code: string;
  count: number;
  share_percent: number;
  open_count: number;
  verified_rescued: number;
};

export type Reasons = {
  reasons: ReasonRow[];
  total: number;
  range: RangeInfo;
};

export type ActionOutcomeRow = {
  action_type: string;
  label: string;
  status: string;
  count: number;
};

export type LanguageRow = {
  language: string;
  contacted: number;
  responded: number;
  resolved: number;
  verified_rescued: number;
  response_rate_percent: number | null;
  rescue_rate_percent: number | null;
};

export type VolumePoint = { date: string; total: number; open: number };

export type TrendPoint = {
  date: string;
  total: number;
  [key: string]: string | number;
};

export type Outcomes = {
  action_outcomes: ActionOutcomeRow[];
  funnel: Array<{ stage: string; value: number }>;
  by_language: LanguageRow[];
  volume_over_time: VolumePoint[];
  failure_and_handoff_trends: TrendPoint[];
  range: RangeInfo;
  definitions: Record<string, string>;
};

export type TimelineEvent = {
  id: number;
  event_type: string;
  detail: Record<string, unknown>;
  created_at: string;
};

export type Message = {
  id: number;
  role: string;
  actor: string;
  text: string;
  created_at: string;
};

export type ActionSummary = {
  id: number;
  awb: string;
  conversation_id: string;
  action_type: string;
  status: string;
  status_label: string;
  payload: Record<string, unknown>;
  response: Record<string, unknown>;
  idempotency_key_masked: string;
  tms_response_status: string;
  reconciliation: string;
  timeline_verified: boolean | null;
  actor: string;
  policy_result: string;
  created_at: string;
  completed_at: string | null;
};

export type ConversationSummary = {
  id: string;
  awb: string;
  source_ndr_id: string | null;
  language: string;
  status: string;
  phase: string;
  human_takeover: boolean;
  opted_out: boolean;
  reminder_count: number;
  pending_action_type: string | null;
  missing_fields: string[];
  created_at: string;
  resolved_at: string | null;
  last_message: Message | null;
};

export type ConversationDetail = ConversationSummary & {
  messages: Message[];
  pending_action: Record<string, unknown> | null;
  pending_confirmation: boolean;
  extracted_intent: {
    intent: string | null;
    language: string;
    pending: Record<string, unknown> | null;
    missing_fields: string[];
  };
  workflow: {
    status: string;
    phase: string;
    language: string;
    human_takeover: boolean;
    reminder_count: number;
    next_reminder_at: string | null;
    opted_out: boolean;
  };
  next_reminder_at: string | null;
  last_customer_message_at: string | null;
  last_agent_message_at: string | null;
  actions: ActionSummary[];
  tms_action_history: ActionSummary[];
  decision_trace?: TimelineEvent[];
  timeline?: TimelineEvent[];
  shipment?: ShipmentInfo;
};

export type ShipmentInfo = {
  awb: string;
  awb_masked?: string;
  ndr_id: string | null;
  brand: string;
  reason_code: string;
  city: string;
  attempt_no: number | null;
  attempted_at?: string | null;
  language: string;
  status: string;
  assigned_operator: string | null;
  ndr_age_seconds?: number;
  conversation_id?: string | null;
  conversation_status?: string | null;
  needs_human?: boolean;
  human_takeover?: boolean;
  opted_out?: boolean;
  recovery_status?: string;
  outcome?: string | null;
  action_status?: string | null;
  suppressed?: boolean;
  created_at?: string;
};

export type ShipmentRow = ShipmentInfo & {
  awb_masked: string;
  ndr_age_seconds: number;
  created_at: string;
  updated_at: string;
};

export type ShipmentPage = {
  items: ShipmentRow[];
  count: number;
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
};

export type ShipmentDetail = {
  shipment: ShipmentInfo & ShipmentRow;
  recovery_status: string;
  conversations: ConversationDetail[];
  actions: ActionSummary[];
  timeline: TimelineEvent[];
};

export type ConversationPage = {
  items: ConversationSummary[];
  count: number;
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
};

export type ActionPage = {
  items: ActionSummary[];
  count: number;
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
};

export type OpsConfig = {
  reasons: string[];
  brands: string[];
  languages: string[];
  statuses: string[];
  conversation_statuses: string[];
  outcomes: string[];
  actions: string[];
  action_statuses: string[];
  cost_rates: Record<string, number | null>;
  channel_mode: string;
  eval_enabled: boolean;
  tms_base_url: string;
  environment: string;
  llm?: {
    mode: string;
    local_model: string | null;
    local_configured: boolean;
    hosted_model: string;
    hosted_configured: boolean;
    min_confidence: number;
    max_clarification_attempts: number;
    pii_boundary: string;
    prompt_version: string;
  };
};

export type TmsHealth = {
  service: string;
  status: string;
  last_success_at: string | null;
  last_attempt_at: string | null;
  last_error: string | null;
  detail: Record<string, unknown>;
  configured: boolean;
  encryption_configured: boolean;
  base_url: string;
  rate_limit_per_minute: number;
  max_retries: number;
  timeout_seconds: number;
  webhook_secret_configured: boolean;
  runtime_metrics: {
    counters: Record<string, number>;
    labeled: Record<string, Record<string, number>>;
  };
  checked_at: string;
};

export type DemoScenario = {
  id: string;
  title: string;
  description: string;
  mode: "live_sandbox" | "fixture_simulated";
  label: string;
  reason_code: string;
  language: string;
  turns: string[];
  reminder: boolean;
};

export type DemoStep = {
  customer_message: string | null;
  assistant_messages: string[];
  language: string;
  phase?: string;
  status?: string;
  reminder_sent?: boolean;
  pending_action?: Record<string, unknown> | null;
  missing_fields?: string[];
  actions?: ActionSummary[];
  new_timeline_events: TimelineEvent[];
};

export type DemoRun = {
  scenario_id: string;
  title: string;
  description: string;
  mode: string;
  label: string;
  awb: string;
  ndr_id: string | null;
  conversation_id: string;
  initial_message: string | null;
  steps: DemoStep[];
  final_state: {
    status: string;
    phase: string;
    language: string;
    opted_out: boolean;
    human_takeover: boolean;
    reminder_count: number;
    pending_action: Record<string, unknown> | null;
    missing_fields: string[];
  };
  actions: ActionSummary[];
  timeline: TimelineEvent[];
  messages: Message[];
  shipment: {
    awb: string;
    brand: string;
    reason_code: string | null;
    city: string;
    status: string | null;
  };
};
