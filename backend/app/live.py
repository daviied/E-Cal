"""Live updates: every open tab hears about each change to the data, so no
one has to refresh to see what another tab, device or the HP Prime sync did.

db.py calls `changed` after each committed write (from the request's worker
thread or the sync's). Every tab connected to /api/live gets
{"type": "change", "kind", "id", "deleted", "origin", "v"} and reloads what
it shows. "origin" is the X-CV-Client header of the request that made the
change, so a tab can skip its own echoes; it is empty for the sync.

Where a reverse proxy does not pass WebSockets on, a tab polls
GET /api/live/version instead and reloads when "v" moves. "v" starts with a
random boot id, so a restart (which forgets the count) is still a change.
"""
import asyncio
import contextvars
import os
import threading

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect

origin = contextvars.ContextVar("cv_origin", default="")

_boot = os.urandom(3).hex()
_count = 0
_count_lock = threading.Lock()
_sockets: set = set()
_loop = None

router = APIRouter()


def version() -> str:
    return "%s-%d" % (_boot, _count)


async def set_origin(request: Request):
    """Dependency on the API: notes which tab is asking. It is async so the
    value is set in the request's own context, which the worker thread
    running a plain `def` endpoint inherits."""
    origin.set(request.headers.get("x-cv-client", "")[:64])


def changed(kind, item_id=None, deleted=False):
    global _count
    with _count_lock:
        _count += 1
        v = version()
    if _loop is None or not _sockets:
        return
    msg = {"type": "change", "kind": kind, "id": item_id, "deleted": bool(deleted),
           "origin": origin.get(), "v": v}
    try:
        _loop.call_soon_threadsafe(lambda: _loop.create_task(_broadcast(msg)))
    except RuntimeError:  # the loop has closed (shutdown)
        pass


async def _broadcast(msg):
    for ws in list(_sockets):
        try:
            await ws.send_json(msg)
        except Exception:  # noqa: BLE001 - that tab went away; its handler cleans up
            _sockets.discard(ws)


@router.get("/api/live/version")
def live_version(request: Request):
    if not request.session.get("authed"):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"v": version()}


@router.websocket("/api/live")
async def live_ws(ws: WebSocket):
    global _loop
    if not ws.session.get("authed"):
        await ws.close(code=4401)
        return
    await ws.accept()
    _loop = asyncio.get_running_loop()
    _sockets.add(ws)
    try:
        await ws.send_json({"type": "hello", "v": version()})
        while True:
            # Tabs only send "ping" (keeps proxies from closing an idle socket).
            msg = await ws.receive_json()
            if msg.get("type") == "ping":
                await ws.send_json({"type": "pong", "v": version()})
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass
    finally:
        _sockets.discard(ws)
