import { useEffect, useRef, useState } from "react";
import { DOCUMENTS, words } from "../format";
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
}

const PADDING = 0.6;

export function DocumentViewer({ pages, highlight, pageId, onSelectPage }: Props) {
  const page = pages.find((item) => item.id === pageId) ?? pages[0];
  const [zoom, setZoom] = useState(1);
  const [showAll, setShowAll] = useState(false);
  const [failed, setFailed] = useState(false);
  const mark = useRef<HTMLDivElement>(null);

  useEffect(() => setFailed(false), [page?.image_url]);
  useEffect(() => {
    mark.current?.scrollIntoView({ block: "center", inline: "nearest", behavior: "smooth" });
  }, [highlight, page?.id]);

  if (!page) return <p className="empty">Pages appear here as they are read.</p>;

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
      <div className="canvas">
        <div className="sheet" style={{ width: `${zoom * 100}%` }}>
          {page.image_url && !failed ? (
            <img src={page.image_url} alt={`${words(page.doc_type)} page`} onError={() => setFailed(true)} />
          ) : (
            <p className="empty">This page image could not be loaded. Refresh to try again.</p>
          )}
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
