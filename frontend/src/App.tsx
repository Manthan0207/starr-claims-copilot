import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { Audit } from "./pages/Audit";
import { Claim } from "./pages/Claim";
import { Evals } from "./pages/Evals";
import { Login } from "./pages/Login";
import { Metrics } from "./pages/Metrics";
import { NewClaim } from "./pages/NewClaim";
import { Queue } from "./pages/Queue";
import type { User } from "./types";

const LINKS = [
  ["/", "Queue"],
  ["/new", "New claim"],
  ["/metrics", "Metrics"],
  ["/accuracy", "Accuracy"],
  ["/audit", "Audit log"],
] as const;

export function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);

  useEffect(() => {
    api<User>("/auth/me").then(setUser, () => setUser(null));
    const signOut = () => setUser(null);
    window.addEventListener("signed-out", signOut);
    return () => window.removeEventListener("signed-out", signOut);
  }, []);

  if (user === undefined) return <p className="loading">Loading</p>;
  if (user === null) return <Login onLogin={setUser} />;

  const logOut = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    setUser(null);
  };

  return (
    <>
      <header className="topbar">
        <NavLink to="/" className="brand">
          <img src="/icon.svg" alt="" width="26" height="26" />
          Starr Claims Copilot
        </NavLink>
        <nav aria-label="Main">
          {LINKS.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"}>
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="account">
          <span>{user.name}</span>
          <button className="link" onClick={logOut}>
            Log out
          </button>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Queue />} />
          <Route path="/new" element={<NewClaim />} />
          <Route path="/claims/:id" element={<Claim user={user} />} />
          <Route path="/metrics" element={<Metrics />} />
          <Route path="/accuracy" element={<Evals />} />
          <Route path="/audit" element={<Audit />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </>
  );
}
