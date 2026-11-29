import React, { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { TOURS, tourById } from "../tours/index.js";
import { anchorName, kindOf, pickTour } from "../tours/tourLogic.js";

// Guided tours. A tour is a JSON file in src/tours/; its progress lives in the backend (GET/PUT /api/v1/me/tours).
// A stop is shown when its [data-tour] anchor appears in the page (an event), never after a timer.
// Progress doubles as the metrics: `seen` + step is the last stop reached, `completed` or `dismissed` + step is how it ended.

const TourContext = createContext(null);
const NOOP = { replayable: [], replay: () => {}, active: null };
export const useTour = () => useContext(TourContext) || NOOP;

const RELEASE_KEY = "spat_tour_release_shown"; // sessionStorage: one release tour per browser session
const selectorFor = (step) => `[data-tour="${anchorName(step.anchor)}"]`;
const visible = (element) => Boolean(element) && element.getClientRects().length > 0;

function sessionFlag(write) {
  try { if (write) sessionStorage.setItem(RELEASE_KEY, "1"); return sessionStorage.getItem(RELEASE_KEY) === "1"; } catch { return false; }
}

/** The anchor element for the current step, re-resolved whenever the DOM changes (the page may not have it yet). */
function useAnchor(selector) {
  const [element, setElement] = useState(null);
  useEffect(() => {
    if (!selector) { setElement(null); return undefined; }
    let frame = 0;
    const find = () => { frame = 0; const found = document.querySelector(selector); setElement((previous) => { const next = visible(found) ? found : null; return previous === next ? previous : next; }); };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(find); };
    find();
    const observer = new MutationObserver(schedule);
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "style", "class"] });
    window.addEventListener("resize", schedule);
    return () => { observer.disconnect(); window.removeEventListener("resize", schedule); if (frame) cancelAnimationFrame(frame); };
  }, [selector]);
  return element;
}

function Balloon({ tour, index, anchor, onNext, onSkip }) {
  const step = tour.steps[index];
  const last = index === tour.steps.length - 1;
  const box = useRef(null);
  const [place, setPlace] = useState(null);

  useLayoutEffect(() => {
    anchor.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    let frame = 0;
    const measure = () => {
      frame = 0;
      const rect = anchor.getBoundingClientRect();
      const width = Math.min(320, window.innerWidth - 24);
      const height = box.current?.offsetHeight || 160;
      const below = rect.bottom + 12 + height <= window.innerHeight || rect.top - 12 - height < 0;
      const top = Math.max(12, Math.min(below ? rect.bottom + 12 : rect.top - 12 - height, window.innerHeight - height - 12));
      let left = Math.max(12, Math.min(rect.left + rect.width / 2 - width / 2, window.innerWidth - width - 12));
      let topAt = top;
      // placement "right": beside the control instead of over it (the chat composer has its example chips just above).
      if (step.placement === "right" && rect.right + 12 + width <= window.innerWidth) {
        left = rect.right + 12;
        topAt = Math.max(12, Math.min(rect.bottom - height, window.innerHeight - height - 12));
      }
      setPlace({ top: topAt, left, width, ring: { top: rect.top - 4, left: rect.left - 4, width: rect.width + 8, height: rect.height + 8 } });
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(measure); };
    measure();
    window.addEventListener("resize", schedule);
    window.addEventListener("scroll", schedule, true);
    return () => { window.removeEventListener("resize", schedule); window.removeEventListener("scroll", schedule, true); if (frame) cancelAnimationFrame(frame); };
  }, [anchor, index]);

  // Focus moves into the balloon and returns to where the user was when the stop closes.
  useEffect(() => {
    const previous = document.activeElement;
    box.current?.focus({ preventScroll: true });
    return () => { if (previous && document.contains(previous) && previous !== document.body) previous.focus?.({ preventScroll: true }); };
  }, [index]);

  const onKeyDown = (event) => {
    if (event.key === "Escape") { event.stopPropagation(); onSkip(); }
    if (event.key === "Tab") { // keep Tab inside the two buttons while the balloon has focus
      const items = [...box.current.querySelectorAll("button")];
      const first = items[0], end = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); end.focus(); }
      else if (!event.shiftKey && document.activeElement === end) { event.preventDefault(); first.focus(); }
    }
  };

  const titleId = `tour-title-${tour.id}-${index}`;
  const bodyId = `tour-body-${tour.id}-${index}`;
  return createPortal(<>
    {place && <span className="tour-ring" aria-hidden="true" style={place.ring} />}
    <section ref={box} className="tour-balloon" role="dialog" aria-modal="false" aria-labelledby={titleId} aria-describedby={bodyId} tabIndex={-1}
      onKeyDown={onKeyDown} style={place ? { top: place.top, left: place.left, width: place.width } : { visibility: "hidden" }}>
      <header><small aria-live="polite">Recorrido · {index + 1} de {tour.steps.length}</small>
        <button type="button" className="icon-button" aria-label="Saltar el recorrido" onClick={onSkip}><X size={14} /></button></header>
      <strong id={titleId}>{step.title}</strong>
      <p id={bodyId}>{step.body}</p>
      <footer><button type="button" className="text-button" onClick={onSkip}>Saltar</button>
        <button type="button" className="button primary" onClick={onNext}>{last ? "Listo" : "Siguiente"}</button></footer>
    </section>
  </>, document.body);
}

export function TourProvider({ token, user, onNotice, children }) {
  const [progress, setProgress] = useState(null); // tour_id -> row; null until loaded
  const [active, setActive] = useState(null); // { tour, index } or null
  const sent = useRef("");
  const dismissedNow = useRef(new Set()); // skipped in this page load: do not re-offer before the PUT lands

  const save = useCallback((tour, status, step) => {
    const body = { version: tour.version, status, step };
    setProgress((rows) => ({ ...rows, [tour.id]: { tour_id: tour.id, ...body } }));
    fetch(`/api/v1/me/tours/${tour.id}`, { method: "PUT", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .catch(() => {}); // a lost report only means the tour may be offered once more
  }, [token]);

  useEffect(() => {
    let cancelled = false;
    setProgress(null);
    fetch("/api/v1/me/tours", { headers: { Authorization: `Bearer ${token}` } })
      .then((response) => (response.ok ? response.json() : { items: [] }))
      .then((data) => { if (!cancelled) setProgress(Object.fromEntries((data.items || []).map((row) => [row.tour_id, row]))); })
      .catch(() => { if (!cancelled) setProgress({}); });
    return () => { cancelled = true; };
  }, [token]);

  // Decide which tour to offer once the state is known (and again if the user finishes one: the next may apply).
  useEffect(() => {
    if (!progress || active) return;
    const offered = pickTour({ tours: TOURS.filter((tour) => !dismissedNow.current.has(tour.id)), user, progress, releaseShown: sessionFlag(false) });
    if (offered) setActive({ tour: offered.tour, index: offered.step });
  }, [progress, active, user]);

  const current = active && active.tour.steps[active.index];
  const anchor = useAnchor(current ? selectorFor(current) : null);

  // Reaching a stop is the per-stop metric; the first stop of a release tour uses up the session's release slot.
  useEffect(() => {
    if (!active || !anchor) return;
    const key = `${active.tour.id}:${active.tour.version}:${active.index}`;
    if (sent.current === key) return;
    sent.current = key;
    if (kindOf(active.tour) === "release") sessionFlag(true);
    save(active.tour, "seen", active.index);
  }, [active, anchor, save]);

  const finish = useCallback((status) => {
    if (!active) return;
    const { tour, index } = active;
    if (status === "dismissed") dismissedNow.current.add(tour.id);
    save(tour, status, index);
    setActive(null);
  }, [active, save]);

  const next = useCallback(() => {
    if (!active) return;
    if (active.index >= active.tour.steps.length - 1) { finish("completed"); return; }
    setActive({ ...active, index: active.index + 1 });
  }, [active, finish]);

  // Catch-up: when the user did what the stop asks by another route (e.g. created the project from the checklist), the
  // current anchor is gone but a later stop's anchor is on screen: continue from there instead of waiting forever.
  useEffect(() => {
    if (!active || anchor) return undefined;
    const jump = () => {
      const later = active.tour.steps.findIndex((step, i) => i > active.index && document.querySelector(selectorFor(step)));
      if (later > -1) setActive({ ...active, index: later });
    };
    // Wait for the page to settle (a few hundred ms without DOM changes) so the first stop that really exists wins,
    // not whichever control happened to mount first.
    let timer = null;
    const settle = () => { clearTimeout(timer); timer = setTimeout(jump, 400); };
    settle();
    const observer = new MutationObserver(settle);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => { clearTimeout(timer); observer.disconnect(); };
  }, [active, anchor]);

  // Using the highlighted control itself counts as having seen the stop.
  useEffect(() => {
    if (!anchor) return undefined;
    const onClick = () => next();
    // Typing in the highlighted control (the chat composer) is also doing what the stop asks.
    anchor.addEventListener("click", onClick, { once: true });
    anchor.addEventListener("input", onClick, { once: true });
    return () => { anchor.removeEventListener("click", onClick); anchor.removeEventListener("input", onClick); };
  }, [anchor, next]);

  const replayable = useMemo(() => TOURS.filter((tour) => kindOf(tour) === "onboarding"), []);
  const replay = useCallback((id) => {
    const tour = tourById(id);
    if (!tour) return;
    dismissedNow.current.delete(id);
    sent.current = "";
    // Start at the first stop whose control is on screen, so the replay never opens on an invisible anchor.
    const shown = tour.steps.findIndex((step) => visible(document.querySelector(selectorFor(step))));
    setActive({ tour, index: Math.max(shown, 0) });
    if (shown < 0) onNotice?.("El recorrido continuará cuando llegues a esa pantalla. Empieza desde Inicio.");
  }, [onNotice]);

  // "Qué hay de nuevo": release tours, newest first, listed in the help menu (they can be replayed like the welcome tour).
  const releases = useMemo(() => TOURS.filter((tour) => kindOf(tour) === "release").sort((a, b) => String(b.since_release).localeCompare(String(a.since_release))), []);
  const value = useMemo(() => ({ replayable, releases, replay, active }), [replayable, releases, replay, active]);
  return <TourContext.Provider value={value}>
    {children}
    {active && anchor && <Balloon key={`${active.tour.id}-${active.index}`} tour={active.tour} index={active.index} anchor={anchor}
      onNext={next} onSkip={() => finish("dismissed")} />}
  </TourContext.Provider>;
}
