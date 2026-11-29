import React, { useEffect, useState } from "react";
import { Check, Laptop, Monitor, Pencil, ShieldCheck, Smartphone, Tablet, X } from "lucide-react";
import { deviceHeaders } from "../authFetch.js";

// «Mis dispositivos»: los navegadores desde los que se ha entrado a la cuenta, con control sobre cada uno.
// El servidor ya sabe qué dispositivo es el actual (`is_current`); aquí solo se muestran y se piden las acciones.

const icons = { desktop: Monitor, mobile: Smartphone, tablet: Tablet };

async function request(token, url, options = {}) {
  const response = await fetch(url, { ...options, headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json", ...(options.headers || {}) } });
  if (response.status === 204) return null;
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `La operación falló (${response.status}).`);
  return body;
}

// «IP aproximada»: se oculta el último tramo para no mostrar la dirección completa en pantalla.
function approxIp(ip) {
  if (!ip) return "No disponible";
  if (ip.includes(".")) return ip.replace(/\.\d+$/, ".x");
  return ip.split(":").slice(0, 3).join(":") + ":…";
}

function lastUse(seconds) {
  const diff = Math.max(0, Date.now() / 1000 - seconds);
  if (diff < 120) return "Ahora mismo";
  if (diff < 3600) return `Hace ${Math.round(diff / 60)} minutos`;
  if (diff < 86400) return `Hace ${Math.round(diff / 3600)} horas`;
  return new Date(seconds * 1000).toLocaleDateString("es-CO", { day: "numeric", month: "long", year: "numeric" });
}

export function DevicesPage({ token, onNotice }) {
  const [devices, setDevices] = useState([]);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);

  async function reload() {
    try { setDevices(await request(token, "/api/v1/devices", { headers: deviceHeaders() })); setError(""); }
    catch (e) { setError(e.message); }
  }
  useEffect(() => { reload(); }, [token]);

  async function act(run, notice) {
    setBusy(true); setError("");
    try { await run(); if (notice) onNotice?.(notice); await reload(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  const patch = (device, body, notice) => act(() => request(token, `/api/v1/devices/${device.id}`, { method: "PATCH", body: JSON.stringify(body) }), notice);
  const close = (device) => {
    if (window.confirm(`¿Cerrar la sesión en «${device.name}»? Tendrá que iniciar sesión de nuevo.`))
      act(() => request(token, `/api/v1/devices/${device.id}`, { method: "DELETE" }), "Cerramos la sesión en ese dispositivo.");
  };
  const closeOthers = () => {
    if (window.confirm("¿Cerrar la sesión en todos los demás dispositivos?"))
      act(() => request(token, "/api/v1/devices/revoke-others", { method: "POST" }), "Cerramos la sesión en los demás dispositivos.");
  };
  const block = (device) => {
    if (window.confirm(`¿Bloquear «${device.name}»? No podrá volver a entrar a tu cuenta hasta que lo desbloquees.`))
      act(() => request(token, `/api/v1/devices/${device.id}/block`, { method: "POST" }), "Bloqueamos ese dispositivo.");
  };
  const unblock = (device) => act(() => request(token, `/api/v1/devices/${device.id}/unblock`, { method: "POST" }), "Desbloqueamos ese dispositivo.");
  const saveName = (device) => { patch(device, { name: draft }, "Guardamos el nombre."); setEditing(null); };

  const others = devices.filter((d) => !d.is_current && d.status === "active").length;
  return <section className="projects-page devices-page">
    <div className="projects-topline"><div><div className="eyebrow">ALLECTRICITY WORKSPACE / CUENTA</div><h1>Mis dispositivos</h1><p>Estos son los dispositivos desde los que has entrado a tu cuenta. Si ves uno que no reconoces, ciérrale la sesión o bloquéalo, y cambia tu contraseña.</p></div>
      <button className="button" disabled={busy || !others} onClick={closeOthers}>Cerrar sesión en los demás</button></div>
    {error && <div className="project-error" role="alert">{error}<button onClick={() => setError("")} aria-label="Cerrar"><X size={14}/></button></div>}
    <div className="projects-table-wrap"><table className="projects-table" data-testid="devices-table"><thead><tr><th>DISPOSITIVO</th><th>ÚLTIMO USO</th><th>IP APROXIMADA</th><th>ESTADO</th><th></th></tr></thead><tbody>
      {devices.map((device) => { const Icon = icons[device.kind] || Laptop; const active = device.status === "active"; return <tr key={device.id}>
        <td><span style={{ display: "inline-flex", gap: 10, alignItems: "center" }}><Icon size={20} aria-hidden="true" />
          {editing === device.id
            ? <span><input aria-label="Nombre del dispositivo" maxLength="80" autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && draft.trim()) saveName(device); if (e.key === "Escape") setEditing(null); }} /> <button className="icon-button" aria-label="Guardar nombre" disabled={!draft.trim()} onClick={() => saveName(device)}><Check size={14}/></button></span>
            : <span><strong>{device.name}</strong>{device.is_current && <> <span className="project-badge">Este dispositivo</span></>}{device.trusted && <> <ShieldCheck size={14} aria-label="De confianza" /></>}<small style={{ display: "block" }}>{device.browser} en {device.platform}</small></span>}
        </span></td>
        <td>{lastUse(device.last_seen)}</td>
        <td>{approxIp(device.ip_last)}</td>
        <td>{device.status === "blocked" ? "Bloqueado" : active ? "Con sesión" : "Sesión cerrada"}</td>
        <td><span style={{ display: "inline-flex", gap: 6, flexWrap: "wrap" }}>
          <button className="button" disabled={busy} onClick={() => { setEditing(device.id); setDraft(device.name); }}><Pencil size={13}/> Renombrar</button>
          {device.status !== "blocked" && <button className="button" disabled={busy} onClick={() => patch(device, { trusted: !device.trusted }, device.trusted ? "Quitamos la confianza." : "Marcamos el dispositivo como de confianza.")}>{device.trusted ? "Quitar confianza" : "Confiar"}</button>}
          {active && !device.is_current && <button className="button" disabled={busy} onClick={() => close(device)}>Cerrar sesión</button>}
          {!device.is_current && (device.status === "blocked" ? <button className="button" disabled={busy} onClick={() => unblock(device)}>Desbloquear</button> : <button className="button" disabled={busy} onClick={() => block(device)}>Bloquear</button>)}
        </span></td></tr>; })}
      {!devices.length && !error && <tr><td colSpan="5">Todavía no hay dispositivos registrados.</td></tr>}
    </tbody></table></div>
  </section>;
}
