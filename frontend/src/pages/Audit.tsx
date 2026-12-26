import { useState } from "react";
import { ErrorNote } from "../components/Badges";
import { AuditList } from "../components/History";
import { Loading } from "../components/Loading";
import { Pagination } from "../components/Pagination";
import { useData, useTitle } from "../hooks";
import type { AuditEntry, Paged } from "../types";

const SIZE = 20;

export function Audit() {
  useTitle("Audit log");
  const [page, setPage] = useState(1);
  const { data, error, reload, isChanging } = useData<Paged<AuditEntry>>(`/audit?page=${page}&size=${SIZE}`, 15000);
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
      <section className="panel" aria-busy={isChanging}>
        {data ? <AuditList entries={data.items} showClaim /> : <Loading text="Loading the audit log" />}
        {data && <Pagination page={page} size={SIZE} total={data.total} label="entries" onPage={change} />}
      </section>
    </>
  );
}
