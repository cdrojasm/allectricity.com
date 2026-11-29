import React from "react";
import { Lock } from "lucide-react";
import { blockedCopy } from "../agentAccess.js";

// Contextual wall (PR-65): shown above the chat composer while the agent is blocked, BEFORE the user writes.
export function AgentAccessBanner({ access, onShowPlans, onDrawPlan }) {
  const { title, body } = blockedCopy(access);
  return <div className="agent-access-banner" role="status" data-testid="agent-access-banner">
    <Lock size={16} aria-hidden="true"/>
    <div><strong>{title}</strong><p>{body}</p></div>
    <div className="agent-access-actions">
      <button type="button" className="button primary" onClick={onShowPlans}>Elegir plan o canjear código</button>
      <button type="button" className="button" onClick={onDrawPlan}>Dibujar el plano a mano</button>
    </div>
  </div>;
}
