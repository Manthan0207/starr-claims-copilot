import { DECISIONS, money, when, words } from "../format";
import type { AuditEntry, OfficerDecision } from "../types";

const CORE: Record<string, string> = {
  pending: "Waiting to be sent to the core system",
  sent: "Sent to the core system",
  confirmed: "Confirmed by the core system",
  superseded: "Not sent, replaced by a newer decision",
  mismatch: "The core system shows a different result",
  failed: "Not sent yet. It will be retried",
};

function describe(detail: Record<string, unknown>): string {
  return Object.entries(detail)
    .filter(([, value]) => value !== null && value !== "" && !(Array.isArray(value) && value.length === 0))
    .map(([key, value]) => `${words(key)}: ${typeof value === "object" ? JSON.stringify(value) : String(value)}`)
    .join(" · ");
}

export function DecisionList({ decisions }: { decisions: OfficerDecision[] }) {
  return (
    <ul className="decisions">
      {decisions.map((item) => (
        <li key={item.id}>
          <strong>
            {DECISIONS[item.decision]} {money(item.payable_amount)}
          </strong>
          {item.is_override && <span className="badge type">Override</span>}
          <p>{item.reason}</p>
          <small>
            {item.officer}, {when(item.created_at)}
          </small>
          {item.core_status && (
            <small className={item.core_status === "mismatch" || item.core_status === "failed" ? "warn" : ""}>
              {CORE[item.core_status]}
              {item.reference_number && ` (${item.reference_number})`}
            </small>
          )}
        </li>
      ))}
    </ul>
  );
}

export function AuditList({ entries, showClaim }: { entries: AuditEntry[]; showClaim?: boolean }) {
  return (
    <ol className="audit">
      {entries.map((entry, index) => (
        <li key={entry.id ?? index}>
          <time>{when(entry.created_at)}</time>
          <div>
            <strong>{words(entry.action)}</strong>
            {showClaim && entry.claim_ref && <span className="badge type">{entry.claim_ref}</span>}
            <span className="muted"> by {entry.actor}</span>
            <p>{describe(entry.detail)}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
