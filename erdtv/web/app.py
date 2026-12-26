"""A weboldal szervere (FastAPI): kiszolgálja az oldalt, és API-t ad az adatbázishoz.

Bemenet:  a böngésző kérései (kattintások, behúzás, szerkesztés)
Kimenet:  sorok a `schedule`, `videos`, `categories` táblában; parancs a `state.mode` kulcsban
          (a playout ezt olvassa – közvetlenül nem beszélnek egymással)

Futtatás:  python -m erdtv.web      → http://<gép>:8080

API röviden (minden válasz JSON):
    GET    /api/state                   mi megy most, üzemmód, motor él-e, következő elem
    POST   /api/mode                    {"mode": "on_air" | "standby" | "off"}
    GET    /api/videos                  videótár (+ kategória, utoljára adva)
    PATCH  /api/videos/{id}             {"title", "category_id", "episode", "fill_allowed"}
    GET/POST/PATCH/DELETE /api/categories[/{id}]
    GET    /api/schedule?start=&end=    tervezett elemek az időszakban
    POST   /api/schedule                új elem (videó vagy visszaszámláló)
    PATCH  /api/schedule/{id}           áthelyezés / hossz / felirat
    DELETE /api/schedule/{id}
    POST   /api/schedule/delete         {"ids"}  több elem törlése egyszerre
    POST   /api/history/delete          {"ids"}  több naplósor törlése (a futó kimarad)
    GET    /api/history?start=&end=     adásnapló az időszakban
    DELETE /api/history/{id}            naplósor törlése (teszteléshez; [web] allow_history_delete)
    PUT    /api/planned_until           {"until"}  a vonalzó helye
    POST   /api/fill                    {"until"}  üres részek kitöltése a vonalzóig (erdtv/fill.py)
    GET    /api/fixed_slots             fix műsorsávok (config.toml)
"""

import base64
import json
import math
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from erdtv import config, db, fill

CFG = config.load()
STATIC = config.ROOT / "erdtv" / "web" / "static"
OVERLAP_TOLERANCE = 0.001  # mp; gyakorlatilag nulla: két elem soha nem fut egyszerre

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


def bump_rev(conn: sqlite3.Connection) -> None:
    """A menetrend „verziója”: minden módosításnál nő, így a többi nyitott böngésző tudja, hogy frissítsen."""
    rev = int(db.get_state(conn, "schedule_rev", "0") or 0) + 1
    db.set_state(conn, "schedule_rev", str(rev))


def check_slot(conn: sqlite3.Connection, start: datetime, duration: float, ignore_ids: set[int] = frozenset()) -> None:
    """Az elem nem fedhet át mással. A terv bárhol szerkeszthető (múlt is): a lejátszó mindig csak azt
    nézi, mi van a terv szerint *most*, így a múlt átírása az adást nem érinti, a futó elem cseréje
    pedig azonnal (a falióra szerinti pozícióból) érvényesül. Ami ténylegesen lement, az adásnaplóban marad."""
    if duration < 1:
        raise HTTPException(400, "Túl rövid elem")
    end = start + timedelta(seconds=duration)
    rows = conn.execute(
        "SELECT s.id, s.start_at, s.duration_sec, COALESCE(v.title, s.label) AS title "
        "FROM schedule s LEFT JOIN videos v ON v.id = s.video_id "
        "WHERE s.start_at < ? AND s.start_at > ?",
        (db.to_iso(end), db.to_iso(start - timedelta(days=2))),
    ).fetchall()
    for r in rows:
        if r["id"] in ignore_ids:
            continue
        o_start = db.from_iso(r["start_at"])
        o_end = o_start + timedelta(seconds=r["duration_sec"])
        overlap = (min(end, o_end) - max(start, o_start)).total_seconds()
        if overlap > OVERLAP_TOLERANCE:
            local = o_start.astimezone().strftime("%H:%M")
            raise HTTPException(409, f"Átfedés: „{r['title'] or 'visszaszámláló'}” ({local})")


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
    if body.mode not in ("on_air", "standby", "off"):
        raise HTTPException(400, "Ismeretlen üzemmód")
    with conn:
        db.set_state(conn, "mode", body.mode)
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
                           "duration_sec", "fill_allowed", "missing", "added_at", "last_aired")}
        for r in rows
    ]


class VideoPatch(BaseModel):
    title: str | None = None
    category_id: int | None = None
    episode: int | None = None
    fill_allowed: bool | None = None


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
        bump_rev(conn)   # a naptárban is változhat a cím / szín
    if not n:
        raise HTTPException(404, "Nincs ilyen videó")
    return {"ok": True}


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
                bump_rev(conn)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Ilyen nevű kategória már van")
    return {"ok": True}


@app.delete("/api/categories/{cat_id}")
def delete_category(cat_id: int, conn=Depends(get_conn)):
    with conn:
        conn.execute("DELETE FROM categories WHERE id = ?", (cat_id,))   # a videói besorolatlanok lesznek
        bump_rev(conn)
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
    if body.video_id is None:
        kind, duration = "countdown", round(body.duration_sec or 300)
    else:
        video = conn.execute("SELECT * FROM videos WHERE id = ?", (body.video_id,)).fetchone()
        if not video:
            raise HTTPException(404, "Nincs ilyen videó")
        # egész másodpercre lefelé: a következő elem így pontosan a végén kezdődik (nincs átfedés, nincs rés);
        # a videó utolsó tört másodperce (jellemzően fekete) elmarad
        kind, duration = "manual", body.duration_sec or max(1, math.floor(video["duration_sec"]))
    with conn:
        check_slot(conn, start, duration)
        cur = conn.execute(
            "INSERT INTO schedule(start_at, duration_sec, video_id, kind, label) VALUES (?, ?, ?, ?, ?)",
            (db.to_iso(start), duration, body.video_id, kind, body.label.strip()),
        )
        bump_rev(conn)
    row = conn.execute(SCHEDULE_SELECT + "WHERE s.id = ?", (cur.lastrowid,)).fetchone()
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
    with conn:
        for _, start, duration in moved:
            check_slot(conn, start, duration, ignore_ids=set(body.ids))
        conn.executemany("UPDATE schedule SET start_at = ? WHERE id = ?",
                         [(db.to_iso(start), i) for i, start, _ in moved])
        bump_rev(conn)
    return {"ok": True}


class IdsIn(BaseModel):
    ids: list[int]


@app.post("/api/schedule/delete")
def delete_schedule_many(body: IdsIn, conn=Depends(get_conn)):
    with conn:
        n = conn.executemany("DELETE FROM schedule WHERE id = ?", [(i,) for i in body.ids]).rowcount
        bump_rev(conn)
    return {"deleted": n}


@app.patch("/api/schedule/{item_id}")
def patch_schedule(item_id: int, body: SchedulePatch, conn=Depends(get_conn)):
    row = conn.execute("SELECT * FROM schedule WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Nincs ilyen elem")
    start = parse_time(body.start_at) if body.start_at else db.from_iso(row["start_at"])
    duration = round(body.duration_sec) if body.duration_sec is not None else row["duration_sec"]
    moved = body.start_at is not None or body.duration_sec is not None
    with conn:
        if moved:
            check_slot(conn, start, duration, ignore_ids={item_id})
        conn.execute(
            "UPDATE schedule SET start_at = ?, duration_sec = ?, label = ? WHERE id = ?",
            (db.to_iso(start), duration, row["label"] if body.label is None else body.label.strip(), item_id),
        )
        bump_rev(conn)
    return {"ok": True}


@app.delete("/api/schedule/{item_id}")
def delete_schedule(item_id: int, conn=Depends(get_conn)):
    row = conn.execute("SELECT * FROM schedule WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Nincs ilyen elem")
    with conn:
        conn.execute("DELETE FROM schedule WHERE id = ?", (item_id,))
        bump_rev(conn)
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
    try:
        with conn:
            result = fill.fill(conn, CFG, until)
            db.set_state(conn, "planned_until", db.to_iso(until))
            bump_rev(conn)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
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
def delete_history_many(body: IdsIn, conn=Depends(get_conn)):
    if not CFG["web"].get("allow_history_delete", False):
        raise HTTPException(403, "Az adásnapló törlése le van tiltva (config: [web] allow_history_delete)")
    with conn:
        n = conn.executemany("DELETE FROM history WHERE id = ? AND ended_at IS NOT NULL",
                             [(i,) for i in body.ids]).rowcount
        bump_rev(conn)
    return {"deleted": n}


@app.delete("/api/history/{row_id}")
def delete_history(row_id: int, conn=Depends(get_conn)):
    if not CFG["web"].get("allow_history_delete", False):
        raise HTTPException(403, "Az adásnapló törlése le van tiltva (config: [web] allow_history_delete)")
    row = conn.execute("SELECT ended_at FROM history WHERE id = ?", (row_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Nincs ilyen naplósor")
    if row["ended_at"] is None:
        raise HTTPException(409, "A most futó naplósor nem törölhető")
    with conn:
        conn.execute("DELETE FROM history WHERE id = ?", (row_id,))
        bump_rev(conn)   # a nyitott böngészők frissítenek (az „Utoljára adva” is változhat)
    return {"ok": True}


@app.get("/api/fixed_slots")
def fixed_slots():
    return CFG.get("fixed_slot", [])


@app.exception_handler(HTTPException)
async def http_error(_, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
