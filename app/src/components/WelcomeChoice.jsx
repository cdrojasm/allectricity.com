import React from "react";
import { Bot, Calculator, Eye } from "lucide-react";

// First entry of a brand-new account without a token budget (PR-65): say up front what is free and what needs a plan,
// instead of letting the first message to the agent hit a wall. Shown once (see agentAccess.js).
export function WelcomeChoice({ busy, onChoose, onSkip }) {
  const options = [
    { id: "example", icon: Eye, title: "Ver un ejemplo ya calculado", body: "Abre una subestación terminada y mira qué entrega Allectricity.", tag: "Gratis", action: busy ? "Preparando ejemplo…" : "Ver el ejemplo" },
    { id: "manual", icon: Calculator, title: "Calcular a mano", body: "Crea tu proyecto, dibuja el plano y llena los parámetros. El cálculo no gasta tokens.", tag: "Gratis", action: "Crear mi proyecto" },
    { id: "agent", icon: Bot, title: "Usar el agente", body: "Descríbele la subestación o sube tus documentos y arma el diseño contigo.", tag: "Requiere plan o código de licencia", action: "Elegir plan o canjear código" },
  ];
  return <section className="dashboard-card welcome-choice" aria-label="Cómo quieres empezar">
    <div className="dashboard-section-heading"><div><h2>¿Cómo quieres empezar?</h2></div><button className="text-button" onClick={onSkip}>Ahora no</button></div>
    <div className="welcome-choice-grid">
      {options.map(({ id, icon: Icon, title, body, tag, action }) => <article key={id} className={`welcome-choice-card ${id === "agent" ? "paid" : ""}`}>
        <Icon size={20} aria-hidden="true"/>
        <strong>{title}</strong>
        <small className="welcome-choice-tag">{tag}</small>
        <p>{body}</p>
        <button type="button" className={id === "agent" ? "button" : "button primary"} disabled={busy && id === "example"} onClick={() => onChoose(id)}>{action}</button>
      </article>)}
    </div>
  </section>;
}
