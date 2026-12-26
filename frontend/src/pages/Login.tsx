import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { ErrorNote } from "../components/Badges";
import type { User } from "../types";

export function Login({ onLogin }: { onLogin: (user: User) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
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
      <form onSubmit={submit} className="panel">
        <img src="/icon.svg" alt="" width="40" height="40" />
        <h1>Starr Claims Copilot</h1>
        <p className="muted">It reads the documents and applies the policy. You make the decision.</p>
        <label>
          Email
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </label>
        <ErrorNote message={error} />
        <button className="primary" disabled={busy}>
          {busy ? "Logging in" : "Log in"}
        </button>
      </form>
    </div>
  );
}
