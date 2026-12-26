import { CLAIM_TYPES, DECISIONS, FLAGS } from "../format";

export function DecisionBadge({ decision }: { decision: string | null }) {
  if (!decision) return <span className="muted">–</span>;
  return <span className={`badge ${decision}`}>{DECISIONS[decision] ?? decision}</span>;
}

export function FlagBadges({ flags }: { flags: string[] }) {
  return (
    <>
      {flags.map((flag) => (
        <span key={flag} className="badge flag">
          {FLAGS[flag] ?? flag}
        </span>
      ))}
    </>
  );
}

export function ClaimType({ type }: { type: string | null }) {
  if (!type) return null;
  return <span className={`badge type ${type}`}>{CLAIM_TYPES[type] ?? type}</span>;
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  if (!message) return null;
  return (
    <p className="error" role="alert">
      {message}
      {onRetry && (
        <button className="link" onClick={onRetry}>
          Try again
        </button>
      )}
    </p>
  );
}
