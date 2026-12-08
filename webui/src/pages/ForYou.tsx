import { Header } from "../components/Header";
import { Overview } from "../components/Overview";
import type { Me } from "../lib/api";

/** Eigener Tab "Fuer dich": persoenlicher Ueberblick fuer den Studienabschnitt. */
export function ForYouPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-4xl px-5 pb-24 pt-10">
        <h1 className="text-3xl font-semibold tracking-tight">Für dich gerade wichtig</h1>
        <p className="mt-2 mb-6 text-zinc-500">Deine nächsten Termine, Prüfungen und Fristen für deinen Studienabschnitt, dazu Neues aus deinen Kursen. Nur Kommendes, live aus Stundenplan, Moodle und den offiziellen Seiten.</p>
        <Overview />
      </main>
    </div>
  );
}
