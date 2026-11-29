import React, { useEffect, useRef, useState } from "react";
import { BookOpen, CircleHelp, Compass, Sparkles } from "lucide-react";
import { useTour } from "./TourProvider.jsx";

// The `?` button of the rail. It used to open /ayuda directly; now it offers that and, when there are tours, a replay.
export function HelpMenu() {
  const { replayable, releases = [], replay } = useTour();
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const openDocs = () => window.open("/ayuda", "_blank", "noopener,noreferrer");
  useEffect(() => {
    if (!open) return undefined;
    const onPointer = (event) => { if (!box.current?.contains(event.target)) setOpen(false); };
    const onKey = (event) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onPointer); document.removeEventListener("keydown", onKey); };
  }, [open]);
  if (!replayable.length && !releases.length) return <button className="icon-button" title="Documentación" aria-label="Abrir documentación" onClick={openDocs}><CircleHelp size={20} /></button>;
  const run = (action) => () => { setOpen(false); action(); };
  return <div className="account-menu help-menu" ref={box}>
    <button className="icon-button" title="Ayuda" aria-label="Ayuda" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((value) => !value)}><CircleHelp size={20} /></button>
    {open && <div className="account-menu-popover" role="menu" aria-label="Ayuda">
      <button role="menuitem" onClick={run(openDocs)}><BookOpen size={15} />Abrir documentación</button>
      {replayable.map((tour) => <button role="menuitem" key={tour.id} onClick={run(() => replay(tour.id))}><Compass size={15} />Repetir el recorrido</button>)}
      {releases.map((tour) => <button role="menuitem" key={tour.id} title={tour.summary} onClick={run(() => replay(tour.id))}><Sparkles size={15} />Novedad · {tour.title || tour.id}</button>)}
    </div>}
  </div>;
}
