"""A weboldal szervere (FastAPI): kiszolgálja az oldalt, és API-t ad az adatbázishoz.

Bemenet:  a böngésző kérései (kattintások, behúzás, szerkesztés)
Kimenet:  sorok a `schedule`, `videos`, `categories` táblában; parancs a `state.mode` kulcsban
          (a playout ezt olvassa – közvetlenül nem beszélnek egymással)

Futtatás:  python -m erdtv.web      → http://<gép>:8080

API röviden (minden válasz JSON):
    GET    /api/state                   mi megy most, üzemmód, motor él-e, következő elem
    POST   /api/mode                    {"mode": "on_air" | "standby" | "off"}
    GET    /api/videos                  videótár (+ kategória, utoljára adva)
    PATCH  /api/videos/{id}             {"title", "category_id", "episode", "fill_allowed", "burned_in"}
    POST   /api/videos/flags            {"ids", "fill_allowed" | "burned_in"}  több videó egyszerre
    GET/POST/PATCH/DELETE /api/categories[/{id}]
    GET    /api/schedule?start=&end=    tervezett elemek az időszakban
    POST   /api/schedule                új elem (videó vagy visszaszámláló)
    PATCH  /api/schedule/{id}           áthelyezés / hossz / felirat
    POST   /api/schedule/move           {"ids", "delta_sec"}  több elem együtt
    POST   /api/schedule/delete         {"ids"}
    GET    /api/history?start=&end=     adásnapló az időszakban
    POST   /api/history/delete          {"ids"}  a futó sor kimarad ([web] allow_history_delete)
    PUT    /api/planned_until           {"until"}  a vonalzó helye
    POST   /api/fill                    {"until"}  üres részek kitöltése a vonalzóig (erdtv/fill.py)
    GET    /api/fixed_slots             fix műsorsávok (config.toml)
"""

import base64
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from erdtv import config, db, fill, schedule

CFG = config.load()
STATIC = config.ROOT / "erdtv" / "web" / "static"

app = FastAPI(title="ERD TV playout", docs_url=None, redoc_url=None)


# ------------------------------------------------------------------ belépés (HTTP Basic)
@app.middleware("http")
async def require_login(request: Request, call_next):
    user, password = CFG["web"].get("username") or "", CFG["web"].get("password") or ""
    if not (user and password):   # hiányos beállítással soha nem engedünk be senkit
        return Response("A belépés nincs beállítva", status_code=503)
    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            given_user, _, given_password = base64.b64decode(header[6:]).decode().partition(":")
        except Exception:
            given_user = given_password = ""
        # mindkettőt ellenőrizzük (nem rövidre zárva), hogy a válaszidő ne árulja el, melyik volt rossz
        ok_user = secrets.compare_digest(given_user.encode(), user.encode())
        ok_password = secrets.compare_digest(given_password.encode(), password.encode())
        if ok_user and ok_password:
            response = await call_next(request)
            if request.url.path.startswith("/api/"):
                response.headers["Cache-Control"] = "no-store"   # mindig friss adat, ne a böngésző tárából
            return response
    return Response("Belépés szükséges", status_code=401,
                    headers={"WWW-Authenticate": 'Basic realm="ERD TV playout", charset="UTF-8"'})


# ------------------------------------------------------------------ közös segédek
def get_conn():
    conn = db.connect(CFG["paths"]["database"], setup=False)
    try:
        yield conn
    finally:
        conn.close()


def parse_time(text: str) -> datetime:
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, f"Hibás időpont: {text}")
    if dt.tzinfo is None:
        raise HTTPException(400, "Az időpontnak időzónát is kell tartalmaznia")
    return dt.astimezone(timezone.utc).replace(microsecond=0)


@contextmanager
def http_errors():
    """A menetrend-szabályok hibái → HTTP válaszkód."""
    try:
        yield
    except schedule.Overlap as exc:
        raise HTTPException(409, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


def schedule_row(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"], "start_at": r["start_at"], "duration_sec": r["duration_sec"],
        "kind": r["kind"], "label": r["label"], "video_id": r["video_id"],
        "title": r["title"], "episode": r["episode"], "missing": bool(r["missing"]) if r["video_id"] else False,
        "category": r["category"], "color": r["color"],
    }


SCHEDULE_SELECT = (
    "SELECT s.*, v.title, v.episode, v.missing, c.name AS category, c.color "
    "FROM schedule s LEFT JOIN videos v ON v.id = s.video_id "
    "LEFT JOIN categories c ON c.id = v.category_id "
)


# ------------------------------------------------------------------ oldal
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


class FreshStaticFiles(StaticFiles):
    """A böngésző minden betöltéskor kérdezze meg, változott-e a fájl (különben frissítés után a régit mutatja)."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", FreshStaticFiles(directory=STATIC), name="static")


# ------------------------------------------------------------------ állapot és vezérlés
@app.get("/api/state")
def get_state(conn=Depends(get_conn)):
    engine = json.loads(db.get_state(conn, "engine", "{}") or "{}")
    hb = engine.get("heartbeat")
    alive = bool(hb) and (time.time() - db.from_iso(hb).timestamp()) < 5
    now = db.utcnow()
    nxt = conn.execute(SCHEDULE_SELECT + "WHERE s.start_at > ? ORDER BY s.start_at LIMIT 1", (now,)).fetchone()
    return {
        "server_time": now,
        "mode": db.get_state(conn, "mode", "on_air"),
        "now_playing": json.loads(db.get_state(conn, "now_playing", "{}") or "{}"),
        "engine": engine,
        "engine_alive": alive,
        "schedule_rev": int(db.get_state(conn, "schedule_rev", "0") or 0),
        "next": schedule_row(nxt) if nxt else None,
        "planned_until": db.get_state(conn, "planned_until"),
    }


class ModeIn(BaseModel):
    mode: str


@app.post("/api/mode")
def set_mode(body: ModeIn, conn=Depends(get_conn)):
    with http_errors(), conn:
        schedule.set_mode(conn, body.mode)
    return {"mode": body.mode}


# ------------------------------------------------------------------ videótár
@app.get("/api/videos")
def list_videos(conn=Depends(get_conn)):
    rows = conn.execute(
        "SELECT v.*, c.name AS category, c.color, h.last_aired FROM videos v "
        "LEFT JOIN categories c ON c.id = v.category_id "
        "LEFT JOIN (SELECT video_id, MAX(started_at) AS last_aired FROM history GROUP BY video_id) h "
        "  ON h.video_id = v.id "
        "ORDER BY v.folder, v.episode DESC, v.title"
    ).fetchall()
    return [
        {k: r[k] for k in ("id", "path", "title", "folder", "category_id", "category", "color", "episode",
                           "duration_sec", "fill_allowed", "burned_in", "missing", "added_at", "last_aired")}
        for r in rows
    ]


class VideoPatch(BaseModel):
    title: str | None = None
    category_id: int | None = None
    episode: int | None = None
    fill_allowed: bool | None = None
    burned_in: bool | None = None


@app.patch("/api/videos/{video_id}")
def patch_video(video_id: int, body: VideoPatch, conn=Depends(get_conn)):
    fields = body.model_dump(exclude_unset=True)   # csak a ténylegesen elküldött mezők
    if not fields:
        return {"ok": True}
    if "title" in fields and not (fields["title"] or "").strip():
        raise HTTPException(400, "A cím nem lehet üres")
    sets = ", ".join(f"{k} = ?" for k in fields)
    with conn:
        n = conn.execute(f"UPDATE videos SET {sets} WHERE id = ?", (*fields.values(), video_id)).rowcount
        schedule.bump_rev(conn)   # a naptárban is változhat a cím / szín
    if not n:
        raise HTTPException(404, "Nincs ilyen videó")
    return {"ok": True}


class VideoFlags(BaseModel):
    ids: list[int]
    fill_allowed: bool | None = None
    burned_in: bool | None = None


@app.post("/api/videos/flags")
def set_video_flags(body: VideoFlags, conn=Depends(get_conn)):
    fields = body.model_dump(exclude={"ids"}, exclude_none=True)
    if not fields:
        return {"updated": 0}
    sets = ", ".join(f"{k} = ?" for k in fields)
    with conn:   # egy tranzakció: vagy mind átáll, vagy egyik sem
        n = conn.executemany(f"UPDATE videos SET {sets} WHERE id = ?",
                             [(*fields.values(), i) for i in body.ids]).rowcount
    return {"updated": n}


# ------------------------------------------------------------------ kategóriák
class CategoryIn(BaseModel):
    name: str | None = None
    color: str | None = None
    folder: str | None = None


@app.get("/api/categories")
def list_categories(conn=Depends(get_conn)):
    rows = conn.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM videos v WHERE v.category_id = c.id) AS videos "
        "FROM categories c ORDER BY c.name").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/categories")
def create_category(body: CategoryIn, conn=Depends(get_conn)):
    if not (body.name or "").strip():
        raise HTTPException(400, "A név kötelező")
    try:
        with conn:
            cur = conn.execute("INSERT INTO categories(name, color, folder) VALUES (?, ?, ?)",
                               (body.name.strip(), body.color or "#607d8b", (body.folder or "").strip()))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Ilyen nevű kategória már van")
    return {"id": cur.lastrowid}


@app.patch("/api/categories/{cat_id}")
def patch_category(cat_id: int, body: CategoryIn, conn=Depends(get_conn)):
    fields = {k: (v.strip() if isinstance(v, str) else v) for k, v in body.model_dump(exclude_unset=True).items()}
    if "name" in fields and not fields["name"]:
        raise HTTPException(400, "A név nem lehet üres")
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        try:
            with conn:
                conn.execute(f"UPDATE categories SET {sets} WHERE id = ?", (*fields.values(), cat_id))
                schedule.bump_rev(conn)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Ilyen nevű kategória már van")
    return {"ok": True}


@app.delete("/api/categories/{cat_id}")
def delete_category(cat_id: int, conn=Depends(get_conn)):
    with conn:
        conn.execute("DELETE FROM categories WHERE id = ?", (cat_id,))   # a videói besorolatlanok lesznek
        schedule.bump_rev(conn)
    return {"ok": True}


# ------------------------------------------------------------------ menetrend
class ScheduleIn(BaseModel):
    start_at: str
    video_id: int | None = None       # None → visszaszámláló
    duration_sec: float | None = None
    label: str = ""


class SchedulePatch(BaseModel):
    start_at: str | None = None
    duration_sec: float | None = None
    label: str | None = None


@app.get("/api/schedule")
def list_schedule(start: str, end: str, conn=Depends(get_conn)):
    s, e = parse_time(start), parse_time(end)
    rows = conn.execute(
        SCHEDULE_SELECT + "WHERE s.start_at < ? AND s.start_at > ? ORDER BY s.start_at",
        (db.to_iso(e), db.to_iso(s - timedelta(days=1))),
    ).fetchall()
    items = [schedule_row(r) for r in rows]
    return [i for i in items if db.from_iso(i["start_at"]) + timedelta(seconds=i["duration_sec"]) > s]


@app.post("/api/schedule")
def create_schedule(body: ScheduleIn, conn=Depends(get_conn)):
    start = parse_time(body.start_at)
    with http_errors(), conn:
        item_id = schedule.add(conn, start, body.video_id, body.duration_sec, body.label)
    row = conn.execute(SCHEDULE_SELECT + "WHERE s.id = ?", (item_id,)).fetchone()
    return schedule_row(row)   # a naptár azonnal ki tudja rajzolni


class MoveIn(BaseModel):
    ids: list[int]
    delta_sec: float


@app.post("/api/schedule/move")
def move_schedule(body: MoveIn, conn=Depends(get_conn)):
    """Több elem (pl. egy reklámblokk) együttes eltolása; vagy mind átkerül, vagy egyik sem."""
    rows = [conn.execute("SELECT * FROM schedule WHERE id = ?", (i,)).fetchone() for i in body.ids]
    if not body.ids or None in rows:
        raise HTTPException(404, "Nincs ilyen elem")
    moved = [(r["id"], db.from_iso(r["start_at"]) + timedelta(seconds=round(body.delta_sec)), r["duration_sec"])
             for r in rows]
    with http_errors(), conn:
        for _, start, duration in moved:
            schedule.check_free(conn, start, duration, ignore_ids=set(body.ids))
        conn.executemany("UPDATE schedule SET start_at = ? WHERE id = ?",
                         [(db.to_iso(start), i) for i, start, _ in moved])
        schedule.bump_rev(conn)
    return {"ok": True}


class IdsIn(BaseModel):
    ids: list[int]


@app.post("/api/schedule/delete")
def delete_schedule(body: IdsIn, conn=Depends(get_conn)):
    with conn:
        return {"deleted": schedule.delete(conn, body.ids)}


@app.patch("/api/schedule/{item_id}")
def patch_schedule(item_id: int, body: SchedulePatch, conn=Depends(get_conn)):
    row = conn.execute("SELECT * FROM schedule WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Nincs ilyen elem")
    start = parse_time(body.start_at) if body.start_at else db.from_iso(row["start_at"])
    duration = round(body.duration_sec) if body.duration_sec is not None else row["duration_sec"]
    moved = body.start_at is not None or body.duration_sec is not None
    with http_errors(), conn:
        if moved:
            schedule.check_free(conn, start, duration, ignore_ids={item_id})
        conn.execute(
            "UPDATE schedule SET start_at = ?, duration_sec = ?, label = ? WHERE id = ?",
            (db.to_iso(start), duration, row["label"] if body.label is None else body.label.strip(), item_id),
        )
        schedule.bump_rev(conn)
    return {"ok": True}


# ------------------------------------------------------------------ vonalzó és Fill
class UntilIn(BaseModel):
    until: str


@app.put("/api/planned_until")
def set_planned_until(body: UntilIn, conn=Depends(get_conn)):
    with conn:
        db.set_state(conn, "planned_until", db.to_iso(parse_time(body.until)))
    return {"ok": True}


@app.post("/api/fill")
def run_fill(body: UntilIn, conn=Depends(get_conn)):
    until = parse_time(body.until)
    with http_errors(), conn:
        result = fill.fill(conn, CFG, until)
        db.set_state(conn, "planned_until", db.to_iso(until))
        schedule.bump_rev(conn)
    return result


# ------------------------------------------------------------------ adásnapló, fix sávok
@app.get("/api/history")
def list_history(start: str, end: str, conn=Depends(get_conn)):
    s, e = parse_time(start), parse_time(end)
    rows = conn.execute(
        "SELECT h.*, v.episode, c.name AS category, c.color FROM history h "
        "LEFT JOIN videos v ON v.id = h.video_id LEFT JOIN categories c ON c.id = v.category_id "
        "WHERE h.started_at < ? AND COALESCE(h.ended_at, ?) > ? ORDER BY h.started_at",
        (db.to_iso(e), db.utcnow(), db.to_iso(s)),
    ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/history/delete")
def delete_history(body: IdsIn, conn=Depends(get_conn)):
    if not CFG["web"].get("allow_history_delete", False):
        raise HTTPException(403, "Az adásnapló törlése le van tiltva (config: [web] allow_history_delete)")
    with conn:
        n = conn.executemany("DELETE FROM history WHERE id = ? AND ended_at IS NOT NULL",
                             [(i,) for i in body.ids]).rowcount
        schedule.bump_rev(conn)
    return {"deleted": n}


@app.get("/api/fixed_slots")
def fixed_slots():
    return CFG.get("fixed_slot", [])


@app.exception_handler(HTTPException)
async def http_error(_, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
