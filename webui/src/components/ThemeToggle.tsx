import { Moon, Sun } from "lucide-react";
import { useState } from "react";
import { Button } from "./ui/button";

export function toggleTheme(): boolean {
  const next = !document.documentElement.classList.contains("dark");
  document.documentElement.classList.toggle("dark", next);
  try {
    localStorage.setItem("studi-theme", next ? "dark" : "light");
  } catch {
    /* privat-Modus */
  }
  return next;
}

export function ThemeToggle({ className }: { className?: string }) {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  const toggle = () => setDark(toggleTheme());
  return (
    <Button variant="ghost" size="icon" onClick={toggle} className={className} aria-label={dark ? "Hell" : "Dunkel"} title={dark ? "Heller Modus" : "Dunkler Modus"}>
      {dark ? <Sun className="h-[18px] w-[18px]" /> : <Moon className="h-[18px] w-[18px]" />}
    </Button>
  );
}
