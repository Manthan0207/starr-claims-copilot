import { ErrorNote } from "../components/Badges";
import { AuditList } from "../components/History";
import { useData } from "../hooks";
import type { AuditEntry } from "../types";

export function Audit() {
  const { data, error, reload } = useData<AuditEntry[]>("/audit", 15000);
  return (
    <>
      <h1>Audit log</h1>
      <p className="muted">Every automated and human action. Entries cannot be edited or deleted.</p>
      <ErrorNote message={error} onRetry={reload} />
      <section className="panel">{data ? <AuditList entries={data} showClaim /> : <p className="empty">Loading</p>}</section>
    </>
  );
}
