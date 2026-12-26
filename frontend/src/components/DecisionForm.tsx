import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { DECISIONS, money } from "../format";
import type { ClaimDetail, Decision } from "../types";
import { ErrorNote } from "./Badges";
import { Spinner } from "./Loading";

interface Props {
  detail: ClaimDetail;
  onDone: () => void;
}

export function DecisionForm({ detail, onDone }: Props) {
  const { id: adjudicationId, result } = detail.adjudication!;
  const [editing, setEditing] = useState(false);
  const [decision, setDecision] = useState<Decision>(result.decision);
  const [amount, setAmount] = useState(String(result.payable_amount));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const decided = detail.claim.status === "decided";

  const send = async (body: { decision: Decision; payable_amount: number; reason: string }) => {
    setBusy(true);
    setError("");
    try {
      await api(`/claims/${detail.claim.id}/decision`, {
        method: "POST",
        body: { adjudication_id: adjudicationId, ...body },
      });
      setEditing(false);
      setReason("");
      onDone();
    } catch (caught) {
      setError((caught as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  const override = (event: FormEvent) => {
    event.preventDefault();
    void send({ decision, payable_amount: decision === "reject" ? 0 : Number(amount), reason });
  };

  if (!editing) {
    return (
      <div className="actions">
        {!decided && (
          <button
            className="primary"
            disabled={busy}
            onClick={() => send({ decision: result.decision, payable_amount: result.payable_amount, reason: "" })}
          >
            {busy && <Spinner />}
            {busy
              ? "Saving"
              : result.decision === "query"
                ? detail.adjudication!.signals.length > 0
                  ? "Send for investigation"
                  : "Ask for more information"
                : `Accept: ${DECISIONS[result.decision]} ${money(result.payable_amount)}`}
          </button>
        )}
        <button onClick={() => setEditing(true)} disabled={busy}>
          {decided ? "Change decision" : "Override"}
        </button>
        <ErrorNote message={error} />
      </div>
    );
  }

  return (
    <form className="override" onSubmit={override}>
      <div className="pair">
        <label>
          Decision
          <select value={decision} onChange={(e) => setDecision(e.target.value as Decision)}>
            {Object.entries(DECISIONS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Payable amount (₹)
          <input
            type="number"
            min={0}
            max={Math.max(Math.floor(result.total_billed), result.payable_amount)}
            step={1}
            value={decision === "reject" ? "0" : amount}
            disabled={decision === "reject"}
            onChange={(e) => setAmount(e.target.value)}
            required
          />
        </label>
      </div>
      <label>
        Reason
        <textarea
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          minLength={5}
          maxLength={500}
          rows={2}
          placeholder="This is saved in the audit log"
          required
        />
      </label>
      <ErrorNote message={error} />
      <div className="actions">
        <button className="primary" disabled={busy}>
          {busy && <Spinner />}
          {busy ? "Saving" : "Save decision"}
        </button>
        <button type="button" onClick={() => setEditing(false)} disabled={busy}>
          Cancel
        </button>
      </div>
    </form>
  );
}
