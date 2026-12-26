import { ErrorNote } from "../components/Badges";
import { CLAIM_TYPES, DECISIONS, duration, FLAGS, money, words } from "../format";
import { useData } from "../hooks";

interface MetricsData {
  totals: {
    claims: number;
    decided: number;
    waiting: number;
    processing: number;
    failed: number;
    machine_seconds: number | null;
    machine_seconds_p90: number | null;
    officer_seconds: number | null;
    total_seconds: number | null;
  };
  decisions: { total: number; overrides: number };
  mix: {
    decision: string;
    claim_type: string;
    ruleset_version: string;
    claims: number;
    payable: number;
    billed: number;
  }[];
  fraud_flags: { flag: string; claims: number }[];
  steps: { step: string; runs: number; median_ms: number; p90_ms: number }[];
  core: { status: string; decisions: number }[];
  model_cost_inr_per_claim: number;
}

const STEPS: Record<string, string> = {
  read_document: "Read one file",
  fetch_policy: "Get the policy",
  adjudicate: "Calculate the decision",
  explain: "Explain the decision",
  push_core: "Send to the core system",
};

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="tile">
      <span>{label}</span>
      <strong>{value}</strong>
      {note && <small>{note}</small>}
    </div>
  );
}

export function Metrics() {
  const { data, error, reload } = useData<MetricsData>("/metrics", 15000);
  if (!data) return error ? <ErrorNote message={error} onRetry={reload} /> : <p className="loading">Loading metrics</p>;
  const { totals, decisions } = data;
  const overrideRate = decisions.total ? `${Math.round((decisions.overrides / decisions.total) * 100)}%` : "–";

  return (
    <>
      <div>
        <h1>Metrics</h1>
        <p className="muted">How long claims take, what is recommended and what officers change.</p>
      </div>
      <div className="tiles">
        <Tile
          label="Received to decided"
          value={duration(totals.total_seconds)}
          note="Median. Starr's target is under 4 days"
        />
        <Tile
          label="Automated reading"
          value={duration(totals.machine_seconds)}
          note={`Median. 9 in 10 finish in ${duration(totals.machine_seconds_p90)}`}
        />
        <Tile label="Officer review" value={duration(totals.officer_seconds)} note="Median, ready to decided" />
        <Tile label="Overrides" value={overrideRate} note={`${decisions.overrides} of ${decisions.total} decisions`} />
        <Tile label="Waiting for an officer" value={String(totals.waiting)} note={`${totals.claims} claims in total`} />
        <Tile
          label="AI cost per claim"
          value={`₹${data.model_cost_inr_per_claim.toFixed(2)}`}
          note="At paid prices, per claim the model worked on"
        />
      </div>
      <div className="grid">
        <section className="panel">
          <h2>Recommendations</h2>
          <table>
            <thead>
              <tr>
                <th>Decision</th>
                <th>Type</th>
                <th>Rules</th>
                <th className="number">Claims</th>
                <th className="number">Payable</th>
              </tr>
            </thead>
            <tbody>
              {data.mix.map((row) => (
                <tr key={row.decision + row.claim_type + row.ruleset_version}>
                  <td>{DECISIONS[row.decision]}</td>
                  <td>{CLAIM_TYPES[row.claim_type]}</td>
                  <td>{row.ruleset_version}</td>
                  <td className="number">{row.claims}</td>
                  <td className="number">{money(row.payable)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="panel">
          <h2>Time per step</h2>
          <table>
            <thead>
              <tr>
                <th>Step</th>
                <th className="number">Runs</th>
                <th className="number">Median</th>
                <th className="number">9 in 10 under</th>
              </tr>
            </thead>
            <tbody>
              {data.steps.map((row) => (
                <tr key={row.step}>
                  <td>{STEPS[row.step] ?? words(row.step)}</td>
                  <td className="number">{row.runs}</td>
                  <td className="number">{(row.median_ms / 1000).toFixed(1)} s</td>
                  <td className="number">{(row.p90_ms / 1000).toFixed(1)} s</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="panel">
          <h2>Fraud signals</h2>
          {data.fraud_flags.length === 0 && <p className="muted">No signals so far.</p>}
          <table>
            <tbody>
              {data.fraud_flags.map((row) => (
                <tr key={row.flag}>
                  <td>{FLAGS[row.flag]}</td>
                  <td className="number">{row.claims}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="panel">
          <h2>Core system</h2>
          {data.core.length === 0 && <p className="muted">No decisions sent yet.</p>}
          <table>
            <tbody>
              {data.core.map((row) => (
                <tr key={row.status}>
                  <td>{words(row.status)}</td>
                  <td className="number">{row.decisions}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </>
  );
}
