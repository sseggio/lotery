import { createContext, ReactNode, useContext, useEffect, useMemo } from "react";
import { api, GameInfo, GameKey, StrategyInfo } from "./api";
import { useAsync, useLocalStorage } from "./hooks";

type Theme = "system" | "light" | "dark";

interface AppCtx {
  game: GameKey;
  setGame: (g: GameKey) => void;
  info: GameInfo | undefined;
  games: GameInfo[];
  strategies: StrategyInfo[];
  /** Number of grids per series (1..max_grids of the game). */
  nGrids: number;
  setNGrids: (n: number) => void;
  theme: Theme;
  setTheme: (t: Theme) => void;
  /** Incremented after a successful sync so pages refetch. */
  dataVersion: number;
  bumpData: () => void;
}

const Ctx = createContext<AppCtx | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [game, setGame] = useLocalStorage<GameKey>("lotery.game", "lotto");
  const [nGrids, setNGrids] = useLocalStorage<number>("lotery.ngrids", 4);
  const [theme, setTheme] = useLocalStorage<Theme>("lotery.theme", "system");
  const [dataVersion, setDataVersion] = useLocalStorage<number>("lotery.v", 0);
  const meta = useAsync(() => api.games(), []);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
  }, [theme]);

  const info = meta.data?.games.find((g) => g.key === game);
  const value = useMemo<AppCtx>(() => ({
    game: game === "euromillions" ? "euromillions" : "lotto",
    setGame,
    info,
    games: meta.data?.games ?? [],
    strategies: meta.data?.strategies ?? [],
    nGrids: Math.min(info?.max_grids ?? 10, Math.max(1, Math.round(Number(nGrids)) || 4)),
    setNGrids,
    theme,
    setTheme,
    dataVersion,
    bumpData: () => setDataVersion(dataVersion + 1),
  }), [game, setGame, meta.data, info, nGrids, setNGrids, theme, setTheme, dataVersion, setDataVersion]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useApp outside provider");
  return c;
}
