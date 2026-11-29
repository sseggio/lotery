"""HTTP API (FastAPI) + static frontend.

Layers: ingest/ (data retrieval) -> db.py (storage) -> engine/ (statistics)
-> services.py (use cases) -> main.py (HTTP). The frontend only talks to /api.
"""
from __future__ import annotations

import base64
import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Body, FastAPI, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, field_validator

from . import services
from .config import settings
from .db import get_db
from .engine.probability import max_disjoint as probability_max
from .games import GAMES
from .ingest import sync as sync_mod

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("lotery")

GameKey = Literal["lotto", "euromillions"]
Window = Literal["year", "30", "60", "90", "all"]


def _startup_tasks() -> None:
    db = get_db()
    for game in GAMES.values():
        try:
            sync_mod.repair_tiers_from_raw(db, game)
            sync_mod.sync_game(db, game, trigger="startup")
        except Exception:  # never prevent the app from starting
            log.exception("startup sync failed for %s", game.key)
    # Warm the default backtest so the comparison page is instant.
    for game in GAMES.values():
        try:
            services.backtest(db, game, 100, 10, 0.5, wait=True)
        except Exception:
            log.exception("backtest warm-up failed for %s", game.key)


def _start_scheduler():
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger

    sched = BackgroundScheduler(timezone=settings.timezone)

    def job(game_key: str) -> None:
        try:
            res = sync_mod.sync_game(get_db(), GAMES[game_key], trigger="scheduler")
            if res.get("new_draws"):
                services.backtest(get_db(), GAMES[game_key], 100, 10, 0.5, wait=True)
        except Exception:
            log.exception("scheduled sync failed")

    # Results are published within about an hour of the draw (Lotto ~20:00, EuroMillions ~21:00).
    sched.add_job(job, CronTrigger(day_of_week="wed,sat", hour="21,23", minute=5), args=["lotto"])
    sched.add_job(job, CronTrigger(day_of_week="tue,fri", hour="22,23", minute=35), args=["euromillions"])
    for key in GAMES:  # daily catch-up
        sched.add_job(job, CronTrigger(hour=9, minute=10), args=[key])
    sched.start()
    return sched


@asynccontextmanager
async def lifespan(app: FastAPI):
    sched = None
    if settings.scheduler_enabled:
        threading.Thread(target=_startup_tasks, daemon=True, name="startup-sync").start()
        sched = _start_scheduler()
    yield
    if sched:
        sched.shutdown(wait=False)


app = FastAPI(title="Lotery — analyse statistique Loterie Nationale", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)

if settings.allowed_hosts:
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=[h.strip() for h in settings.allowed_hosts.split(",") if h.strip()] + ["127.0.0.1", "localhost"])
if not (settings.basic_auth_user and settings.basic_auth_password):
    log.warning("BASIC_AUTH_USER/BASIC_AUTH_PASSWORD not set: the site is open to anyone who can reach it.")


# ---- middleware: auth + security headers --------------------------------
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'self'; form-action 'self'")


_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()


def _rate_limited(ip: str) -> bool:
    """Sliding one-minute window per client IP for state-changing requests."""
    now = time.monotonic()
    with _hits_lock:
        q = _hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= settings.post_rate_per_min:
            return True
        q.append(now)
        if len(_hits) > 10000:  # bound memory
            for k in [k for k, v in _hits.items() if not v][:5000]:
                del _hits[k]
        return False


def _with_headers(response: Response) -> Response:
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


@app.middleware("http")
async def security(request: Request, call_next):
    # Use the routed path from the ASGI scope, never request.url (rebuilt from the
    # client-controlled Host header, which allowed an auth bypass).
    path = request.scope.get("path", "")
    if settings.basic_auth_user and settings.basic_auth_password and path != "/api/health":
        ok = False
        header = request.headers.get("authorization", "")
        if header.lower().startswith("basic "):
            try:
                user, _, pwd = base64.b64decode(header[6:]).decode("utf-8").partition(":")
                ok = secrets.compare_digest(user.encode(), settings.basic_auth_user.encode()) & \
                    secrets.compare_digest(pwd.encode(), settings.basic_auth_password.encode())
            except (ValueError, UnicodeDecodeError):
                ok = False
        if not ok:
            return _with_headers(Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="lotery"'}))
    # CSRF: browsers send Sec-Fetch-Site; refuse state-changing requests coming from another site
    # (cached Basic credentials would otherwise be replayed). Non-browser clients send no header.
    if request.method == "POST" and request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return _with_headers(JSONResponse(status_code=403, content={"detail": "Requête d'origine externe refusée"}))
    if request.method == "POST" and _rate_limited(request.client.host if request.client else "?"):
        return _with_headers(JSONResponse(status_code=429, content={"detail": "Trop de requêtes, patientez une minute."}))
    response = _with_headers(await call_next(request))
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Erreur interne"})


def _game(key: str):
    return GAMES[key]


async def _call(fn, *args):
    try:
        return await run_in_threadpool(fn, *args)
    except services.AppError as exc:  # only business errors carry a client-safe message
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


# ---- API ------------------------------------------------------------------
@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/games")
def games():
    out = []
    for g in GAMES.values():
        out.append({
            "key": g.key, "label": g.label,
            "main": {"name": g.main.name, "low": g.main.low, "high": g.main.high, "picks": g.main.picks},
            "extra": None if not g.extra else {"name": g.extra.name, "low": g.extra.low, "high": g.extra.high,
                                               "picks": g.extra.picks},
            "has_bonus": g.has_bonus,
            "price_eur": g.base_price_cents / 100,
            "draw_weekdays": list(g.draw_weekdays),
            "tiers": list(g.tier_names),
            "n_combinations": g.n_combinations,
            "jackpot_probability": 1 / g.n_combinations,
            "max_grids": probability_max(g),
        })
    return {"games": out, "strategies": services.strategies_info()}


@app.get("/api/{game}/summary")
async def summary(game: Annotated[GameKey, Path()]):
    return await _call(services.summary, get_db(), _game(game))


@app.get("/api/{game}/stats")
async def stats(game: Annotated[GameKey, Path()], window: Window = "year"):
    return await _call(services.detailed_stats, get_db(), _game(game), window)


@app.get("/api/{game}/draws")
def draws(game: Annotated[GameKey, Path()], limit: Annotated[int, Query(ge=1, le=200)] = 50,
          offset: Annotated[int, Query(ge=0, le=100000)] = 0):
    db = get_db()
    rows = db.list_draws(game, limit, offset)
    return {"total": db.count_draws(game), "draws": [services._draw_dict(r) for r in rows]}


@app.post("/api/{game}/sync")
async def sync(game: Annotated[GameKey, Path()]):
    db = get_db()
    try:
        res = await run_in_threadpool(sync_mod.sync_game, db, _game(game), "manual")
    except sync_mod.SyncThrottled as exc:
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after)})
    except sync_mod.SyncBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    res["sync"] = services.sync_status(db, _game(game))
    if res["status"] == "error":
        return JSONResponse(status_code=502, content={"detail": res["message"], **res})
    return res


@app.get("/api/{game}/sync")
def sync_status(game: Annotated[GameKey, Path()]):
    return services.sync_status(get_db(), _game(game))


class GenerateRequest(BaseModel):
    n_grids: int = Field(4, ge=1, le=10)  # bounded again by the game (max disjoint grids)
    generation_id: int | None = Field(None, ge=1)
    slot: int | None = Field(None, ge=1, le=10)
    balance: float | None = Field(None, ge=0.0, le=1.0)  # ignored (former anti-sharing setting)


@app.post("/api/{game}/generate")
async def generate(game: Annotated[GameKey, Path()], req: GenerateRequest = Body(default_factory=GenerateRequest)):
    g = _game(game)
    if req.slot is not None:
        if req.generation_id is None:
            raise HTTPException(status_code=422, detail="generation_id requis pour régénérer une grille")
        return await _call(services.regenerate_slot, get_db(), g, req.generation_id, req.slot)
    return await _call(services.new_generation, get_db(), g, req.n_grids)


@app.get("/api/{game}/generations/latest")
async def latest(game: Annotated[GameKey, Path()]):
    return await _call(services.latest_generation, get_db(), _game(game))


@app.get("/api/{game}/generations")
async def generations(game: Annotated[GameKey, Path()], limit: Annotated[int, Query(ge=1, le=50)] = 20,
                      offset: Annotated[int, Query(ge=0, le=100000)] = 0):
    return await _call(services.history, get_db(), _game(game), limit, offset)


class FavoriteRequest(BaseModel):
    favorite: bool


@app.post("/api/grids/{grid_id}/favorite")
def favorite(grid_id: Annotated[int, Path(ge=1)], req: FavoriteRequest):
    if not get_db().set_favorite(grid_id, req.favorite):
        raise HTTPException(status_code=404, detail="Grille introuvable")
    return {"id": grid_id, "favorite": req.favorite}


@app.get("/api/{game}/favorites")
def favorites(game: Annotated[GameKey, Path()]):
    return [services._grid_dict(r) | {"last_draw_id": r["last_draw_id"]} for r in get_db().favorites(game)]


class GridIn(BaseModel):
    numbers: list[int] = Field(min_length=1, max_length=10)
    extras: list[int] | None = Field(None, max_length=4)

    @field_validator("numbers", "extras")
    @classmethod
    def distinct(cls, v):
        if v is not None and len(set(v)) != len(v):
            raise ValueError("numéros en double")
        return v


class AnalyseRequest(BaseModel):
    grids: list[GridIn] = Field(min_length=1, max_length=10)


def _check_grid(g, grid: GridIn) -> None:
    if len(grid.numbers) != g.main.picks or any(not g.main.low <= n <= g.main.high for n in grid.numbers):
        raise HTTPException(422, f"{g.main.picks} numéros distincts entre {g.main.low} et {g.main.high} requis")
    if g.extra:
        if not grid.extras or len(grid.extras) != g.extra.picks or any(
                not g.extra.low <= n <= g.extra.high for n in grid.extras):
            raise HTTPException(422, f"{g.extra.picks} étoiles distinctes entre 1 et {g.extra.high} requises")
    elif grid.extras:
        raise HTTPException(422, "Ce jeu n'a pas d'étoiles")


@app.post("/api/{game}/analyse")
async def analyse(game: Annotated[GameKey, Path()], req: AnalyseRequest):
    """Exact chances of the user's own set of grids, compared with the best possible series."""
    g = _game(game)
    for grid in req.grids:
        _check_grid(g, grid)
    return await _call(services.analyse_grids, get_db(), g, [(x.numbers, x.extras) for x in req.grids])


@app.post("/api/{game}/score")
async def score(game: Annotated[GameKey, Path()], req: GridIn):
    """Single grid (kept for compatibility): same as /analyse with one grid."""
    g = _game(game)
    _check_grid(g, req)
    return await _call(services.analyse_grids, get_db(), g, [(req.numbers, req.extras)])


@app.get("/api/{game}/popularity")
async def popularity(game: Annotated[GameKey, Path()]):
    return await _call(services.popularity_info, get_db(), _game(game))


@app.get("/api/{game}/probabilities")
async def probabilities(game: Annotated[GameKey, Path()]):
    return await _call(services.probabilities, get_db(), _game(game))


@app.get("/api/{game}/backtest")
async def backtest(game: Annotated[GameKey, Path()],
                   n_draws: Annotated[int, Query(ge=50, le=300)] = 100,
                   grids_per_draw: Annotated[int, Query(ge=5, le=20)] = 10):
    return await _call(services.backtest, get_db(), _game(game), n_draws, grids_per_draw)


# ---- static frontend (SPA) ----------------------------------------------------
_static = settings.static_dir.resolve()
if (_static / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=_static / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404)
        candidate = (_static / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(_static):
            return FileResponse(candidate)
        return FileResponse(_static / "index.html")
