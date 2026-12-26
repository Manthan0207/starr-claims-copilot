import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { DOCUMENTS } from "../format";
import type { ClaimPage } from "../types";
import { ErrorNote } from "./Badges";

interface Reply {
  question: string;
  answer: string;
  page_ids: string[];
  clauses: string[];
}

interface Props {
  claimId: string;
  pages: ClaimPage[];
  onShowPage: (pageId: string) => void;
}

const EXAMPLES = ["Why was the room rent reduced?", "Do all documents show the same patient?"];

export function Chat({ claimId, pages, onShowPage }: Props) {
  const [replies, setReplies] = useState<Reply[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const ask = async (text: string) => {
    setBusy(true);
    setError("");
    try {
      const reply = await api<Omit<Reply, "question">>(`/claims/${claimId}/chat`, {
        method: "POST",
        body: { question: text },
      });
      setReplies((current) => [...current, { question: text, ...reply }]);
      setQuestion("");
    } catch (caught) {
      setError((caught as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (question.trim().length >= 3) void ask(question.trim());
  };

  return (
    <div className="chat">
      <p className="muted">Answers use only this claim's documents and policy. They never change an amount.</p>
      <div aria-live="polite">
        {replies.map((reply, index) => (
          <article key={index}>
            <h4>{reply.question}</h4>
            <p>{reply.answer}</p>
            <div className="badges">
              {reply.page_ids.map((id) => {
                const page = pages.find((item) => item.id === id);
                return page ? (
                  <button key={id} className="chip" onClick={() => onShowPage(id)}>
                    {DOCUMENTS[page.doc_type]}
                  </button>
                ) : null;
              })}
              {reply.clauses.map((clause) => (
                <span key={clause} className="badge type">
                  Clause {clause}
                </span>
              ))}
            </div>
          </article>
        ))}
      </div>
      {replies.length === 0 && (
        <div className="badges">
          {EXAMPLES.map((example) => (
            <button key={example} className="chip" disabled={busy} onClick={() => ask(example)}>
              {example}
            </button>
          ))}
        </div>
      )}
      <ErrorNote message={error} />
      <form onSubmit={submit} className="ask">
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={500}
          placeholder="Ask about this claim"
          aria-label="Ask about this claim"
        />
        <button className="primary" disabled={busy}>
          {busy ? "Asking" : "Ask"}
        </button>
      </form>
    </div>
  );
}
