import { useDeferredValue, useState } from "react";
import { Link } from "react-router-dom";
import { ClaimType, DecisionBadge, ErrorNote, FlagBadges } from "../components/Badges";
import { duration, money, when } from "../format";
import { useData } from "../hooks";
import type { ClaimRow } from "../types";

const VIEWS = [
  ["open", "Open"],
  ["decided", "Decided"],
  ["all", "All"],
] as const;

const PAGE_LIMIT = 300;

function Progress({ claim }: { claim: ClaimRow }) {
  if (claim.status === "failed") return <span className="badge reject">Failed</span>;
  if (claim.status === "queued" || claim.status === "processing") {
    return (
      <span className="progress">
        <progress max={claim.documents || 1} value={claim.documents_done} aria-label="Files read" />
        {claim.documents_done} of {claim.documents} files read
      </span>
    );
  }
  return <DecisionBadge decision={claim.final_decision ?? claim.decision} />;
}

function waitingFor(claim: ClaimRow): string {
  const end = claim.decided_at ? new Date(claim.decided_at) : new Date();
  return duration((end.getTime() - new Date(claim.received_at).getTime()) / 1000);
}

export function Queue() {
  const [view, setView] = useState<string>("open");
  const [search, setSearch] = useState("");
  const [order, setOrder] = useState("newest");
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  const query = useDeferredValue(search.trim());
  const { data, error, reload } = useData<ClaimRow[]>(
    `/claims?status=${view}&search=${encodeURIComponent(query)}&order=${order}`,
    6000,
  );
  const rows = data?.filter((claim) => !onlyFlagged || claim.fraud_flags.length > 0);

  return (
    <>
      <div className="heading">
        <h1>Claims queue</h1>
        <Link to="/new" className="button primary">
          New claim
        </Link>
      </div>
      <div className="filters">
        <div className="tabs" role="group" aria-label="Show">
          {VIEWS.map(([value, label]) => (
            <button key={value} aria-pressed={view === value} onClick={() => setView(value)}>
              {label}
            </button>
          ))}
        </div>
        <input
          type="search"
          placeholder="Search claim, policy or member"
          aria-label="Search claims"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <label className="check">
          <input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />
          Fraud signals only
        </label>
        <select aria-label="Sort claims" value={order} onChange={(e) => setOrder(e.target.value)}>
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
        </select>
      </div>
      <ErrorNote message={error} onRetry={reload} />
      <div className="table-wrap">
        <table className="claims">
          <thead>
            <tr>
              <th>Claim</th>
              <th>Member</th>
              <th>Diagnosis</th>
              <th>Recommendation</th>
              <th className="number">Billed</th>
              <th className="number">Payable</th>
              <th>Received</th>
              <th>Age</th>
            </tr>
          </thead>
          <tbody>
            {rows?.map((claim) => (
              <tr key={claim.id}>
                <td>
                  <Link to={`/claims/${claim.id}`}>{claim.claim_ref}</Link>
                  <small>{claim.policy_number}</small>
                </td>
                <td>
                  {claim.patient_name ?? "–"}
                  <small>{claim.plan ?? ""}</small>
                </td>
                <td>
                  {claim.diagnosis ?? "–"}
                  <small>{claim.hospital ?? ""}</small>
                </td>
                <td>
                  <div className="badges">
                    <Progress claim={claim} />
                    <ClaimType type={claim.claim_type} />
                    <FlagBadges flags={claim.fraud_flags} />
                    {claim.is_override && <span className="badge type">Overridden</span>}
                  </div>
                </td>
                <td className="number">{money(claim.total_billed)}</td>
                <td className="number">{money(claim.final_amount ?? claim.payable_amount)}</td>
                <td>{when(claim.received_at)}</td>
                <td>{waitingFor(claim)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data?.length === PAGE_LIMIT && (
          <p className="empty">Only {PAGE_LIMIT} claims are shown. Search or change the order to see others.</p>
        )}
        {rows?.length === 0 && <p className="empty">No claims match this view.</p>}
        {!data && !error && <p className="empty">Loading claims</p>}
      </div>
    </>
  );
}
