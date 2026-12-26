import { useEffect, useState, type FormEvent } from "react";
import { ApiError, apiStream } from "../api";
import { DOCUMENTS } from "../format";
import type { ClaimPage } from "../types";
import { ErrorNote } from "./Badges";
import { Loading } from "./Loading";

interface Reply {
  question: string;
  answer: string;
  page_ids: string[];
  clauses: string[];
}

interface Part {
  text?: string;
  page_ids?: string[];
  clauses?: string[];
  error?: string;
}

interface Props {
  claimId: string;
  pages: ClaimPage[];
  onShowPage: (pageId: string) => void;
}

const EXAMPLES = ["Why was the room rent reduced?", "Do all documents show the same patient?"];

/** Show new text a few letters at a time, because it arrives in large pieces. */
function Typed({ text }: { text: string }) {
  const [length, setLength] = useState(0);
  useEffect(() => {
    if (length >= text.length) return;
    const timer = setTimeout(() => setLength(length + Math.max(2, Math.ceil((text.length - length) / 25))), 20);
    return () => clearTimeout(timer);
  }, [length, text]);
  return text ? <p>{text.slice(0, length)}</p> : <Loading text="Reading the claim" />;
}

export function Chat({ claimId, pages, onShowPage }: Props) {
  const [replies, setReplies] = useState<Reply[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const ask = async (text: string) => {
    const reply: Reply = { question: text, answer: "", page_ids: [], clauses: [] };
    const earlier = replies;
    const show = () => setReplies([...earlier, { ...reply }]);
    setBusy(true);
    setError("");
    setQuestion("");
    show();
    try {
      await apiStream<Part>(`/claims/${claimId}/chat`, { question: text }, (part) => {
        if (part.error) throw new ApiError(503, part.error);
        reply.answer += part.text ?? "";
        reply.page_ids = part.page_ids ?? reply.page_ids;
        reply.clauses = part.clauses ?? reply.clauses;
        show();
      });
    } catch (caught) {
      setReplies(earlier);
      setQuestion(text);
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
      <div aria-live="polite" aria-busy={busy}>
        {replies.map((reply, index) => (
          <article key={index}>
            <h4>{reply.question}</h4>
            <Typed text={reply.answer} />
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
