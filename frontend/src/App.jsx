import { useCallback, useState } from "react";
import { AppProvider, useApp } from "./lib/app.jsx";
import { useHashRoute } from "./lib/hooks.js";
import Splash from "./components/Splash/Splash.jsx";
import Shell from "./components/Shell.jsx";
import Auth from "./pages/Auth.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Planner from "./pages/Planner.jsx";
import Admin from "./pages/Admin.jsx";
import Settings from "./pages/Settings.jsx";

const SEEN = "lss_splash_seen";
const splashSeen = () => { try { return sessionStorage.getItem(SEEN) === "1"; } catch { return false; } };
const markSeen = () => { try { sessionStorage.setItem(SEEN, "1"); } catch { /* private mode: splash may show again, harmless */ } };

function Routes() {
  const { user, lang, setLang } = useApp();
  const [route, go] = useHashRoute("home");
  const [splash, setSplash] = useState(() => !splashSeen());
  const [splashKey, setSplashKey] = useState(0);

  const done = useCallback(() => { markSeen(); setSplash(false); }, []);
  const replay = useCallback(() => { setSplashKey((k) => k + 1); setSplash(true); }, []);

  let page;
  if (!user) page = <Auth />;
  else {
    const r = route === "admin" && !user.is_admin ? "home" : route;
    page = (
      <Shell route={r} go={go} isAdmin={user.is_admin} onReplay={replay}>
        {r === "planner" ? <Planner /> : r === "admin" ? <Admin /> : r === "settings" ? <Settings onReplay={replay} /> : <Dashboard go={go} />}
      </Shell>
    );
  }
  return (
    <>
      {page}
      {splash && <Splash key={splashKey} lang={lang} setLang={setLang} onDone={done} />}
    </>
  );
}

export default function App() {
  return <AppProvider><Routes /></AppProvider>;
}
