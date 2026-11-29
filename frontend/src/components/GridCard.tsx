import { Check, ChevronDown, Copy, RefreshCw, Star } from "lucide-react";
import { useState } from "react";
import { Grid } from "../lib/api";
import { Balls, Card, cx } from "./ui";

// One hue per grid of the series (decorative only: the grid number is always written).
const HUES = ["#7c5cff", "#0ea5c6", "#f59e0b", "#ec4899", "#10b981", "#6366f1", "#ef4444"];

export function GridCard({ grid, onRegenerate, onFavorite, busy, compact = false }: {
  grid: Grid; onRegenerate?: () => void; onFavorite?: (fav: boolean) => void; busy?: boolean; compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const d = grid.details;
  const legacy = grid.strategy !== "couverture";
  const hue = HUES[(grid.slot - 1) % HUES.length];

  async function copy() {
    const txt = grid.numbers.join(" - ") + (grid.extras ? `  ★ ${grid.extras.join(" - ")}` : "");
    try { await navigator.clipboard.writeText(txt); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* no clipboard */ }
  }

  return (
    <Card className={cx("group relative flex flex-col overflow-hidden transition duration-200 hover:-translate-y-0.5 hover:shadow-glow/20", busy && "opacity-60")}>
      <span className="pointer-events-none absolute inset-x-0 top-0 h-1" style={{ background: hue }} aria-hidden />
      <div className="flex items-center justify-between gap-2 px-4 pt-4 sm:px-5">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="inline-flex h-7 min-w-7 items-center justify-center rounded-full px-2 text-xs font-bold text-white tabular" style={{ background: hue }}>
            {grid.slot}
          </span>
          <span className="truncate text-sm font-medium text-muted">{legacy ? d.strategy_label : `Grille ${grid.slot}`}</span>
        </div>
        <div className="-mr-2 flex shrink-0">
          <button className="icon-btn" onClick={copy} aria-label={`Copier les numéros de la grille ${grid.slot}`} title="Copier">
            {copied ? <Check className="h-4 w-4 text-good" aria-hidden /> : <Copy className="h-4 w-4" aria-hidden />}
          </button>
          {onFavorite && (
            <button className="icon-btn" onClick={() => onFavorite(!grid.favorite)} aria-pressed={grid.favorite}
              aria-label={grid.favorite ? `Retirer la grille ${grid.slot} des favoris` : `Ajouter la grille ${grid.slot} aux favoris`} title="Favori">
              <Star className={cx("h-4 w-4", grid.favorite && "fill-star text-star")} aria-hidden />
            </button>
          )}
          {onRegenerate && (
            <button className="icon-btn" onClick={onRegenerate} disabled={busy} aria-label={`Nouveau tirage pour la grille ${grid.slot}`} title="Nouveau tirage pour cette grille">
              <RefreshCw className={cx("h-4 w-4", busy && "animate-spin")} aria-hidden />
            </button>
          )}
        </div>
      </div>

      <div className="px-4 pb-1 pt-4 sm:px-5">
        <Balls key={grid.id} numbers={grid.numbers} extras={grid.extras} size={compact ? "md" : "lg"} label={`Grille ${grid.slot}`} />
      </div>

      <div className="mt-auto px-2 pb-2 pt-2">
        <button onClick={() => setOpen(!open)} aria-expanded={open}
          className="flex min-h-[44px] w-full items-center justify-between rounded-2xl px-3 text-sm font-medium text-muted hover:bg-surface-2 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          Détails
          <ChevronDown className={cx("h-4 w-4 transition-transform", open && "rotate-180")} aria-hidden />
        </button>
        {open && (
          <div className="animate-fade space-y-3 px-3 pb-3 text-sm">
            <ul className="space-y-1.5">
              {d.reasons.filter((r) => !r.startsWith("Popularité") && !r.startsWith("Motifs")).map((r) => (
                <li key={r} className="flex gap-2"><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-accent" aria-hidden />{r}</li>
              ))}
            </ul>
            <div className="flex flex-wrap gap-1.5">
              <span className="chip">Somme {d.structure.sum}</span>
              <span className="chip">{d.structure.odd} impair{d.structure.odd > 1 ? "s" : ""} · {d.structure.even} pair{d.structure.even > 1 ? "s" : ""}</span>
              <span className="chip">{d.structure.low} petit{d.structure.low > 1 ? "s" : ""} · {d.structure.high} grand{d.structure.high > 1 ? "s" : ""}</span>
            </div>
            <p className="text-xs text-muted">Ces caractéristiques sont descriptives : elles n'influencent pas les chances de la grille.</p>
          </div>
        )}
      </div>
    </Card>
  );
}
