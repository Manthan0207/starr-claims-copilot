import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api } from "./api";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Icon, type IconName } from "./components/Icon";
import { Loading } from "./components/Loading";
import { Audit } from "./pages/Audit";
import { Claim } from "./pages/Claim";
import { Evals } from "./pages/Evals";
import { Login } from "./pages/Login";
import { Metrics } from "./pages/Metrics";
import { NewClaim } from "./pages/NewClaim";
import { Queue } from "./pages/Queue";
import type { User } from "./types";

const LINKS: [string, string, IconName][] = [
  ["/", "Queue", "queue"],
  ["/new", "New claim", "add"],
  ["/metrics", "Metrics", "metrics"],
  ["/accuracy", "Accuracy", "accuracy"],
  ["/audit", "Audit log", "audit"],
];

export function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);

  const { pathname } = useLocation();

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  useEffect(() => {
    api<User>("/auth/me").then(setUser, () => setUser(null));
    const signOut = () => setUser(null);
    window.addEventListener("signed-out", signOut);
    return () => window.removeEventListener("signed-out", signOut);
  }, []);

  if (user === undefined) return <Loading text="Loading" />;
  if (user === null) return <Login onLogin={setUser} />;

  const logOut = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    setUser(null);
  };

  return (
    <div className="shell">
      <header className="sidebar">
        <NavLink to="/" className="brand">
          <img src="/icon.svg" alt="" width="26" height="26" />
          <span>Starr Claims Copilot</span>
        </NavLink>
        <nav aria-label="Main">
          {LINKS.map(([to, label, icon]) => (
            <NavLink key={to} to={to} end={to === "/"} title={label}>
              <Icon name={icon} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="account">
          <span>{user.name}</span>
          <button onClick={logOut} title="Log out">
            <Icon name="logout" />
            <span>Log out</span>
          </button>
        </div>
      </header>
      <main>
        <ErrorBoundary key={pathname}>
          <Routes>
            <Route path="/" element={<Queue />} />
            <Route path="/new" element={<NewClaim />} />
            <Route path="/claims/:id" element={<Claim user={user} />} />
            <Route path="/metrics" element={<Metrics />} />
            <Route path="/accuracy" element={<Evals />} />
            <Route path="/audit" element={<Audit />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </ErrorBoundary>
      </main>
    </div>
  );
}
