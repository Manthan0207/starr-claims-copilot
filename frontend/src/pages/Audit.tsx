import { useState } from "react";
import { ErrorNote } from "../components/Badges";
import { AuditList } from "../components/History";
import { Pagination } from "../components/Pagination";
import { useData } from "../hooks";
import type { AuditEntry, Paged } from "../types";

const SIZE = 20;

export function Audit() {
  const [page, setPage] = useState(1);
  const { data, error, reload } = useData<Paged<AuditEntry>>(`/audit?page=${page}&size=${SIZE}`, 15000);
  const change = (next: number) => {
    setPage(next);
    window.scrollTo({ top: 0 });
  };
  return (
    <>
      <div>
        <h1>Audit log</h1>
        <p className="muted">Every automated and human action. Entries cannot be edited or deleted.</p>
      </div>
      <ErrorNote message={error} onRetry={reload} />
      <section className="panel">
        {data ? <AuditList entries={data.items} showClaim /> : <p className="empty">Loading</p>}
        {data && <Pagination page={page} size={SIZE} total={data.total} label="entries" onPage={change} />}
      </section>
    </>
  );
}
