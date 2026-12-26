import { useState } from "react";
import { DecisionBadge, ErrorNote } from "../components/Badges";
import { Pagination } from "../components/Pagination";
import { day, money, words } from "../format";
import { useData, useTitle } from "../hooks";
import type { Decision } from "../types";

interface Score {
  claims: number;
  decision_accuracy: number;
  payable_exact: number;
  payable_mean_error_inr: number;
  claim_type_accuracy: number;
}

interface Summary extends Score {
  field_f1: Record<string, number>;
  clause_match: number | null;
  fraud: { planted: number; caught: number; false_alarms: number };
  latency_ms: Record<string, number>;
}

interface Report {
  date: string;
  code_version: string;
  gold_set: Summary;
  change_request: { before: Score; after: Summary };
  cases: {
    claim_id: string;
    group: string;
    passed: boolean;
    expected: { decision: Decision; payable_amount: number };
    actual: { decision: Decision; payable_amount: number };
    before_decision: Decision;
    before_payable: number;
  }[];
}

const SIZE = 10;

const percent = (value: number) => `${(value * 100).toFixed(value === 1 ? 0 : 1)}%`;

const ROWS: [string, (score: Score) => string][] = [
  ["Decision accuracy", (s) => percent(s.decision_accuracy)],
  ["Payable amount exact", (s) => percent(s.payable_exact)],
  ["Average payable error", (s) => money(s.payable_mean_error_inr)],
  ["Claim type accuracy", (s) => percent(s.claim_type_accuracy)],
];

export function Evals() {
  const { data, error, reload } = useData<Report | null>("/evals");
  const [page, setPage] = useState(1);
  useTitle("Accuracy");
  if (error) return <ErrorNote message={error} onRetry={reload} />;
  if (!data) return <p className="loading">No accuracy report is available yet</p>;
  const { gold_set: gold, change_request: change } = data;

  return (
    <>
      <div>
        <h1>Accuracy</h1>
        <p className="muted">
          Run on {day(data.date)}. The known claims were also used while building, so new claims may score lower.
        </p>
      </div>
      <div className="grid">
        <section className="panel">
          <h2>Starr's {gold.claims} known claims</h2>
          <table>
            <tbody>
              {ROWS.map(([label, read]) => (
                <tr key={label}>
                  <td>{label}</td>
                  <td className="number">{read(gold)}</td>
                </tr>
              ))}
              {Object.entries(gold.field_f1).map(([name, value]) => (
                <tr key={name}>
                  <td>{words(name)} F1</td>
                  <td className="number">{value.toFixed(2)}</td>
                </tr>
              ))}
              <tr>
                <td>Fraud caught</td>
                <td className="number">
                  {gold.fraud.caught} of {gold.fraud.planted}, {gold.fraud.false_alarms} false alarms
                </td>
              </tr>
            </tbody>
          </table>
        </section>
        <section className="panel">
          <h2>2027 change request, {change.after.claims} new claims</h2>
          <table>
            <thead>
              <tr>
                <th />
                <th className="number">Old rules</th>
                <th className="number">New rules</th>
              </tr>
            </thead>
            <tbody>
              {ROWS.map(([label, read]) => (
                <tr key={label}>
                  <td>{label}</td>
                  <td className="number">{read(change.before)}</td>
                  <td className="number">{read(change.after)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
      <section className="panel table-wrap">
        <h2>Every case</h2>
        <table>
          <thead>
            <tr>
              <th>Claim</th>
              <th>Group</th>
              <th>Expected</th>
              <th className="number">Expected amount</th>
              <th className="number">Our amount</th>
              <th className="number">Old rules</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {data.cases.slice((page - 1) * SIZE, page * SIZE).map((row) => (
              <tr key={row.claim_id}>
                <td>{row.claim_id}</td>
                <td>{words(row.group)}</td>
                <td>
                  <DecisionBadge decision={row.expected.decision} />
                </td>
                <td className="number">{money(row.expected.payable_amount)}</td>
                <td className="number">{money(row.actual.payable_amount)}</td>
                <td className="number">{money(row.before_payable)}</td>
                <td>{row.passed ? "Correct" : <strong className="warn">Wrong</strong>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <Pagination page={page} size={SIZE} total={data.cases.length} label="cases" onPage={setPage} />
      </section>
    </>
  );
}
