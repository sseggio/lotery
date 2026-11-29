import { ArrowRight, CalendarDays, Dices, Flame, Minus, Plus, Sigma, Snowflake, Timer } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { GridCard } from "../components/GridCard";
import { SyncButton } from "../components/Layout";
import { SeriesAnalysis } from "../components/SeriesAnalysis";
import { Ball, Balls, Card, cx, ErrorState, Kpi, Notice, SectionTitle, Skeleton, useNow } from "../components/ui";
import { api, FreqRow, Generation } from "../lib/api";
import { useApp } from "../lib/app-context";
import { fmtDate, fmtDateTime, fmtInt, fmtNum, fmtP, fmtPct, fmtRelative } from "../lib/format";
import { useAsync } from "../lib/hooks";

function NumberList({ title, rows, icon, value }: { title: string; rows?: FreqRow[]; icon: React.ReactNode; value: (r: FreqRow) => string }) {
  return (
    <Card className="p-4 sm:p-5">
      <div className="mb-3 flex items-center gap-2 text-sm font-semibold">{icon}{title}</div>
      {!rows ? <Skeleton className="h-24" /> : (
        <ul className="grid grid-cols-4 gap-x-2 gap-y-3">
          {rows.slice(0, 8).map((r) => (
            <li key={r.number} className="flex flex-col items-center gap-1">
              <Ball n={r.number} size="sm" />
              <span className="text-[11px] text-muted tabular">{value(r)}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

const pct = (x: number, d = 1) => fmtPct(x * 100, d);

export default function Home() {
  useNow();
  const { game, info, nGrids, setNGrids, dataVersion } = useApp();
  const summary = useAsync(() => api.summary(game), [game, dataVersion]);
  const latest = useAsync(() => api.latest(game), [game]);
  const probs = useAsync(() => api.probabilities(game), [game, dataVersion]);
  const [gen, setGen] = useState<Generation | null>(null);
  const [busy, setBusy] = useState<number | "all" | null>(null);
  const [err, setErr] = useState<string>();
  const firstN = useRef(true);

  useEffect(() => { setGen(latest.data ?? null); }, [latest.data]);

  async function generateAll(n = nGrids) {
    setBusy("all");
    setErr(undefined);
    try { setGen(await api.generate(game, n)); } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  }

  async function regenerate(slot: number) {
    if (!gen) return;
    setBusy(slot);
    setErr(undefined);
    try { setGen(await api.regenerate(game, gen.id, slot)); } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  }

  async function toggleFav(id: number, fav: boolean) {
    if (!gen) return;
    try {
      await api.favorite(id, fav);
      setGen({ ...gen, grids: gen.grids.map((g) => (g.id === id ? { ...g, favorite: fav } : g)) });
    } catch (e) { setErr((e as Error).message); }
  }

  // First visit: generate automatically once data is there.
  useEffect(() => {
    if (!latest.loading && !latest.error && latest.data === null && (summary.data?.total_draws ?? 0) >= 30 && busy === null && !gen) {
      generateAll();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [latest.loading, latest.data, summary.data]);

  // Changing the number of grids draws a new series (debounced).
  useEffect(() => {
    if (firstN.current) { firstN.current = false; return; }
    if (!gen || gen.grids.length === nGrids) return;
    const t = setTimeout(() => generateAll(nGrids), 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nGrids]);

  const s = summary.data;
  const curve = probs.data?.coverage_curve;
  const maxN = info?.max_grids ?? curve?.length ?? 7;
  const row = curve?.find((r) => r.n_grids === nGrids);
  const newerDraws = gen && s?.last_draw && s.last_draw.draw_id > gen.last_draw_id;
  const maxP = curve ? curve[curve.length - 1].p_at_least_one_prize : 1;

  return (
    <div className="space-y-10">
      {summary.error && <ErrorState message={summary.error} onRetry={summary.reload} />}
      {s?.sync.last_attempt?.status === "error" && (
        <Notice tone="warn">
          La dernière actualisation a échoué ({s.sync.last_attempt.message}). Les données affichées restent celles du
          {" "}{fmtDate(s.last_draw?.date)}, la source officielle sera réinterrogée automatiquement.
        </Notice>
      )}
      {s && s.total_draws < 30 && (
        <Card className="flex flex-col items-start gap-4 p-6">
          <h2 className="text-lg font-semibold">Récupération des tirages officiels…</h2>
          <p className="text-sm text-muted">La première synchronisation télécharge l'historique depuis la Loterie Nationale. Cela prend quelques secondes.</p>
          <SyncButton onDone={() => { summary.reload(); latest.reload(); }} />
        </Card>
      )}

      {/* Hero: the chances of the series, computed exactly */}
      <section aria-labelledby="hero-title" className="relative overflow-hidden rounded-[2rem] border border-border/70 bg-surface/80 p-5 shadow-card backdrop-blur sm:p-8">
        <div className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full bg-accent/20 blur-3xl" aria-hidden />
        <div className="pointer-events-none absolute -bottom-32 left-1/3 h-72 w-72 rounded-full bg-accent-2/15 blur-3xl" aria-hidden />
        <div className="relative grid gap-8 lg:grid-cols-[1.1fr_1fr] lg:items-center">
          <div>
            <p className="label">{info?.label ?? "…"} · prochain tirage</p>
            <h1 id="hero-title" className="mt-3 text-[15px] font-medium text-muted">
              Chances d'au moins un gain avec {nGrids} grille{nGrids > 1 ? "s" : ""}
            </h1>
            <div className="mt-1 flex items-baseline gap-3">
              <span className="text-gradient text-6xl font-semibold tracking-tight tabular sm:text-7xl" aria-live="polite">
                {row ? pct(row.p_at_least_one_prize) : "—"}
              </span>
            </div>
            <p className="mt-2 max-w-md text-sm leading-relaxed text-muted">
              {row ? <>Soit 1 chance sur {fmtNum(1 / row.p_at_least_one_prize, 1)}{nGrids > 1 && <>, contre {pct(row.p_at_least_one_prize_independent)} avec {nGrids} grilles prises au hasard</>}. Tous rangs confondus, petits lots inclus. Calcul exact.</> : "Calcul en cours…"}
            </p>
            {row && probs.data && (
              <p className="mt-1 text-xs text-muted tabular">
                Mise {fmtNum(row.cost_eur, 2)} € · gain moyen hors jackpot {fmtNum(probs.data.expected_value.ev_excl_jackpot_eur * nGrids, 2)} € ({fmtPct(probs.data.expected_value.return_excl_jackpot_pct, 0)} de la mise)
              </p>
            )}

            <div className="mt-6 flex flex-wrap items-center gap-3">
              <div className="inline-flex items-center rounded-full border border-border bg-surface-2/80 p-1" role="group" aria-label="Nombre de grilles">
                <button className="icon-btn" onClick={() => setNGrids(Math.max(1, nGrids - 1))} disabled={nGrids <= 1} aria-label="Une grille de moins">
                  <Minus className="h-4 w-4" aria-hidden />
                </button>
                <span className="min-w-[7.5rem] text-center text-sm font-semibold tabular">
                  {nGrids} grille{nGrids > 1 ? "s" : ""} · {info ? fmtNum(nGrids * info.price_eur, 2) : "…"} €
                </span>
                <button className="icon-btn" onClick={() => setNGrids(Math.min(maxN, nGrids + 1))} disabled={nGrids >= maxN} aria-label="Une grille de plus">
                  <Plus className="h-4 w-4" aria-hidden />
                </button>
              </div>
              <button className="btn-primary" onClick={() => generateAll()} disabled={busy !== null || !s || s.total_draws < 30}>
                <Dices className={busy === "all" ? "h-4 w-4 animate-spin" : "h-4 w-4"} aria-hidden />
                {busy === "all" ? "Génération…" : "Nouvelles grilles"}
              </button>
            </div>
          </div>

          {/* Chances by number of grids (click to choose) */}
          <div>
            <div className="mb-3 flex items-baseline justify-between text-xs text-muted">
              <span>Au moins un gain, selon le nombre de grilles</span>
              <span>sans numéro commun · <span className="inline-block w-3 border-t-2 border-dashed border-muted align-middle" aria-hidden /> au hasard</span>
            </div>
            {!curve ? <Skeleton className="h-44" /> : (
              <div className="flex h-44 items-end gap-2" role="radiogroup" aria-label="Choisir le nombre de grilles">
                {curve.map((r) => {
                  const on = r.n_grids === nGrids;
                  return (
                    <button key={r.n_grids} role="radio" aria-checked={on} onClick={() => setNGrids(r.n_grids)}
                      aria-label={`${r.n_grids} grille${r.n_grids > 1 ? "s" : ""} : ${pct(r.p_at_least_one_prize)}`}
                      className="group flex h-full flex-1 flex-col items-center justify-end gap-1.5 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                      <span className={cx("text-[11px] font-semibold tabular", on ? "text-fg" : "text-muted")}>{fmtNum(r.p_at_least_one_prize * 100, 0)}%</span>
                      <span className={cx("relative w-full rounded-t-xl transition-all duration-300", on ? "shadow-glow" : "bg-accent/25 group-hover:bg-accent/40 dark:bg-accent/35")}
                        style={{ height: `${(r.p_at_least_one_prize / maxP) * 78}%`, ...(on ? { backgroundImage: "linear-gradient(180deg, rgb(var(--accent)), rgb(var(--accent-2)))" } : {}) }}>
                        {r.n_grids > 1 && (
                          <span className="absolute inset-x-0 border-t-2 border-dashed border-fg/50" aria-hidden
                            style={{ bottom: `${(r.p_at_least_one_prize_independent / r.p_at_least_one_prize) * 100}%` }} />
                        )}
                      </span>
                      <span className={cx("text-xs tabular", on ? "font-semibold text-fg" : "text-muted")}>{r.n_grids}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Grids */}
      <section aria-labelledby="grids-title">
        <SectionTitle id="grids-title" title="Vos grilles"
          subtitle={gen ? <>Tirées le {fmtDateTime(gen.created_at)} · aucune ne partage de numéro avec une autre</> : "Tirées au hasard, sans numéro commun"} />
        {newerDraws && (
          <div className="mb-4"><Notice>Un nouveau tirage officiel a eu lieu depuis. <button className="font-medium text-accent underline underline-offset-2" onClick={() => generateAll()}>Tirer de nouvelles grilles</button></Notice></div>
        )}
        {err && <div className="mb-4"><ErrorState message={err} /></div>}
        <div className="grid gap-4 md:grid-cols-2">
          {(gen?.grids ?? []).map((g) => (
            <GridCard key={g.slot} grid={g} busy={busy === g.slot || busy === "all"}
              onRegenerate={() => regenerate(g.slot)} onFavorite={(f) => toggleFav(g.id, f)} />
          ))}
          {!gen && Array.from({ length: nGrids }, (_, i) => <Skeleton key={i} className="h-44 rounded-3xl" />)}
        </div>
        {gen?.analysis && info && <div className="mt-4"><SeriesAnalysis a={gen.analysis} odds={info.n_combinations} /></div>}
      </section>

      {/* Last draw */}
      <section aria-labelledby="last-title">
        <SectionTitle id="last-title" title="Dernier tirage officiel"
          action={<Link to="/tirages" className="btn-ghost">Tous les tirages <ArrowRight className="h-4 w-4" aria-hidden /></Link>} />
        <Card className="p-4 sm:p-5">
          {!s ? <Skeleton className="h-12" /> : s.last_draw && (
            <div className="flex flex-col gap-3 md:flex-row md:items-center md:gap-6">
              <div className="shrink-0 md:w-52">
                <div className="text-sm font-semibold">{fmtDate(s.last_draw.date)}</div>
                <div className="text-xs text-muted">tirage n° {s.last_draw.draw_id}</div>
              </div>
              <div className="flex-1"><Balls numbers={s.last_draw.numbers} extras={s.last_draw.extras} bonus={s.last_draw.bonus} size="md" label="Dernier tirage" /></div>
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted md:flex-col md:items-end">
                {s.last_draw.verified
                  ? <span className="chip border-good/30 text-good">Vérifié par 2 sources officielles</span>
                  : <span className="chip">Source : API officielle</span>}
                <span className="inline-flex items-center gap-1.5"><Timer className="h-3.5 w-3.5" aria-hidden />Synchronisé {fmtRelative(s.sync.last_success_at)}</span>
              </div>
            </div>
          )}
        </Card>
      </section>

      {/* Quick stats */}
      <section aria-labelledby="quick-title">
        <SectionTitle id="quick-title" title="Le passé, pour mémoire"
          subtitle={s?.year_from ? `Depuis le ${fmtDate(s.year_from)}. Ces chiffres décrivent le passé et ne prédisent pas le prochain tirage.` : undefined}
          action={<Link to="/statistiques" className="btn-ghost">Statistiques <ArrowRight className="h-4 w-4" aria-hidden /></Link>} />
        <div className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Kpi label="Tirages analysés" icon={<CalendarDays className="h-4 w-4" />}
            value={s?.year_draws != null ? fmtInt(s.year_draws) : "—"}
            sub={s?.history_draws ? <>année en cours · {fmtInt(s.history_draws)} en historique</> : "année en cours"} />
          <Kpi label="Le tirage est-il équitable ? (χ²)" icon={<Sigma className="h-4 w-4" />}
            value={s?.chi_square ? `p = ${fmtP(s.chi_square.p_value)}` : "—"}
            sub={s?.chi_square ? (s.chi_square.p_value > 0.01
              ? "Oui : les écarts sont ceux du hasard pur"
              : "Écart marqué : à confirmer sur d'autres périodes") : " "} />
        </div>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <NumberList title="Les plus sortis" rows={s?.most_frequent} icon={<Flame className="h-4 w-4 text-warn" aria-hidden />} value={(r) => `${r.count}×`} />
          <NumberList title="Les moins sortis" rows={s?.least_frequent} icon={<Snowflake className="h-4 w-4 text-accent" aria-hidden />} value={(r) => `${r.count}×`} />
          <NumberList title="Absents depuis longtemps" rows={s?.overdue} icon={<Timer className="h-4 w-4 text-muted" aria-hidden />} value={(r) => `${r.gap} tir.`} />
        </div>
      </section>
    </div>
  );
}
