import { useEffect, type MouseEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ClaimType, DecisionBadge, ErrorNote, FlagBadges } from "../components/Badges";
import { Icon } from "../components/Icon";
import { LoadingRows, Spinner } from "../components/Loading";
import { pageCount, Pagination } from "../components/Pagination";
import { duration, money, when, words } from "../format";
import { useData, useSettled, useTitle } from "../hooks";
import type { ClaimRow, Paged } from "../types";

const VIEWS = [
  ["open", "Open"],
  ["decided", "Decided"],
  ["all", "All"],
] as const;

const GROUPS: [string, string][] = [
  ["all", "All claims"],
  ["ready", "Ready to review"],
  ["flagged", "Fraud signals"],
  ["reading", "Being read"],
  ["failed", "Failed"],
];
const SIZES = [10, 25, 50];

interface QueuePage extends Paged<ClaimRow> {
  counts: Record<string, number>;
}

const isBeingRead = (claim: ClaimRow) => claim.status === "queued" || claim.status === "processing";

function Progress({ claim }: { claim: ClaimRow }) {
  if (claim.status === "failed") return <span className="badge reject">Failed</span>;
  if (isBeingRead(claim)) {
    return (
      <span className="progress">
        <progress max={claim.documents || 1} value={claim.documents_done} aria-label="Files read" />
        <span>
          <Spinner />
          {claim.documents_done === claim.documents
            ? "Calculating"
            : `${claim.documents_done} of ${claim.documents} files read`}
        </span>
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
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  // Filters live in the address, so going back from a claim keeps them.
  const view = params.get("view") ?? "open";
  const group = params.get("group") ?? "all";
  const search = params.get("search") ?? "";
  const order = params.get("order") ?? "newest";
  const page = Math.max(1, Math.floor(Number(params.get("page"))) || 1);
  const size = SIZES.find((value) => value === Number(params.get("size"))) ?? SIZES[0]!;
  const query = useSettled(search.trim());
  useTitle("Claims queue");
  const { data, error, reload, isChanging } = useData<QueuePage>(
    `/claims?${new URLSearchParams({ status: view, group, search: query, order, page: String(page), size: String(size) })}`,
    (current) => (current?.counts.reading ? 3000 : 6000),
  );
  const rows = data?.items;
  const visible = GROUPS.filter(([value], index) => index < 3 || value === group || data?.counts[value]);

  const change = (values: Record<string, string>) => {
    setParams(
      (current) => {
        // Every new filter starts at the first page.
        const next = new URLSearchParams(current);
        next.delete("page");
        Object.entries(values).forEach(([name, value]) => (value ? next.set(name, value) : next.delete(name)));
        return next;
      },
      { replace: true },
    );
  };

  const last = data ? pageCount(data.total, size) : page;
  useEffect(() => {
    // The last page can disappear while claims are being decided.
    if (page > last) change({ page: String(last) });
  }, [page, last]);

  const from = { from: `/?${params}` };
  const openRow = (event: MouseEvent, id: string) => {
    const usesLink = (event.target as HTMLElement).closest("a");
    if (!usesLink && !window.getSelection()?.toString()) navigate(`/claims/${id}`, { state: from });
  };

  return (
    <>
      <div className="heading">
        <div>
          <h1>Claims queue</h1>
          <p className="muted">Read and calculated automatically. Open a claim to check it and decide.</p>
        </div>
        <Link to="/new" className="button primary">
          <Icon name="add" />
          New claim
        </Link>
      </div>
      <div className="groups" role="group" aria-label="Filter claims">
        {visible.map(([value, label]) => (
          <button
            key={value}
            className={`group ${value}`}
            aria-pressed={group === value}
            onClick={() => change({ group: value })}
          >
            <span>{label}</span>
            <strong>{data ? data.counts[value] : "–"}</strong>
          </button>
        ))}
      </div>
      <ErrorNote message={error} onRetry={reload} />
      <section className="queue">
        <div className="filters">
          <div className="tabs" role="group" aria-label="Show">
            {VIEWS.map(([value, label]) => (
              <button key={value} aria-pressed={view === value} onClick={() => change({ view: value, group: "" })}>
                {label}
              </button>
            ))}
          </div>
          <div className="search">
            <Icon name="search" />
            <input
              type="search"
              placeholder="Search claim, policy, member or hospital"
              aria-label="Search claims"
              maxLength={60}
              value={search}
              onChange={(e) => change({ search: e.target.value })}
            />
          </div>
          <select aria-label="Sort claims" value={order} onChange={(e) => change({ order: e.target.value })}>
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
          </select>
        </div>
        <div className="table-wrap" aria-busy={isChanging || query !== search.trim()}>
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
              {!data && !error && <LoadingRows rows={size > 10 ? 10 : size} columns={7} />}
              {rows?.map((claim) => (
                <tr key={claim.id} onClick={(event) => openRow(event, claim.id)}>
                  <td>
                    <Link to={`/claims/${claim.id}`} state={from}>
                      {claim.claim_ref}
                    </Link>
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
          {rows?.length === 0 && <p className="empty">No claims match this view.</p>}
        </div>
        {data && (
          <Pagination
            page={page}
            size={size}
            total={data.total}
            label="claims"
            onPage={(value) => change({ page: String(value) })}
            sizes={SIZES}
            onSize={(value) => change({ size: String(value) })}
          />
        )}
      </section>
    </>
  );
}
