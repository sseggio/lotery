import { BarChart3, Database, Dices, History, Monitor, Moon, RefreshCw, Sigma, Sun } from "lucide-react";
import { ReactNode, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import { useApp } from "../lib/app-context";
import { cx, Segmented } from "./ui";

const NAV = [
  { to: "/", label: "Mes grilles", short: "Grilles", icon: Dices },
  { to: "/algorithmes", label: "Probabilités", short: "Probas", icon: Sigma },
  { to: "/statistiques", label: "Statistiques", short: "Stats", icon: BarChart3 },
  { to: "/historique", label: "Historique", short: "Historique", icon: History },
  { to: "/tirages", label: "Tirages", short: "Tirages", icon: Database },
];

export function SyncButton({ compact = false, onDone }: { compact?: boolean; onDone?: () => void }) {
  const { game, bumpData } = useApp();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);

  async function run() {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.sync(game);
      setMsg({ ok: true, text: r.new_draws ? (r.new_draws > 1 ? `${r.new_draws} nouveaux tirages ajoutés` : "1 nouveau tirage ajouté") : "Déjà à jour" });
      bumpData();
      onDone?.();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "Échec de l'actualisation" });
    } finally {
      setBusy(false);
      setTimeout(() => setMsg(null), 6000);
    }
  }

  return (
    <div className="relative">
      <button className={compact ? "icon-btn" : "btn-ghost"} onClick={run} disabled={busy}
        aria-label="Actualiser les tirages" title="Actualiser les tirages">
        <RefreshCw className={cx("h-4 w-4", busy && "animate-spin")} aria-hidden />
        {!compact && <span>{busy ? "Actualisation…" : "Actualiser les tirages"}</span>}
      </button>
      <div aria-live="polite" className="absolute right-0 top-full z-30 mt-2">
        {msg && (
          <div className={cx("w-64 animate-fade rounded-xl border p-3 text-xs shadow-card",
            msg.ok ? "border-good/30 bg-surface text-fg" : "border-bad/30 bg-surface text-bad")}>
            {msg.text}
          </div>
        )}
      </div>
    </div>
  );
}

function ThemeToggle() {
  const { theme, setTheme } = useApp();
  const next = theme === "system" ? "light" : theme === "light" ? "dark" : "system";
  const Icon = theme === "system" ? Monitor : theme === "light" ? Sun : Moon;
  const label = { system: "Thème : système", light: "Thème : clair", dark: "Thème : sombre" }[theme];
  return (
    <button className="icon-btn" onClick={() => setTheme(next)} aria-label={`${label} (changer)`} title={label}>
      <Icon className="h-4 w-4" aria-hidden />
    </button>
  );
}

function GameSwitch() {
  const { game, setGame } = useApp();
  return (
    <Segmented label="Jeu" size="sm" value={game} onChange={setGame}
      options={[{ value: "lotto", label: "Lotto" }, { value: "euromillions", label: "EuroMillions" }]} />
  );
}

function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="relative inline-flex h-9 w-9 items-center justify-center overflow-hidden rounded-2xl shadow-glow" aria-hidden
        style={{ backgroundImage: "linear-gradient(135deg, rgb(99 71 232), rgb(14 116 144))" }}>
        <span className="ball-main absolute left-[7px] top-[8px] h-3.5 w-3.5 rounded-full" />
        <span className="ball-star absolute bottom-[7px] right-[7px] h-2.5 w-2.5 rounded-full" />
      </span>
      <div className="hidden leading-tight sm:block">
        <div className="text-[15px] font-semibold tracking-tight">Lotery</div>
        <div className="text-[11px] text-muted">Probabilités, sans illusion</div>
      </div>
    </div>
  );
}

export function Layout({ children }: { children?: ReactNode }) {
  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-surface focus:p-3">
        Aller au contenu
      </a>
      {/* Floating top bar */}
      <header className="sticky top-0 z-20 px-3 pt-3 sm:px-6">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-3 rounded-full border border-border/70 bg-surface/75 pl-3 pr-2 shadow-card backdrop-blur-xl sm:pl-4">
          <Logo />
          <nav className="ml-4 hidden items-center gap-1 lg:flex" aria-label="Navigation principale">
            {NAV.map(({ to, label }) => (
              <NavLink key={to} to={to} end={to === "/"}
                className={({ isActive }) => cx(
                  "inline-flex min-h-[40px] items-center rounded-full px-4 text-sm font-medium transition-colors",
                  isActive ? "bg-fg text-bg" : "text-muted hover:bg-surface-2 hover:text-fg")}>
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-1 sm:gap-1.5">
            <GameSwitch />
            <SyncButton compact />
            <ThemeToggle />
          </div>
        </div>
      </header>

      <main id="main" className="mx-auto max-w-6xl px-4 pb-28 pt-8 sm:px-6 lg:pb-16">
        {children ?? <Outlet />}
      </main>

      <footer className="mx-auto hidden max-w-6xl px-6 pb-10 text-xs text-muted lg:block">
        Outil indépendant d'analyse des résultats officiels de la Loterie Nationale. Aucune méthode ne rend un tirage prévisible.
        Jouez avec modération.
      </footer>

      {/* Bottom navigation (mobile / tablet) */}
      <nav className="fixed inset-x-3 bottom-3 z-20 rounded-3xl border border-border/70 bg-surface/90 shadow-card backdrop-blur-xl lg:hidden" aria-label="Navigation principale">
        <div className="mx-auto grid max-w-xl grid-cols-5" style={{ paddingBottom: "env(safe-area-inset-bottom)" }}>
          {NAV.map(({ to, short, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === "/"}
              className={({ isActive }) => cx("flex min-h-[58px] flex-col items-center justify-center gap-1 text-[11px] font-medium",
                isActive ? "text-accent" : "text-muted")}>
              <Icon className="h-5 w-5" aria-hidden />{short}
            </NavLink>
          ))}
        </div>
      </nav>
    </div>
  );
}
