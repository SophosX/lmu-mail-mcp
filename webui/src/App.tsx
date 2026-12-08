import { Loader2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Me } from "./lib/api";
import { navigate, useLocation } from "./lib/router";
import { DocumentPage } from "./pages/Document";
import { LearnPage } from "./pages/Learn";
import { Login } from "./pages/Login";
import { MailPage } from "./pages/Mail";
import { SearchPage } from "./pages/Search";
import { SourcesPage } from "./pages/Sources";
import { WishesPage } from "./pages/Wishes";
import { ForYouPage } from "./pages/ForYou";
import { AssistantsPage } from "./pages/Assistants";
import { AdminPage } from "./pages/Admin";

export default function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const { path } = useLocation();
  const loadMe = useCallback(() => {
    api.me().then(setMe).catch((e) => { if (e instanceof ApiError && e.status === 401) setMe(null); else setMe(null); });
  }, []);
  useEffect(() => {
    loadMe();
    const out = () => setMe(null);
    const ai = (e: Event) => setMe((m) => (m ? { ...m, ai: (e as CustomEvent).detail } : m));
    window.addEventListener("studi:logout", out);
    window.addEventListener("studi:ai", ai);
    return () => { window.removeEventListener("studi:logout", out); window.removeEventListener("studi:ai", ai); };
  }, [loadMe]);

  const logout = async () => {
    try { await api.logout(); } catch { /* egal */ }
    setMe(null);
    navigate("/", true);
  };

  if (me === undefined)
    return <div className="flex min-h-dvh items-center justify-center"><Loader2 className="h-6 w-6 animate-spin text-zinc-300" /></div>;
  if (me === null) return <Login onLogin={loadMe} />;
  const props = { me, onLogout: logout };
  const setMeSafe = (m: Me) => setMe(m);
  switch (path) {
    case "/dokument": return <DocumentPage {...props} />;
    case "/mail": return <MailPage {...props} />;
    case "/quellen": return <SourcesPage {...props} />;
    case "/lernen": return <LearnPage {...props} />;
    case "/fuer-dich": return <ForYouPage {...props} />;
    case "/assistenten": return <AssistantsPage {...props} />;
    case "/wuensche": return <WishesPage {...props} />;
    case "/admin": return <AdminPage {...props} />;
    default: return <SearchPage {...props} setMe={setMeSafe} />;
  }
}
