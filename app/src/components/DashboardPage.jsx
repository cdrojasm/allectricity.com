import React, { useEffect, useState } from "react";
import { Activity, ArrowRight, Box, CalendarClock, Check, Layers, Sparkles } from "lucide-react";
import { DesignStatusBadge } from "../shared.jsx";
import { featureLabel } from "../labels.js";
import { WelcomeChoice } from "./WelcomeChoice.jsx";
import { readWelcomeSeen, shouldShowWelcomeChoice, writeWelcomeSeen } from "../agentAccess.js";
import { computeActivationChecklist, isExampleProject, readHidden, shouldShowChecklist, writeHidden } from "../activationChecklist.js";


function formatDate(timestamp, includeTime = false) {
  if (!timestamp) return "Sin registro";
  const date = new Date(timestamp > 10_000_000_000 ? timestamp : timestamp * 1000);
  if (!Number.isFinite(date.getTime())) return "Sin registro";
  return date.toLocaleString("es-CO", includeTime
    ? { dateStyle: "medium", timeStyle: "short" }
    : { dateStyle: "medium" });
}

function dateKey(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function DashboardPage({ token, user, lastVisit, onOpen, onShowProjects, onShowPlans, agentAccess }) {
  const [projects, setProjects] = useState([]);
  const [tokensUsed, setTokensUsed] = useState(null);
  const [features, setFeatures] = useState([]);
  const [dailyTokens, setDailyTokens] = useState([]);
  const [visitDays, setVisitDays] = useState([]);
  const [error, setError] = useState("");
  const [hiddenChecklist, setHiddenChecklist] = useState(() => readHidden(user.id));
  const [loaded, setLoaded] = useState(false);
  const [exampleBusy, setExampleBusy] = useState(false);
  const [welcomeSeen, setWelcomeSeen] = useState(() => readWelcomeSeen(user.id));

  async function openExample() {
    setExampleBusy(true);
    setError("");
    try {
      const response = await fetch("/api/v1/examples/proyecto", { method: "POST", headers: { Authorization: `Bearer ${token}` } });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "No se pudo crear el ejemplo.");
      onOpen(data.project);
    } catch (e) { setError(e.message); }
    finally { setExampleBusy(false); }
  }

  // PR-65: a brand-new account without tokens sees, once, what is free and what needs a plan.
  const showWelcome = loaded && shouldShowWelcomeChoice({ access: agentAccess, projects, seen: welcomeSeen });
  function dismissWelcome() { writeWelcomeSeen(user.id); setWelcomeSeen(true); }
  function chooseWelcome(choice) {
    dismissWelcome();
    if (choice === "example") openExample();
    else if (choice === "manual") onShowProjects(true);
    else onShowPlans?.();
  }

  function hideChecklist() { writeHidden(user.id); setHiddenChecklist(true); }

  function runChecklistStep(checklist) {
    if (checklist.current?.id === "create" || !checklist.target) onShowProjects(true);
    else onOpen(checklist.target);
  }

  useEffect(() => {
    let live = true;
    const headers = { Authorization: `Bearer ${token}` };
    async function load() {
      try {
        const response = await fetch("/api/v1/projects", { headers });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "No se pudieron cargar los proyectos.");
        if (live) setProjects(data.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0)));
      } catch (e) { if (live) setError(e.message); }
      if (live) setLoaded(true);
      try {
        const response = await fetch("/api/v1/budgets", { headers });
        if (!response.ok) throw new Error("Consumo no disponible");
        const budgets = await response.json();
        if (live) setTokensUsed(budgets.reduce((sum, budget) => sum + Number(budget.used_tokens || 0), 0));
        const since = Math.floor(Date.now() / 1000) - 7 * 24 * 60 * 60;
        const usageRows = await Promise.all(budgets.map(async (budget) => {
          try {
            const usageResponse = await fetch(`/api/v1/budgets/${encodeURIComponent(budget.id)}/usage?since=${since}&limit=1000`, { headers });
            return usageResponse.ok ? usageResponse.json() : [];
          } catch { return []; }
        }));
        const totals = new Map();
        usageRows.flat().forEach((row) => {
          const date = dateKey(new Date(Number(row.created_at) * 1000));
          totals.set(date, (totals.get(date) || 0) + Number(row.total_tokens || 0));
        });
        if (live) setDailyTokens([...totals].sort(([a], [b]) => a.localeCompare(b)).slice(-7));
      } catch { if (live) setTokensUsed(undefined); }
      try {
        const legacyKey = `terra_recent_features:${user.id}`;
        const key = `allectricity_recent_features:${user.id}`;
        const recent = JSON.parse(localStorage.getItem(key) || localStorage.getItem(legacyKey) || "[]");
        if (Array.isArray(recent)) {
          localStorage.setItem(key, JSON.stringify(recent));
          localStorage.removeItem(legacyKey);
        }
        if (live && Array.isArray(recent)) setFeatures(recent.slice(0, 6));
      } catch { if (live) setFeatures([]); }
      try {
        const days = JSON.parse(localStorage.getItem(`allectricity_visit_days:${user.id}`) || "[]");
        if (live && Array.isArray(days)) setVisitDays(days.slice(-7));
      } catch { if (live) setVisitDays([]); }
    }
    load();
    return () => { live = false; };
  }, [token, user.id]);

  // Activity of projects that no longer exist is not shown.
  const visibleFeatures = features.filter((item) => projects.some((project) => project.name === item.projectName));
  const tokenByDay = Object.fromEntries(dailyTokens);
  const chartCalendar = Array.from({ length: 7 }, (_, index) => {
    const date = new Date();
    date.setHours(12, 0, 0, 0);
    date.setDate(date.getDate() - (6 - index));
    const key = dateKey(date);
    return { key, visited: visitDays.includes(key), tokens: Number(tokenByDay[key] || 0), label: date.toLocaleDateString("es-CO", { weekday: "short", day: "2-digit" }) };
  });
  const checklist = computeActivationChecklist(projects);
  const hasExample = projects.some(isExampleProject);
  const maxDailyTokens = Math.max(1, ...chartCalendar.map((day) => day.tokens));
  return <main className="dashboard-page">
    <header className="dashboard-heading"><div><div className="eyebrow">ALLECTRICITY WORKSPACE / INICIO</div><h1>Hola, {user.first_name || ""}</h1><p>Resumen de tus proyectos y actividad reciente.</p></div><button className="button primary" data-tour="home-projects" onClick={onShowProjects}><Layers size={15}/> Ver proyectos <ArrowRight size={14}/></button></header>
    {showWelcome && <WelcomeChoice busy={exampleBusy} onChoose={chooseWelcome} onSkip={dismissWelcome}/>}
    {loaded && !showWelcome && shouldShowChecklist(checklist, hiddenChecklist) && <section className="dashboard-card activation-checklist" aria-label="Primeros pasos">
      <div className="dashboard-section-heading"><div><Sparkles size={17}/><h2>Primeros pasos</h2></div><button className="text-button" onClick={hideChecklist}>Ocultar</button></div>
      <ol className="activation-steps">{checklist.steps.map((step) => <li key={step.id} className={step.done ? "done" : step.id === checklist.current?.id ? "current" : ""} aria-current={step.id === checklist.current?.id ? "step" : undefined}>
        <span className="activation-mark" aria-hidden="true">{step.done ? <Check size={13}/> : null}</span>
        <span className="activation-title">{step.title}</span>
        {step.id === checklist.current?.id && <button className="button primary" onClick={() => runChecklistStep(checklist)}>{step.action} <ArrowRight size={14}/></button>}
      </li>)}</ol>
    </section>}
    {error && <div className="project-error" role="alert">{error}</div>}
    <section className="dashboard-metrics" aria-label="Resumen de cuenta">
      <article className="dashboard-metric"><span><Layers size={17}/> Proyectos</span><strong>{projects.length}</strong><small>Proyectos de tu cuenta</small></article>
      <article className="dashboard-metric"><span><Activity size={17}/> Tokens consumidos</span><strong>{tokensUsed === null ? "…" : tokensUsed === undefined ? "—" : Number(tokensUsed).toLocaleString("es-CO")}</strong><small>{tokensUsed === null ? "Cargando consumo…" : tokensUsed === undefined ? "Consumo no disponible para tu cuenta" : "Total registrado en tus presupuestos"}</small></article>
      <article className="dashboard-metric"><span><CalendarClock size={17}/> Última visita</span><strong className="dashboard-date">{formatDate(lastVisit || user.last_login_at)}</strong><small>Fecha de última visita registrada</small></article>
    </section>
    <div className="dashboard-content-grid">
      <section className="dashboard-card dashboard-projects"><div className="dashboard-section-heading"><div><Layers size={17}/><h2>Tus proyectos</h2></div><div>{!hasExample && loaded && <button className="text-button" onClick={openExample} disabled={exampleBusy}>{exampleBusy ? "Preparando ejemplo…" : "Ver un ejemplo"}</button>}<button className="text-button" onClick={onShowProjects}>Administrar <ArrowRight size={13}/></button></div></div>
        {projects.length ? <div className="dashboard-project-list">{projects.map((project) => <button className="dashboard-project-row" key={project.id} onClick={() => onOpen(project)}><span className="dashboard-project-mark"><Box size={17}/></span><span className="dashboard-project-info"><strong>{project.name} <DesignStatusBadge status={project.design_status}/></strong><small>{[project.city, project.country].filter(Boolean).join(", ") || project.description || "Sin ubicación"}</small></span><span className="dashboard-project-date">{formatDate(project.updated_at)}<ArrowRight size={14}/></span></button>)}</div> : <div className="dashboard-empty"><Layers size={25}/><strong>Aún no tienes proyectos</strong><span>Crea un proyecto para empezar a trabajar.</span><button className="button" onClick={() => onShowProjects(true)}>Crear proyecto</button><button className="button" onClick={openExample} disabled={exampleBusy}>{exampleBusy ? "Preparando ejemplo…" : "Ver un ejemplo"}</button></div>}
      </section>
      <section className="dashboard-card dashboard-activity"><div className="dashboard-section-heading"><div><Sparkles size={17}/><h2>Funciones usadas recientemente</h2></div></div>
        {visibleFeatures.length ? <ul className="dashboard-feature-list">{visibleFeatures.map((item, index) => <li key={`${item.usedAt}-${index}`}><span className="dashboard-feature-icon"><Activity size={15}/></span><span><strong>{featureLabel(item.feature)}</strong><small>{item.projectName || "Proyecto"} · {formatDate(item.usedAt, true)}</small></span></li>)}</ul> : <div className="dashboard-empty compact"><Sparkles size={23}/><strong>Sin actividad reciente</strong><span>Las funciones que abras aparecerán aquí.</span></div>}
      </section>
    </div>
    <section className="dashboard-charts" aria-label="Uso y visitas">
      <article className="dashboard-card dashboard-chart-card"><div className="dashboard-section-heading"><div><Activity size={17}/><h2>Tokens usados por día</h2></div><small>Últimos 7 días</small></div><div className="dashboard-chart-bars" role="img" aria-label="Tokens consumidos por día">{dailyTokens.length ? chartCalendar.map((day) => <div className="dashboard-chart-column" key={day.key} title={`${day.key}: ${day.tokens.toLocaleString("es-CO")} tokens`}><strong>{day.tokens.toLocaleString("es-CO")}</strong><span style={{ height: `${Math.max(5, day.tokens / maxDailyTokens * 100)}%` }}/><small>{day.label}</small></div>) : <p className="dashboard-chart-empty">Aún no hay consumo registrado.</p>}</div></article>
      <article className="dashboard-card dashboard-chart-card"><div className="dashboard-section-heading"><div><CalendarClock size={17}/><h2>Días visitados</h2></div><small>Últimos 7 días</small></div><div className="dashboard-chart-bars dashboard-visit-chart" role="img" aria-label="Días visitados en los últimos 7 días">{chartCalendar.map((day) => <div className="dashboard-chart-column" key={day.key} title={`${day.key}: ${day.visited ? "Visitado" : "Sin visita"}`}><span className={day.visited ? "visited" : "not-visited"} style={{ height: day.visited ? "100%" : "12%" }}/><small>{day.label}</small></div>)}</div></article>
    </section>
  </main>;
}

export { DashboardPage };
