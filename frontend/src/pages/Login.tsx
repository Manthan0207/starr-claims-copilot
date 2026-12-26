import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { ErrorNote } from "../components/Badges";
import { Spinner } from "../components/Loading";
import { money } from "../format";
import { useTitle } from "../hooks";
import type { User } from "../types";

// A real calculation under the Smart plan: three days in a room above the limit.
const SAMPLE = [
  { name: "Room rent", billed: 27000, payable: 15000, reason: "Room limit ₹5,000 per day", clause: "4.1" },
  { name: "Nursing charges", billed: 2400, payable: 1333, reason: "Reduced with the room rent", clause: "4.2" },
  { name: "Implants", billed: 28000, payable: 28000, reason: "Payable in full", clause: "2.1" },
  { name: "Gloves", billed: 1200, payable: 0, reason: "Non-payable item", clause: "5.1" },
];

function SampleClaim() {
  return (
    <figure className="sample">
      <figcaption>
        Sample calculation <span className="badge partial">Part payment</span>
      </figcaption>
      <ul>
        {SAMPLE.map((line) => (
          <li key={line.name} className={line.payable < line.billed ? "reduced" : ""}>
            <span>
              {line.name}
              <small>
                {line.reason} <b>Clause {line.clause}</b>
              </small>
            </span>
            <span className="number">
              {line.payable < line.billed && <s>{money(line.billed)}</s>}
              <strong>{money(line.payable)}</strong>
            </span>
          </li>
        ))}
      </ul>
      <p>
        Payable <strong>{money(SAMPLE.reduce((sum, line) => sum + line.payable, 0))}</strong>
      </p>
    </figure>
  );
}

export function Login({ onLogin }: { onLogin: (user: User) => void }) {
  useTitle("Log in");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(await api<User>("/auth/login", { method: "POST", body: { email, password } }));
    } catch (caught) {
      setError((caught as ApiError).message);
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <section className="login-story">
        <div className="brand">
          <img src="/icon.svg" alt="" width="32" height="32" />
          Starr Claims Copilot
        </div>
        <div className="login-pitch">
          <h1>Every rupee has a reason.</h1>
          <p>Bills and discharge summaries are read for you. Each amount comes with its policy clause. You decide.</p>
          <SampleClaim />
        </div>
      </section>
      <main className="login-main">
        <form onSubmit={submit}>
          <div>
            <h2>Log in</h2>
            <p className="muted">For claims officers and team leads</p>
          </div>
          <label>
            Email
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="username"
              autoFocus
              required
            />
          </label>
          <div className="password">
            <label htmlFor="password">Password</label>
            <input
              id="password"
              type={visible ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
            <button type="button" className="link" onClick={() => setVisible(!visible)}>
              {visible ? "Hide" : "Show"}
            </button>
          </div>
          <ErrorNote message={error} />
          <button className="primary" disabled={busy}>
            {busy && <Spinner />}
            {busy ? "Logging in" : "Log in"}
          </button>
        </form>
      </main>
    </div>
  );
}
