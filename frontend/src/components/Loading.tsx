import { DOCUMENTS, words } from "../format";
import type { ClaimDetail } from "../types";
import { Icon } from "./Icon";

export function Spinner() {
  return <span className="spinner" aria-hidden="true" />;
}

export function Loading({ text }: { text: string }) {
  return (
    <p className="loading" role="status">
      <Spinner />
      {text}
    </p>
  );
}

/** Grey rows that keep the table in place while claims load. */
export function LoadingRows({ rows, columns }: { rows: number; columns: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, row) => (
        <tr key={row} className="placeholder" aria-hidden="true">
          {Array.from({ length: columns }, (_, column) => (
            <td key={column}>
              <span />
              <span />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

type State = "done" | "active" | "waiting" | "failed";

function Mark({ state }: { state: State }) {
  if (state === "active") return <Spinner />;
  if (state === "done") return <Icon name="check" />;
  if (state === "failed") return <Icon name="close" />;
  return <span className="dot" />;
}

function Step({ state, title, note }: { state: State; title: string; note?: string }) {
  return (
    <li className={state}>
      <Mark state={state} />
      <span>
        {title}
        {note && <small>{note}</small>}
      </span>
    </li>
  );
}

/** Show what is happening to a claim, one file at a time. */
export function ReadingProgress({ detail }: { detail: ClaimDetail }) {
  const { documents, pages, policy } = detail;
  const read = documents.filter((document) => document.status !== "queued").length;
  const allRead = documents.length > 0 && read === documents.length;
  const found = (name: string) => [
    ...new Set(
      pages.filter((page) => page.file_name === name).map((page) => DOCUMENTS[page.doc_type] ?? page.doc_type),
    ),
  ];

  return (
    <section className="panel reading">
      <div>
        <h2>Reading the claim</h2>
        <p className="muted">This usually takes less than a minute. You can leave this page, the work continues.</p>
      </div>
      <progress max={documents.length + 2} value={read + (policy ? 1 : 0)} aria-label="Progress" />
      <p className="sr-only" role="status">
        {read} of {documents.length} files read
      </p>
      <ol className="steps">
        <Step state="done" title="Files received" />
        <li className={allRead ? "done" : "active"}>
          <Mark state={allRead ? "done" : "active"} />
          <div>
            Reading files
            <small>
              {read} of {documents.length} done
            </small>
            <ul>
              {documents.map((document) => (
                <li key={document.id} className={document.status}>
                  <Mark
                    state={document.status === "ready" ? "done" : document.status === "failed" ? "failed" : "active"}
                  />
                  <span>{document.file_name}</span>
                  <small>
                    {document.status === "failed"
                      ? "Could not be read"
                      : document.status === "ready"
                        ? found(document.file_name).join(", ")
                        : "Reading"}
                  </small>
                </li>
              ))}
            </ul>
          </div>
        </li>
        <Step
          state={policy ? "done" : "active"}
          title="Getting the policy"
          note={policy ? `${policy.member_name}, Starr ${words(policy.plan.toLowerCase())}` : "From the core system"}
        />
        <Step state={allRead && policy ? "active" : "waiting"} title="Checking for fraud and applying the rules" />
      </ol>
    </section>
  );
}
