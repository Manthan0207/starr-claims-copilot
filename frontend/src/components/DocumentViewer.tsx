import { useEffect, useRef, useState } from "react";
import { DOCUMENTS, words } from "../format";
import { Loading } from "./Loading";
import type { Box, ClaimPage } from "../types";

export interface Highlight {
  pageId: string;
  box: Box | null;
  label: string;
}

interface Props {
  pages: ClaimPage[];
  highlight: Highlight | null;
  pageId: string | null;
  onSelectPage: (pageId: string) => void;
  working: boolean;
}

const PADDING = 0.6;
// Links are valid for an hour. Reusing one avoids loading the same image on every refresh.
const LINK_MS = 50 * 60 * 1000;

export function DocumentViewer({ pages, highlight, pageId, onSelectPage, working }: Props) {
  // The bill is what an officer checks first.
  const first = pages.find((item) => item.doc_type === "bill") ?? pages[0];
  const page = pages.find((item) => item.id === pageId) ?? first;
  const [zoom, setZoom] = useState(1);
  const [showAll, setShowAll] = useState(false);
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState<string | null>(null);
  const mark = useRef<HTMLDivElement>(null);
  const links = useRef(new Map<string, { url: string | null; saved: number }>());

  const known = page && links.current.get(page.id);
  if (page && (!known?.url || failed || Date.now() - known.saved > LINK_MS)) {
    links.current.set(page.id, { url: page.image_url, saved: Date.now() });
  }
  const image = page ? links.current.get(page.id)!.url : null;

  useEffect(() => setFailed(false), [page?.id, page?.image_url]);
  useEffect(() => {
    mark.current?.scrollIntoView({ block: "center", inline: "nearest", behavior: "smooth" });
  }, [highlight, page?.id]);

  if (!page && working) {
    return (
      <section className="viewer waiting" aria-label="Claim documents">
        <div className="paper" aria-hidden="true">
          {Array.from({ length: 11 }, (_, line) => (
            <span key={line} />
          ))}
        </div>
        <p className="muted">Pages appear here as they are read</p>
      </section>
    );
  }
  if (!page) return <p className="panel empty">No page of this claim could be read.</p>;

  const place = (box: Box) => ({
    left: `${box[0] * 100}%`,
    top: `${box[1] * 100 - PADDING}%`,
    width: `${(box[2] - box[0]) * 100}%`,
    height: `${(box[3] - box[1]) * 100 + PADDING * 2}%`,
  });
  const active = highlight?.pageId === page.id ? highlight : null;

  return (
    <section className="viewer" aria-label="Claim documents">
      <div className="thumbs" role="group" aria-label="Pages">
        {pages.map((item) => (
          <button key={item.id} aria-pressed={item.id === page.id} onClick={() => onSelectPage(item.id)}>
            {DOCUMENTS[item.doc_type] ?? item.doc_type}
            <small>
              {item.file_name}
              {item.number > 1 && `, page ${item.number}`}
            </small>
          </button>
        ))}
      </div>
      <div className="viewer-tools">
        <span className="muted">
          {active ? `Showing: ${active.label}` : `Read by ${page.reader === "ocr+model" ? "OCR and AI" : "OCR"}`}
        </span>
        <label className="check">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          Show all fields
        </label>
        <button onClick={() => setZoom(Math.max(1, zoom - 0.5))} disabled={zoom <= 1} aria-label="Zoom out">
          −
        </button>
        <button onClick={() => setZoom(Math.min(3, zoom + 0.5))} disabled={zoom >= 3} aria-label="Zoom in">
          +
        </button>
      </div>
      {page.issues.length > 0 && <p className="page-issue">Check this page: {page.issues.join(", ")}</p>}
      <div className="canvas">
        <div className="sheet" style={{ width: `${zoom * 100}%` }}>
          {image && !failed ? (
            <img
              key={page.id}
              className={loaded === page.id ? "" : "is-loading"}
              onLoad={() => setLoaded(page.id)}
              src={image}
              alt={`${words(page.doc_type)} page`}
              onError={() => setFailed(true)}
            />
          ) : (
            <p className="empty">This page image could not be loaded. Refresh to try again.</p>
          )}
          {image && !failed && loaded !== page.id && <Loading text="Loading page" />}
          {showAll &&
            Object.entries(page.data.fields).map(([name, field]) => (
              <div key={name} className="mark soft" style={place(field.box)} title={`${words(name)}: ${field.value}`} />
            ))}
          {active?.box && <div ref={mark} className="mark" style={place(active.box)} />}
        </div>
      </div>
    </section>
  );
}
