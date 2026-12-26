import { useDeferredValue, useState, type MouseEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ClaimType, DecisionBadge, ErrorNote, FlagBadges } from "../components/Badges";
import { duration, money, when, words } from "../format";
import { useData } from "../hooks";
import type { ClaimRow } from "../types";

const VIEWS = [
  ["open", "Open"],
  ["decided", "Decided"],
  ["all", "All"],
] as const;

const PAGE_LIMIT = 300;

const isBeingRead = (claim: ClaimRow) => claim.status === "queued" || claim.status === "processing";

const GROUPS: [string, string, (claim: ClaimRow) => boolean][] = [
  ["all", "All claims", () => true],
  ["ready", "Ready to review", (claim) => claim.status === "ready"],
  ["flagged", "Fraud signals", (claim) => claim.fraud_flags.length > 0],
  ["reading", "Being read", isBeingRead],
  ["failed", "Failed", (claim) => claim.status === "failed"],
];

function Progress({ claim }: { claim: ClaimRow }) {
  if (claim.status === "failed") return <span className="badge reject">Failed</span>;
  if (isBeingRead(claim)) {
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
  const [group, setGroup] = useState("all");
  const navigate = useNavigate();
  const query = useDeferredValue(search.trim());
  const { data, error, reload } = useData<ClaimRow[]>(
    `/claims?status=${view}&search=${encodeURIComponent(query)}&order=${order}`,
    6000,
  );
  const groups = GROUPS.map(([value, label, belongs]) => ({ value, label, claims: data?.filter(belongs) ?? [] }));
  // Empty groups are hidden, except the one in use.
  const visible = groups.filter((item) => item.value === "all" || item.value === group || item.claims.length > 0);
  const rows = data && groups.find((item) => item.value === group)?.claims;

  const changeView = (value: string) => {
    setView(value);
    setGroup("all");
  };
  const openRow = (event: MouseEvent, id: string) => {
    const usesLink = (event.target as HTMLElement).closest("a");
    if (!usesLink && !window.getSelection()?.toString()) navigate(`/claims/${id}`);
  };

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
            <button key={value} aria-pressed={view === value} onClick={() => changeView(value)}>
              {label}
            </button>
          ))}
        </div>
        <input
          type="search"
          placeholder="Search claim, policy, member or hospital"
          aria-label="Search claims"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select aria-label="Sort claims" value={order} onChange={(e) => setOrder(e.target.value)}>
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
        </select>
      </div>
      <div className="groups" role="group" aria-label="Filter claims">
        {visible.map((item) => (
          <button
            key={item.value}
            className={`group ${item.value}`}
            aria-pressed={group === item.value}
            onClick={() => setGroup(item.value)}
          >
            <strong>{data ? item.claims.length : "–"}</strong>
            {item.label}
          </button>
        ))}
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
            </tr>
          </thead>
          <tbody>
            {rows?.map((claim) => (
              <tr key={claim.id} onClick={(event) => openRow(event, claim.id)}>
                <td>
                  <Link to={`/claims/${claim.id}`}>{claim.claim_ref}</Link>
                  <small>{claim.policy_number}</small>
                </td>
                <td>
                  {claim.patient_name ?? "–"}
                  <small>{claim.plan && words(claim.plan.toLowerCase())}</small>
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
                <td>
                  {claim.decided_at ? `Decided in ${waitingFor(claim)}` : `${waitingFor(claim)} ago`}
                  <small>{when(claim.received_at)}</small>
                </td>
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
