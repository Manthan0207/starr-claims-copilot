import { useMemo, useState, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, uploadFiles } from "../api";
import { ClaimType, DecisionBadge, ErrorNote, FlagBadges } from "../components/Badges";
import { Chat } from "../components/Chat";
import { DecisionForm } from "../components/DecisionForm";
import { DocumentViewer, type Highlight } from "../components/DocumentViewer";
import { AuditList, DecisionList } from "../components/History";
import { Icon } from "../components/Icon";
import { Loading, ReadingProgress, Spinner } from "../components/Loading";
import { FLAGS, money, when, words } from "../format";
import { useData, useTitle } from "../hooks";
import type { ClaimDetail, Citation, User } from "../types";

const FIELDS = [
  "patient_name",
  "age",
  "sex",
  "policy_number",
  "hospital",
  "admission_date",
  "discharge_date",
  "printed_discharge_date",
  "diagnosis",
  "procedure",
  "daycare_text",
  "bill_number",
  "bill_date",
  "room_type",
  "room_rate",
  "room_days",
];
const LOW_CONFIDENCE = 0.85;
const TABS = ["Calculation", "Extracted data", "Policy clauses", "Ask", "History"] as const;

/** Refresh often only while something is still changing. */
function refreshInterval(data: ClaimDetail | null): number {
  if (!data || data.claim.status === "queued" || data.claim.status === "processing") return 2000;
  const isSending = data.decisions.some((item) => item.core_status === "pending" || item.core_status === "sent");
  return isSending || !data.adjudication?.explanation ? 6000 : 30000;
}

export function Claim({ user }: { user: User }) {
  const { id } = useParams();
  return <ClaimView key={id} id={id!} user={user} />;
}

function ClaimView({ id, user }: { id: string; user: User }) {
  const { data, error, reload } = useData<ClaimDetail>(`/claims/${id}`, refreshInterval);
  const [tab, setTab] = useState<(typeof TABS)[number]>("Calculation");
  const [pageId, setPageId] = useState<string | null>(null);
  const [highlight, setHighlight] = useState<Highlight | null>(null);
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState("");
  const navigate = useNavigate();
  const { state } = useLocation();

  useTitle(data?.claim.claim_ref ?? "Claim");

  const openNext = async () => {
    setBusy("next");
    try {
      const next = await api<{ id: string | null }>(`/claims/${id}/next`);
      navigate(next.id ? `/claims/${next.id}` : "/", { state });
    } catch (caught) {
      setActionError((caught as ApiError).message);
      setBusy("");
    }
  };

  const show = (target: Highlight) => {
    setHighlight(target);
    setPageId(target.pageId);
  };
  const selectPage = (page: string) => {
    setHighlight(null);
    setPageId(page);
  };

  if (!data && error) {
    return (
      <section className="panel empty">
        <h1>This claim could not be opened</h1>
        <p>{error}</p>
        <div className="actions">
          <Link to="/" className="button primary">
            Back to queue
          </Link>
          <button onClick={reload}>Try again</button>
        </div>
      </section>
    );
  }
  if (!data) return <Loading text="Loading claim" />;

  const { claim, adjudication, policy } = data;
  const result = adjudication?.result;
  const working = claim.status === "queued" || claim.status === "processing";

  const act = async (path: string, method: string, body?: unknown) => {
    setBusy(path);
    setActionError("");
    try {
      await api(`/claims/${id}${path}`, { method, body });
      await reload();
    } catch (caught) {
      setActionError((caught as ApiError).message);
    } finally {
      setBusy("");
    }
  };

  const addFiles = async (files: File[]) => {
    setBusy("/files");
    setActionError("");
    try {
      await act("/files", "POST", { files: await uploadFiles(files) });
    } catch (caught) {
      setActionError((caught as ApiError).message);
      setBusy("");
    }
  };
  const canAddFiles = !working && (claim.status !== "decided" || data.decisions[0]?.decision === "query");

  return (
    <>
      <div className="heading">
        <div>
          <Link to={state?.from ?? "/"} className="back">
            <Icon name="back" />
            Back to queue
          </Link>
          <h1>{claim.claim_ref}</h1>
          <p className="muted">
            {policy ? `${policy.member_name}, Starr ${words(policy.plan.toLowerCase())}` : claim.policy_number} ·
            Received {when(claim.received_at)}
          </p>
        </div>
        <div className="actions">
          {canAddFiles && (
            <label className="button add-files" aria-disabled={busy !== ""}>
              {busy === "/files" ? <Spinner /> : <Icon name="upload" />}
              {busy === "/files" ? "Uploading" : "Add files"}
              <input
                type="file"
                multiple
                className="hidden-input"
                accept="application/pdf,image/*"
                disabled={busy !== ""}
                onChange={(e) => {
                  const files = Array.from(e.target.files ?? []);
                  e.target.value = "";
                  if (files.length) void addFiles(files);
                }}
              />
            </label>
          )}
          {!working && claim.status !== "decided" && (
            <button onClick={() => act("/retry", "POST")} disabled={busy !== ""}>
              {busy === "/retry" && <Spinner />}
              Process again
            </button>
          )}
          <button className={claim.status === "decided" ? "primary" : ""} onClick={openNext} disabled={busy !== ""}>
            {busy === "next" && <Spinner />}
            Next claim
          </button>
        </div>
      </div>
      <ErrorNote message={actionError || error} />

      <div className="workspace">
        <DocumentViewer
          pages={data.pages}
          highlight={highlight}
          pageId={pageId}
          onSelectPage={selectPage}
          working={working}
        />

        <div className="side">
          {working && <ReadingProgress detail={data} />}
          {claim.status === "failed" && <ErrorNote message={claim.error ?? "This claim failed"} />}
          {data.documents
            .filter((document) => document.status === "failed")
            .map((document) => (
              <ErrorNote
                key={document.id}
                message={`${document.file_name}: ${document.error ?? "could not be read"}`}
              />
            ))}

          {adjudication && result && !working && (
            <>
              <section className="panel summary">
                <div className="badges">
                  <DecisionBadge decision={result.decision} />
                  <ClaimType type={result.claim_type} />
                  <span className="badge type">Rules {result.ruleset_version}</span>
                </div>
                <div className="amounts">
                  <div>
                    <span>{data.decisions.length > 0 ? "Recommended" : "Payable"}</span>
                    <strong>{money(result.payable_amount)}</strong>
                  </div>
                  <div>
                    <span>Billed</span>
                    <strong className="quiet">{money(result.total_billed)}</strong>
                  </div>
                </div>
                <p>{result.reason}</p>
                {result.notes.map((note) => (
                  <p key={note} className="note">
                    {note}
                  </p>
                ))}
                <NetworkChoice
                  detail={data}
                  busy={busy !== ""}
                  onChange={(network) => act("/network", "PUT", { network })}
                />
                {data.decisions.length > 0 && <DecisionList decisions={data.decisions} />}
                {(claim.status !== "decided" || user.role === "lead" || data.decisions[0]?.decision === "query") && (
                  <DecisionForm key={adjudication.id + claim.status} detail={data} onDone={reload} />
                )}
              </section>

              {adjudication.signals.length > 0 && (
                <section className="panel signals">
                  <h2>Fraud and quality signals</h2>
                  {adjudication.signals.map((signal) => (
                    <div key={signal.flag + signal.detail}>
                      <FlagBadges flags={[signal.flag]} />
                      <p>{signal.detail}</p>
                      <div className="badges">
                        {signal.page_ids.map((page, index) => (
                          <button key={page} className="chip" onClick={() => show(evidence(data, signal.flag, page))}>
                            See evidence{signal.page_ids.length > 1 && ` ${index + 1}`}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </section>
              )}

              <section className="panel">
                <div className="tabs" role="tablist">
                  {TABS.map((name) => (
                    <button key={name} role="tab" aria-selected={tab === name} onClick={() => setTab(name)}>
                      {name}
                    </button>
                  ))}
                </div>
                {tab === "Calculation" && <Calculation detail={data} onShow={show} />}
                {tab === "Extracted data" && <Extracted detail={data} onShow={show} />}
                {tab === "Policy clauses" && <Clauses detail={data} />}
                {/* Kept in place, so the conversation is still there after looking at another tab. */}
                <div hidden={tab !== "Ask"}>
                  <Chat claimId={id} pages={data.pages} onShowPage={selectPage} />
                </div>
                {tab === "History" && <AuditList entries={data.audit} />}
              </section>
            </>
          )}
        </div>
      </div>
    </>
  );
}

/** Point a fraud signal at the most useful spot on its page. */
function evidence(detail: ClaimDetail, flag: string, pageId: string): Highlight {
  const names: Record<string, string[]> = {
    duplicate_bill: ["bill_number"],
    impossible_dates: ["discharge_date", "admission_date"],
    total_mismatch: ["total"],
    name_age_mismatch: ["patient_name", "age"],
  };
  const fields = detail.pages.find((page) => page.id === pageId)?.data.fields ?? {};
  const name = names[flag]?.find((candidate) => fields[candidate]);
  return { pageId, box: name ? fields[name]!.box : null, label: FLAGS[flag] ?? flag };
}

function NetworkChoice({
  detail,
  busy,
  onChange,
}: {
  detail: ClaimDetail;
  busy: boolean;
  onChange: (network: boolean) => void;
}) {
  const { network, network_source: source, status } = detail.claim;
  const text = network === null ? "Network status not known" : network ? "Network hospital" : "Non-network hospital";
  return (
    <div className="network">
      <div>
        <span className="muted">Hospital</span>{" "}
        <strong>{detail.claim.record?.fields.hospital?.value ?? "Name not found"}</strong>
        <br />
        <span>
          {text}
          {source === "officer" && " (set by an officer)"}
          {source === "hospital" && " (known from an earlier claim)"}
          {detail.adjudication?.result.ruleset_version === "2026.1" && (
            <small>Affects co-pay only for admissions from 1 Jan 2027</small>
          )}
        </span>
      </div>
      {status === "ready" && (
        <div className="choice" role="group" aria-label="Hospital network">
          <button disabled={busy} aria-pressed={network === true} onClick={() => network !== true && onChange(true)}>
            Network
          </button>
          <button disabled={busy} aria-pressed={network === false} onClick={() => network !== false && onChange(false)}>
            Non-network
          </button>
        </div>
      )}
    </div>
  );
}

interface SectionProps {
  detail: ClaimDetail;
  onShow: (target: Highlight) => void;
}

function SourceButton({ target, onShow }: { target: Highlight | null; onShow: SectionProps["onShow"] }): ReactNode {
  if (!target) return <span className="muted">Core system</span>;
  return (
    <button className="chip" onClick={() => onShow(target)} aria-label={`Show source of ${target.label}`}>
      Source
    </button>
  );
}

function Calculation({ detail, onShow }: SectionProps) {
  const { result } = detail.adjudication!;
  const lines = detail.claim.record?.lines ?? [];
  const printed = detail.claim.record?.printed_total;
  const subtotal = result.lines.reduce((sum, line) => sum + line.payable, 0);
  if (!result.lines.length) return <p className="empty">The rules could not run. Please check the documents.</p>;

  return (
    <div className="table-wrap">
      <table className="lines">
        <thead>
          <tr>
            <th>Bill line</th>
            <th className="number">Billed</th>
            <th className="number">Payable</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>
          {result.lines.map((line, index) => {
            const source = lines[index];
            return (
              <tr key={index} className={line.payable < line.billed ? "reduced" : ""}>
                <td>
                  {source?.description ?? line.description}
                  <small title={detail.clauses[line.clause]}>
                    {line.reason} (clause {line.clause})
                  </small>
                </td>
                <td className="number">{money(line.billed)}</td>
                <td className="number">{money(line.payable)}</td>
                <td>
                  {source && (
                    <SourceButton
                      target={{ pageId: source.page_id, box: source.box, label: source.description }}
                      onShow={onShow}
                    />
                  )}
                </td>
              </tr>
            );
          })}
          <tr className="total">
            <td>
              Total of lines
              {printed != null && printed !== result.total_billed && (
                <small className="warn">Printed: {money(printed)}</small>
              )}
            </td>
            <td className="number">{money(result.total_billed)}</td>
            <td className="number">{money(subtotal)}</td>
            <td />
          </tr>
          {result.steps.map((step) => (
            <tr key={step.code}>
              <td colSpan={2}>{step.reason}</td>
              <td className="number">−{money(step.before - step.after)}</td>
              <td />
            </tr>
          ))}
          <tr className="total">
            <td colSpan={2}>Payable</td>
            <td className="number">{money(result.payable_amount)}</td>
            <td />
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function Extracted({ detail, onShow }: SectionProps) {
  const fields = detail.claim.record?.fields ?? {};
  return (
    <dl className="fields">
      {FIELDS.filter((name) => fields[name]).map((name) => {
        const field = fields[name]!;
        const target = field.page_id ? { pageId: field.page_id, box: field.box, label: words(name) } : null;
        return (
          <div key={name}>
            <dt>{words(name)}</dt>
            <dd>
              {field.value}
              {field.note && <small className="warn">{field.note}</small>}
              {field.confidence < LOW_CONFIDENCE && !field.note && (
                <small className="warn">Low confidence, please check</small>
              )}
            </dd>
            <SourceButton target={target} onShow={onShow} />
          </div>
        );
      })}
    </dl>
  );
}

function Quote({ item }: { item: Citation }) {
  return (
    <article className="citation">
      <h4>Clause {item.clause}</h4>
      <p>{item.explanation ?? item.point}</p>
      <blockquote>{item.quote}</blockquote>
    </article>
  );
}

function Clauses({ detail }: { detail: ClaimDetail }) {
  const { explanation, explanation_source: source, result } = detail.adjudication!;
  const fallback = useMemo<Citation[]>(
    () =>
      result.clauses
        .filter((clause) => detail.clauses[clause])
        .map((clause) => ({ clause, quote: detail.clauses[clause]!, explanation: "Applied to this claim" })),
    [detail.clauses, result.clauses],
  );
  const cited = explanation?.clauses ?? fallback;
  return (
    <>
      <p className="muted">
        {source === "model"
          ? "Explained by AI. Every quote is checked word for word against the policy. Amounts come from fixed rules."
          : "Taken directly from the policy wording."}
      </p>
      {cited.length === 0 && <p>No deductions apply. The claim is covered under clause 2.1.</p>}
      {cited.map((item, index) => (
        <Quote key={index} item={item} />
      ))}
      {explanation && explanation.review_points.length > 0 && (
        <>
          <h3>Worth checking</h3>
          {explanation.review_points.map((item, index) => (
            <Quote key={index} item={item} />
          ))}
        </>
      )}
    </>
  );
}
