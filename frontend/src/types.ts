export type Box = [number, number, number, number];
export type Decision = "approve" | "partial" | "reject" | "query";

export interface User {
  id: string;
  email: string;
  name: string;
  role: string;
}

export interface Paged<T> {
  items: T[];
  total: number;
}

export interface ClaimRow {
  id: string;
  claim_ref: string;
  policy_number: string;
  source: string;
  status: "queued" | "processing" | "ready" | "failed" | "decided";
  error: string | null;
  received_at: string;
  ready_at: string | null;
  decided_at: string | null;
  patient_name: string | null;
  diagnosis: string | null;
  hospital: string | null;
  plan: string | null;
  decision: Decision | null;
  payable_amount: number | null;
  total_billed: number | null;
  claim_type: string | null;
  fraud_flags: string[];
  final_decision: Decision | null;
  final_amount: number | null;
  is_override: boolean | null;
  core_status: string | null;
  documents: number;
  documents_done: number;
}

export interface ResolvedField {
  value: string;
  page_id: string | null;
  box: Box | null;
  confidence: number;
  note: string;
}

export interface PageField {
  value: string;
  box: Box;
  confidence: number;
  source: string;
}

export interface BillItem {
  description: string;
  amount: number;
  box: Box;
  confidence: number;
}

export interface ClaimPage {
  id: string;
  number: number;
  doc_type: string;
  data: { fields: Record<string, PageField>; items: BillItem[] };
  reader: string;
  issues: string[];
  image_url: string | null;
  duration_ms: number;
  file_name: string;
}

export interface LineResult {
  description: string;
  category: string;
  billed: number;
  payable: number;
  reason: string;
  clause: string;
}

export interface Step {
  code: string;
  clause: string;
  before: number;
  after: number;
  reason: string;
}

export interface Signal {
  flag: string;
  detail: string;
  page_ids: string[];
  clause: string;
}

export interface Citation {
  clause: string;
  quote: string;
  explanation?: string;
  point?: string;
}

export interface Adjudication {
  id: string;
  result: {
    ruleset_version: string;
    claim_type: string;
    decision: Decision;
    payable_amount: number;
    total_billed: number;
    lines: LineResult[];
    steps: Step[];
    clauses: string[];
    reason: string;
    copay_percent: number;
    notes: string[];
  };
  signals: Signal[];
  created_at: string;
  explanation_source: string | null;
  explanation: { clauses: Citation[]; review_points: Citation[] } | null;
}

export interface OfficerDecision {
  id: string;
  decision: Decision;
  payable_amount: number;
  reason: string;
  officer: string;
  is_override: boolean;
  created_at: string;
  core_status: string | null;
  reference_number: string | null;
  last_error: string | null;
}

export interface AuditEntry {
  id?: number;
  claim_id?: string | null;
  claim_ref?: string | null;
  actor: string;
  action: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface ClaimDetail {
  claim: {
    id: string;
    claim_ref: string;
    policy_number: string;
    status: ClaimRow["status"];
    error: string | null;
    network: boolean | null;
    network_source: string | null;
    source: string;
    received_at: string;
    record: {
      fields: Record<string, ResolvedField>;
      lines: (BillItem & { page_id: string })[];
      printed_total: number | null;
      missing: string[];
    } | null;
  };
  policy: {
    policy_number: string;
    plan: string;
    member_name: string;
    age: number;
    gender: string;
    date_of_birth: string;
    sum_insured: number;
    first_policy_start: string;
  } | null;
  documents: { id: string; file_name: string; status: string; error: string | null }[];
  pages: ClaimPage[];
  adjudication: Adjudication | null;
  decisions: OfficerDecision[];
  audit: AuditEntry[];
  clauses: Record<string, string>;
}
