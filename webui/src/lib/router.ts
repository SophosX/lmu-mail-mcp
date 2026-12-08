import { useEffect, useState } from "react";

/** Minimaler Router (History-API) - reicht fuer die wenigen Ansichten und spart eine Abhaengigkeit. */
const scrollPos = new Map<string, number>();
if (typeof history !== "undefined") history.scrollRestoration = "manual";
const here = () => location.pathname + location.search;

export function navigate(to: string, replace = false) {
  if (to === location.pathname + location.search) return;
  if (!replace) scrollPos.set(here(), window.scrollY);
  if (replace) history.replaceState(null, "", to);
  else history.pushState(null, "", to);
  window.dispatchEvent(new Event("studi:navigate"));
  if (!replace) window.scrollTo({ top: 0 });
}

export function useLocation() {
  const [loc, setLoc] = useState({ path: location.pathname, search: location.search });
  useEffect(() => {
    const on = () => setLoc({ path: location.pathname, search: location.search });
    const back = () => {
      on();
      const y = scrollPos.get(here()) ?? 0;   // nach dem Rendern (Inhalte kommen aus dem Zwischenspeicher) zurueckscrollen
      setTimeout(() => requestAnimationFrame(() => window.scrollTo(0, y)), 30);
      setTimeout(() => window.scrollTo(0, y), 250);
    };
    window.addEventListener("popstate", back);
    window.addEventListener("studi:navigate", on);
    return () => {
      window.removeEventListener("popstate", back);
      window.removeEventListener("studi:navigate", on);
    };
  }, []);
  return { ...loc, params: new URLSearchParams(loc.search) };
}

export function linkHandler(to: string) {
  return (e: React.MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    navigate(to);
  };
}
