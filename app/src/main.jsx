import React, { useEffect, useState } from "react";
import { BrandMark } from "./components/BrandMark.jsx";
import { createRoot } from "react-dom/client";
import { CircleAlert, CircleHelp, CreditCard, Layers, LayoutGrid, LogOut, PackageSearch, UserCog, X } from "lucide-react";
import { IconButton } from "./shared.jsx";
import { Login, ProjectsPage, ResetPasswordPage } from "./components/ProjectPages.jsx";
import { DashboardPage } from "./components/DashboardPage.jsx";
import { ProjectChatWorkspace } from "./components/ProjectChatWorkspace.jsx";
import { PublicStudyPage } from "./components/StudyPage.jsx";
import { MaterialCatalogSuite } from "./components/MaterialCatalogSuite.jsx";
import { UsersAdminPage } from "./components/UsersAdminPage.jsx";
import { BillingPage } from "./components/BillingPage.jsx";
import { TourProvider } from "./components/TourProvider.jsx";
import { HelpMenu } from "./components/HelpMenu.jsx";
import { EXPIRED_EVENT, installAuthenticatedFetch } from "./authFetch.js";
import "./styles.css";

// For about an hour the app lived under /app on a single domain; send those links to the same route at the root.
if (/^\/app(\/|$)/.test(window.location.pathname)) {
  window.history.replaceState({}, "", `${window.location.pathname.replace(/^\/app/, "") || "/"}${window.location.search}${window.location.hash}`);
}

const roleLabels = { super_admin: "Administrador", user_admin: "Administrador de usuarios", designer: "Diseñador", viewer: "Solo lectura" };

// Account menu under the avatar: it never signs out on a single click.
function AccountMenu({ user, onHome, onPlans, onLogout }) {
  const [open, setOpen] = useState(false);
  const box = React.useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onPointer = (event) => { if (!box.current?.contains(event.target)) setOpen(false); };
    const onKey = (event) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onPointer); document.removeEventListener("keydown", onKey); };
  }, [open]);
  const initials = `${user.first_name?.[0] || "U"}${user.last_name?.[0] || ""}`.toUpperCase();
  const name = [user.first_name, user.last_name].filter(Boolean).join(" ") || user.email;
  const run = (action) => () => { setOpen(false); action(); };
  return <div className="account-menu" ref={box}>
    <button className="avatar" aria-haspopup="menu" aria-expanded={open} aria-label={`Cuenta de ${name}`} onClick={() => setOpen((value) => !value)}>{initials}</button>
    {open && <div className="account-menu-popover" role="menu" aria-label="Cuenta">
      <div className="account-menu-user"><span className="avatar static">{initials}</span><div><strong>{name}</strong><small>{user.email}</small><small>{(user.roles || []).map((role) => roleLabels[role] || role).join(", ")}</small></div></div>
      <button role="menuitem" onClick={run(onHome)}><LayoutGrid size={15} />Inicio</button>
      <button role="menuitem" onClick={run(onPlans)}><CreditCard size={15} />Ir a mi plan</button>
      <button role="menuitem" className="danger" onClick={run(onLogout)}><LogOut size={15} />Cerrar sesión</button>
    </div>}
  </div>;
}

function App() {
  const publicStudy = window.location.pathname.match(/^\/e\/([^/]+)\/?$/);
  const resetPage = /^\/reset-password\/?$/.test(window.location.pathname);
  const [token, setToken] = useState(() => localStorage.getItem("spat_access_token"));
  const [user, setUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [notice, setNotice] = useState("");
  const [lastVisit, setLastVisit] = useState(null);
  const [tab, setTab] = useState("dashboard");
  const [activeProject, setActiveProject] = useState(null);
  // PR-65: may this account use the agent? Decided by the backend (same rule as every LLM call); re-read when the user
  // changes screen, so coming back from "Plan y facturación" after redeeming a code lifts the wall without a reload.
  const [agentAccess, setAgentAccess] = useState(null);
  useEffect(() => {
    if (!token || !user) return undefined;
    let live = true;
    fetch("/api/v1/billing/subscription", { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : null)).then((data) => { if (live && data?.agent_access) setAgentAccess(data.agent_access); }).catch(() => {});
    return () => { live = false; };
  }, [token, user, tab]);
  useEffect(() => installAuthenticatedFetch(), []);
  useEffect(() => {
    const markExpired = () => setSessionExpired(true);
    window.addEventListener(EXPIRED_EVENT, markExpired);
    return () => window.removeEventListener(EXPIRED_EVENT, markExpired);
  }, []);
  useEffect(() => {
    let cancelled = false;
    if (publicStudy || resetPage) { setAuthChecking(false); return () => { cancelled = true; }; }
    if (!token) {
      localStorage.removeItem("spat_access_token");
      if (window.location.pathname !== "/login") window.history.replaceState({}, "", "/login");
      setAuthChecking(false);
      return () => { cancelled = true; };
    }
    fetch("/api/v1/auth/me", { headers: { Authorization: `Bearer ${token}` } })
      .then(async (response) => {
        if (!response.ok) throw Object.assign(new Error("Session validation failed"), { status: response.status });
        return response.json();
      })
      .then((profile) => {
        if (cancelled) return;
        setUser(profile);
        if (window.location.pathname === "/login") window.history.replaceState({}, "", "/");
      })
      .catch((error) => {
        if (cancelled) return;
        if (error.status === 401) setSessionExpired(true);
        else {
          localStorage.removeItem("spat_access_token");
          localStorage.removeItem("spat_refresh_token");
          localStorage.removeItem("spat_access_expires_at");
          setToken(null);
          setUser(null);
          if (window.location.pathname !== "/login") window.history.replaceState({}, "", "/login");
        }
      })
      .finally(() => { if (!cancelled) setAuthChecking(false); });
    return () => { cancelled = true; };
  }, [token]);
  useEffect(() => {
    if (!user?.id) return;
    const key = `allectricity_last_visit:${user.id}`;
    const legacyKey = `terra_last_visit:${user.id}`;
    const previousVisit = Number(localStorage.getItem(key) || localStorage.getItem(legacyKey));
    if (previousVisit) localStorage.removeItem(legacyKey);
    setLastVisit(previousVisit || null);
    const now = Date.now();
    const daysKey = `allectricity_visit_days:${user.id}`;
    let days = [];
    try { days = JSON.parse(localStorage.getItem(daysKey) || "[]"); } catch { days = []; }
    const currentDate = new Date(now);
    const today = `${currentDate.getFullYear()}-${String(currentDate.getMonth() + 1).padStart(2, "0")}-${String(currentDate.getDate()).padStart(2, "0")}`;
    const safeDays = Array.isArray(days) ? days : [];
    localStorage.setItem(daysKey, JSON.stringify([...new Set([...safeDays, today])].sort().slice(-90)));
    localStorage.setItem(key, String(now));
  }, [user?.id]);
  useEffect(() => {
    if (publicStudy || !token || !user) return undefined;
    let live = true;
    async function syncRoute() {
      const match = window.location.pathname.match(/^\/project\/([^/]+)\/?$/);
      if (match) {
        try {
          const response = await fetch(`/api/v1/projects/${encodeURIComponent(match[1])}`, { headers: { Authorization: `Bearer ${token}` } });
          const project = await response.json();
          if (!response.ok) throw new Error(project.detail || "Proyecto no encontrado.");
          if (live) { setActiveProject(project); setTab("workspace"); }
        } catch (error) {
          if (live) { setActiveProject(null); setTab("projects"); setNotice(error.message); }
        }
      } else if (window.location.pathname === "/projects") {
        setActiveProject(null); setTab("projects");
      } else if (window.location.pathname === "/catalog") {
        setActiveProject(null); setTab("catalog");
      } else if (window.location.pathname === "/plans") {
        setActiveProject(null); setTab("plans");
      } else if (window.location.pathname === "/users" && user?.roles?.includes("super_admin")) {
        setActiveProject(null); setTab("users");
      } else {
        setActiveProject(null); setTab("dashboard");
      }
    }
    syncRoute();
    window.addEventListener("popstate", syncRoute);
    return () => { live = false; window.removeEventListener("popstate", syncRoute); };
  }, [token, user]);
  function openProject(project) {
    window.history.pushState({}, "", `/project/${encodeURIComponent(project.id)}`);
    setActiveProject(project);
    setTab("workspace");
  }
  // onClick handlers pass the event: only an explicit `true` opens the creation dialog (/projects?nuevo=1).
  function showProjects(create) {
    window.history.pushState({}, "", create === true ? "/projects?nuevo=1" : "/projects");
    setActiveProject(null);
    setTab("projects");
  }
  function showDashboard() {
    window.history.pushState({}, "", "/");
    setActiveProject(null);
    setTab("dashboard");
  }
  const [catalogProjectId, setCatalogProjectId] = useState(null);
  function showCatalog(projectId) {
    window.history.pushState({}, "", "/catalog");
    setCatalogProjectId(typeof projectId === "string" ? projectId : null);
    setActiveProject(null);
    setTab("catalog");
  }
  const canManageUsers = Boolean(user?.roles?.includes("super_admin"));
  function showPlans() {
    window.history.pushState({}, "", "/plans");
    setActiveProject(null);
    setTab("plans");
  }
  function showUsers() {
    window.history.pushState({}, "", "/users");
    setActiveProject(null);
    setTab("users");
  }
  function acceptToken(pair) {
    const accessToken = typeof pair === "string" ? pair : pair.access_token;
    localStorage.setItem("spat_access_token", accessToken);
    if (pair.refresh_token) localStorage.setItem("spat_refresh_token", pair.refresh_token);
    if (pair.expires_in) localStorage.setItem("spat_access_expires_at", String(Date.now() + Number(pair.expires_in) * 1000));
    setSessionExpired(false);
    setAuthChecking(true);
    setToken(accessToken);
  }
  function logout() {
    localStorage.removeItem("spat_access_token");
    localStorage.removeItem("spat_refresh_token");
    localStorage.removeItem("spat_access_expires_at");
    setToken(null);
    setUser(null);
    setSessionExpired(false);
  }
  function goToLogin() {
    logout();
    window.history.replaceState({}, "", "/login");
  }
  function exitExpiredSession() {
    logout();
    window.history.replaceState({}, "", "/");
  }
  useEffect(() => {
    if (!notice) return undefined;
    const id = setTimeout(() => setNotice(""), 5000);
    return () => clearTimeout(id);
  }, [notice]);
  if (authChecking) return <main className="login-page"><div className="login-loading">Cargando tu espacio de trabajo…</div></main>;
  if (resetPage) return <ResetPasswordPage />;
  if (publicStudy) return <PublicStudyPage slug={decodeURIComponent(publicStudy[1])} />;
  if (!token || !user) return <><Login onLogin={acceptToken} />{sessionExpired && <SessionExpiredDialog onExit={exitExpiredSession} onLogin={goToLogin} />}</>;
  return (
    <TourProvider token={token} user={user} onNotice={setNotice}>
    <div className="app-shell">
      <nav className="rail" aria-label="Main navigation">
        <a className="brand" href="/" aria-label="Allectricity home" onClick={(event) => { event.preventDefault(); showDashboard(); }}>
          <BrandMark size={34} title="Allectricity" />
        </a>
        <div className="rail-top">
          <IconButton title="Dashboard" className={`rail-button ${tab === "dashboard" ? "active" : ""}`} onClick={showDashboard}><LayoutGrid size={21} /></IconButton>
          <IconButton title="Proyectos" aria-label="Proyectos" className={`rail-button ${tab === "projects" ? "active" : ""}`} onClick={showProjects}><Layers size={21} /></IconButton>
          <IconButton title="Catálogo de materiales" aria-label="Catálogo de materiales" className={`rail-button ${tab === "catalog" ? "active" : ""}`} onClick={() => showCatalog()}><PackageSearch size={21} /></IconButton>
          <IconButton title="Plan y facturación" aria-label="Plan y facturación" className={`rail-button ${tab === "plans" ? "active" : ""}`} onClick={showPlans}><CreditCard size={21} /></IconButton>
          {canManageUsers && <IconButton title="Usuarios" aria-label="Usuarios" className={`rail-button ${tab === "users" ? "active" : ""}`} onClick={showUsers}><UserCog size={21} /></IconButton>}
        </div>
        <div className="rail-bottom">
          <HelpMenu />
          <AccountMenu user={user} onHome={showDashboard} onPlans={showPlans} onLogout={logout} />
        </div>
      </nav>
      {tab === "users" && canManageUsers ? <UsersAdminPage token={token} onNotice={setNotice} /> : tab === "plans" ? <BillingPage token={token} user={user} onNotice={setNotice} /> : tab === "projects" ? <ProjectsPage token={token} onNotice={setNotice} onOpen={openProject} /> : tab === "catalog" ? <MaterialCatalogSuite token={token} userId={user.id} initialProjectId={catalogProjectId} onNotice={setNotice} /> : activeProject ? <ProjectChatWorkspace onOpenCatalog={showCatalog} agentAccess={agentAccess} onShowPlans={showPlans} project={activeProject} token={token} userId={user.id} onBack={showProjects} onNotice={setNotice} /> : <DashboardPage token={token} user={user} lastVisit={lastVisit} onOpen={openProject} onShowProjects={showProjects} onShowPlans={showPlans} agentAccess={agentAccess} />}
      {notice && (
        <div className="toast" role="status">
          <CircleHelp size={18} />
          {notice}
          <IconButton
            title="Dismiss notification"
            onClick={() => setNotice("")}
          >
            <X size={15} />
          </IconButton>
        </div>
      )}
      {sessionExpired && <SessionExpiredDialog onExit={exitExpiredSession} onLogin={goToLogin} />}
    </div>
    </TourProvider>
  );
}

function SessionExpiredDialog({ onExit, onLogin }) {
  return <div className="session-expired-backdrop"><section className="session-expired-dialog" role="alertdialog" aria-modal="true" aria-labelledby="session-expired-title" aria-describedby="session-expired-description">
    <span className="session-expired-icon"><CircleAlert size={23}/></span>
    <div className="eyebrow">SEGURIDAD DE LA CUENTA</div>
    <h2 id="session-expired-title">Tu sesión ya expiró</h2>
    <p id="session-expired-description">Por seguridad, terminamos esta sesión. Vuelve a iniciar sesión para continuar.</p>
    <div className="session-expired-actions"><button className="button" onClick={onExit}><LogOut size={15}/>Salir</button><button className="button primary" onClick={onLogin}>Ir al login</button></div>
  </section></div>;
}

createRoot(document.getElementById("root")).render(<App />);
