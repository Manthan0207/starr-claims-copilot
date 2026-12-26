const rupee = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const dateTime = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });
const dateOnly = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium" });

export const money = (value: number | null | undefined) => (value == null ? "–" : rupee.format(value));
export const when = (value: string | null | undefined) => (value ? dateTime.format(new Date(value)) : "–");
export const day = (value: string | null | undefined) => (value ? dateOnly.format(new Date(value)) : "–");

export function words(value: string): string {
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function duration(seconds: number | null | undefined): string {
  if (seconds == null) return "–";
  if (seconds < 90) return `${Math.round(seconds)} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  if (seconds < 172800) return `${(seconds / 3600).toFixed(1)} h`;
  return `${(seconds / 86400).toFixed(1)} days`;
}

export const DECISIONS: Record<string, string> = {
  approve: "Approve",
  partial: "Part payment",
  reject: "Reject",
  query: "Needs review",
};

export const CLAIM_TYPES: Record<string, string> = { inpatient: "Inpatient", daycare: "Day-care" };

export const FLAGS: Record<string, string> = {
  duplicate_bill: "Duplicate bill",
  impossible_dates: "Impossible dates",
  total_mismatch: "Total mismatch",
  name_age_mismatch: "Name or age mismatch",
};

export const STEPS: Record<string, string> = {
  read_document: "Read one file",
  fetch_policy: "Get the policy",
  adjudicate: "Calculate the decision",
  explain: "Explain the decision",
  push_core: "Send to the core system",
};

export const count = (value: number, name: string) => `${value} ${name}${value === 1 ? "" : "s"}`;

export const DOCUMENTS: Record<string, string> = {
  bill: "Hospital bill",
  discharge: "Discharge summary",
  prescription: "Prescription",
  id: "Member ID card",
  lab: "Lab report",
  other: "Other",
};
