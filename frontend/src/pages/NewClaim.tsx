import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, fileProblem, uploadFiles } from "../api";
import { ErrorNote } from "../components/Badges";
import { Icon } from "../components/Icon";
import { Spinner } from "../components/Loading";
import { count } from "../format";
import { useTitle } from "../hooks";

const MAX_FILES = 40;

const NEEDED = [
  ["Final hospital bill", "Needed to calculate the amount"],
  ["Discharge summary", "Needed to check the illness and waiting periods"],
  ["Member ID card", "Confirms the patient is the insured member"],
  ["Prescription", "Supports the treatment"],
] as const;

/** Copied numbers often bring spaces and long dashes with them. */
const cleanNumber = (text: string) => text.replace(/[\s\u200b\ufeff]/g, "").replace(/[\u2010-\u2015\u2212]/g, "-");

const size = (bytes: number) =>
  bytes < 1_000_000 ? `${Math.ceil(bytes / 1000)} KB` : `${(bytes / 1_000_000).toFixed(1)} MB`;

export function NewClaim() {
  useTitle("New claim");
  const navigate = useNavigate();
  const [claimRef, setClaimRef] = useState("");
  const [policy, setPolicy] = useState("");
  const [network, setNetwork] = useState("unknown");
  const [files, setFiles] = useState<File[]>([]);
  const [uploaded, setUploaded] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    // A file dropped beside the box would make the browser leave this page.
    const ignore = (event: DragEvent) => event.preventDefault();
    window.addEventListener("dragover", ignore);
    window.addEventListener("drop", ignore);
    return () => {
      window.removeEventListener("dragover", ignore);
      window.removeEventListener("drop", ignore);
    };
  }, []);

  const addFiles = (list: FileList | null) => {
    const isSame = (a: File, b: File) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
    const added = Array.from(list ?? []).filter((file) => !files.some((other) => isSame(file, other)));
    const problem = added.map(fileProblem).find(Boolean);
    const all = [...files, ...added.filter((file) => !fileProblem(file))];
    setError(
      problem || (all.length > MAX_FILES ? `A claim can have up to ${MAX_FILES} files. The rest were left out` : ""),
    );
    setFiles(all.slice(0, MAX_FILES));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!files.length) return setError("Add at least one file");
    setBusy(true);
    setError("");
    setUploaded(0);
    try {
      const saved = await uploadFiles(files, setUploaded);
      const { id } = await api<{ id: string }>("/claims", {
        method: "POST",
        body: {
          claim_ref: claimRef,
          policy_number: policy,
          network: network === "unknown" ? null : network === "yes",
          files: saved,
        },
      });
      navigate(`/claims/${id}`);
    } catch (caught) {
      setError((caught as ApiError).message);
      setBusy(false);
    }
  };

  return (
    <>
      <div>
        <h1>New claim</h1>
        <p className="muted">The documents are read automatically. You review the decision after that.</p>
      </div>
      <div className="new-claim">
        <form className="panel" onSubmit={submit}>
          <div className="pair">
            <label>
              Claim number
              <input
                value={claimRef}
                onChange={(e) => setClaimRef(cleanNumber(e.target.value))}
                pattern="[A-Za-z0-9_\-]{3,40}"
                title="3 to 40 letters, numbers, hyphens or underscores"
                required
              />
            </label>
            <label>
              Policy number
              <input
                value={policy}
                onChange={(e) => setPolicy(cleanNumber(e.target.value))}
                pattern="[A-Za-z0-9]{5,20}"
                title="5 to 20 letters and numbers"
                required
              />
            </label>
          </div>
          <label>
            Hospital network
            <select value={network} onChange={(e) => setNetwork(e.target.value)}>
              <option value="unknown">Not known yet</option>
              <option value="yes">Network hospital</option>
              <option value="no">Non-network hospital</option>
            </select>
          </label>
          <label
            className="drop"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              addFiles(e.dataTransfer.files);
            }}
          >
            <Icon name="upload" />
            <strong>Drop the claim documents here</strong>
            <span className="muted">PDF or photos, up to 25 MB each</span>
            <span className="button">Choose files</span>
            <input
              type="file"
              multiple
              className="hidden-input"
              accept="application/pdf,image/*"
              onChange={(e) => {
                addFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </label>
          {files.length > 0 && (
            <ul className="files">
              {files.map((file, index) => (
                <li key={`${file.name}-${index}`}>
                  <span>
                    {file.name} <span className="muted">{size(file.size)}</span>
                  </span>
                  <button
                    type="button"
                    className="link"
                    disabled={busy}
                    onClick={() => setFiles(files.filter((_, other) => other !== index))}
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
          <ErrorNote message={error} />
          <button className="primary" disabled={busy}>
            {busy && <Spinner />}
            {busy ? `Uploaded ${uploaded} of ${count(files.length, "file")}` : "Submit claim"}
          </button>
        </form>
        <aside className="panel">
          <h2>What to include</h2>
          <ul className="checklist">
            {NEEDED.map(([name, reason]) => (
              <li key={name}>
                <Icon name="check" />
                <span>
                  {name}
                  <small>{reason}</small>
                </span>
              </li>
            ))}
          </ul>
          <p className="muted">
            Something missing? Submit what you have. You can add files to the claim later, and it is calculated again.
          </p>
        </aside>
      </div>
    </>
  );
}
