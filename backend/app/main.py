"""Main FastAPI application for Multi-Game Automation Platform (port 18765, passwordless on private LAN/Tailscale)."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import websockets
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from app.core.events import event_bus
from app.core.paths import AGENT_PORT, FLOW_RUNS_DIR, FRONTEND_DIST_DIR, SERVER_PORT, ensure_dirs
from app.core.storage import storage
from app.services.catalog_service import catalog_service
from app.services.flow_service import flow_service
from app.services.run_service import run_service
from app.services.scheduler import scheduler_service
from app.services.tool_updater import tool_updater
from app.services.twin_controller import twin_controller


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_dirs()
    event_bus.bind_loop(asyncio.get_running_loop())
    scheduler_service.start()
    yield
    scheduler_service.stop()


app = FastAPI(title="多游戏自动化编排与分身控制台", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# -------------------- Health & Settings --------------------
@app.get("/api/v1/health")
def api_health():
    return {
        "ok": True,
        "port": SERVER_PORT,
        "active_run_id": run_service.active_run_id,
        "twin": twin_controller.get_status(),
    }


@app.get("/api/v1/settings")
def api_get_settings():
    return storage.get_settings()


@app.put("/api/v1/settings")
def api_put_settings(patch: dict[str, Any]):
    return storage.update_settings(patch)


# -------------------- Catalog & Task Configs --------------------
@app.get("/api/v1/catalog")
def api_get_catalog(force: bool = False):
    return catalog_service.get_catalog(force=force)


@app.post("/api/v1/catalog/{tool_id}/refresh")
def api_refresh_catalog(tool_id: str):
    data = catalog_service.refresh_tool(tool_id)
    event_bus.emit_sync("catalog.updated", {"tool_id": tool_id, "version": data.get("version")})
    return data


@app.get("/api/v1/tools/{tool_id}/tasks/{task_key}/config")
def api_get_task_config(tool_id: str, task_key: str):
    try:
        return catalog_service.get_task_config(tool_id, task_key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.put("/api/v1/tools/{tool_id}/tasks/{task_key}/config")
def api_put_task_config(tool_id: str, task_key: str, payload: dict[str, Any]):
    try:
        values = payload.get("values") if "values" in payload and isinstance(payload["values"], dict) else payload
        return catalog_service.save_task_config(tool_id, task_key, values)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -------------------- Flows --------------------
@app.get("/api/v1/flows")
def api_list_flows():
    return flow_service.list_flows()


@app.get("/api/v1/flows/{flow_id}")
def api_get_flow(flow_id: str):
    try:
        return flow_service.get_flow(flow_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/flows")
def api_create_flow(payload: dict[str, Any]):
    try:
        return flow_service.save_flow(None, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/v1/flows/{flow_id}")
def api_update_flow(flow_id: str, payload: dict[str, Any]):
    try:
        return flow_service.save_flow(flow_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/v1/flows/{flow_id}")
def api_delete_flow(flow_id: str):
    try:
        flow_service.delete_flow(flow_id)
        return {"ok": True}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# -------------------- Runs & Logs --------------------
@app.get("/api/v1/runs")
def api_list_runs(limit: int = Query(40, ge=1, le=200)):
    return {"active_run_id": run_service.active_run_id, "runs": run_service.list_runs(limit=limit)}


@app.post("/api/v1/runs")
def api_start_run(payload: dict[str, Any]):
    try:
        return run_service.start_flow_run(
            flow_id=payload.get("flow_id"),
            inline_flow=payload.get("inline_flow"),
            single_step=payload.get("single_step"),
            trigger=payload.get("trigger", "manual"),
            after_action=payload.get("after_action", "keep"),
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.post("/api/v1/runs/stop")
def api_stop_active_run():
    return run_service.stop_active_run()


@app.get("/api/v1/runs/{run_id}")
def api_get_run(run_id: str):
    try:
        return run_service.get_run_detail(run_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/runs/{run_id}/logs/{filename}")
def api_get_run_log(run_id: str, filename: str):
    try:
        content = run_service.read_log_file(run_id, filename)
        return PlainTextResponse(content)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/runs/{run_id}/screenshots/{subpath:path}")
def api_get_run_screenshot(run_id: str, subpath: str):
    run_dir = (FLOW_RUNS_DIR / run_id).resolve()
    target = (run_dir / subpath).resolve()
    if run_dir not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="截图不存在")
    return FileResponse(target)


# -------------------- Desktop Twin --------------------
@app.get("/api/v1/twin/status")
def api_twin_status():
    return twin_controller.get_status()


@app.post("/api/v1/twin/start")
async def api_twin_start():
    try:
        return await asyncio.to_thread(twin_controller.start)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/v1/twin/reconnect")
async def api_twin_reconnect():
    try:
        return await asyncio.to_thread(twin_controller.reconnect)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/v1/twin/disconnect")
async def api_twin_disconnect():
    try:
        return await asyncio.to_thread(twin_controller.disconnect)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/v1/twin/stop")
async def api_twin_stop():
    try:
        return await asyncio.to_thread(twin_controller.stop)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/v1/twin/focus-game")
async def api_twin_focus_game():
    try:
        return await asyncio.to_thread(twin_controller.focus_game)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/twin/screenshot")
async def api_twin_screenshot(width: int = Query(1280, ge=320, le=1920), quality: int = Query(75, ge=20, le=95)):
    st = twin_controller.get_status()
    if st["state"] != "active" or st["session_id"] is None:
        raise HTTPException(status_code=503, detail="桌面分身未处于连接状态。")
    if not st["agent_online"]:
        await asyncio.to_thread(twin_controller.ensure_agent, st["session_id"])
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        r = await client.get(f"http://127.0.0.1:{AGENT_PORT}/screenshot", params={"width": width, "quality": quality})
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail="分身截图失败")
        return Response(content=r.content, media_type="image/jpeg")


@app.post("/api/v1/twin/input")
async def api_twin_input(ev: dict[str, Any]):
    async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
        r = await client.post(f"http://127.0.0.1:{AGENT_PORT}/input", json=ev)
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail="输入注入失败")
        return r.json()


@app.put("/api/v1/twin/credentials")
def api_save_twin_credentials(payload: dict[str, Any]):
    try:
        acc = twin_controller.save_credential(str(payload.get("account") or ""), str(payload.get("password") or ""))
        return {"ok": True, "saved_account": acc}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/v1/twin/credentials")
def api_delete_twin_credentials():
    twin_controller.clear_credential()
    return {"ok": True}


# -------------------- Tool Download / Upgrade --------------------
@app.get("/api/v1/tools")
def api_list_tools():
    return {"tools": tool_updater.list_tools(), "jobs": storage.list_tool_jobs(20)}


@app.post("/api/v1/tools/{tool_id}/check-update")
async def api_check_tool_update(tool_id: str):
    try:
        return await asyncio.to_thread(tool_updater.check_update, tool_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/v1/tools/{tool_id}/upgrade")
def api_upgrade_tool(tool_id: str, payload: dict[str, Any] | None = None):
    try:
        target = (payload or {}).get("target_version")
        return tool_updater.start_upgrade(tool_id, target_version=target)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


# -------------------- Schedules --------------------
@app.get("/api/v1/schedules")
def api_list_schedules():
    return storage.list_schedules()


@app.post("/api/v1/schedules")
def api_create_schedule(payload: dict[str, Any]):
    sid = payload.get("id") or f"sch-{uuid4().hex[:8]}"
    return storage.upsert_schedule({**payload, "id": sid})


@app.put("/api/v1/schedules/{sid}")
def api_update_schedule(sid: str, payload: dict[str, Any]):
    return storage.upsert_schedule({**payload, "id": sid})


@app.delete("/api/v1/schedules/{sid}")
def api_delete_schedule(sid: str):
    storage.delete_schedule(sid)
    return {"ok": True}


# -------------------- WebSockets --------------------
@app.websocket("/ws/events")
async def ws_events(ws: WebSocket):
    await event_bus.connect(ws)
    try:
        while True:
            # Keepalive ping/pong
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        event_bus.disconnect(ws)


@app.websocket("/ws/twin/stream")
async def ws_twin_stream(ws: WebSocket, quality: str = "balanced"):
    await ws.accept()
    st = twin_controller.get_status()
    if st["state"] != "active" or st["session_id"] is None:
        await ws.close(code=1013, reason="Twin session not active")
        return
    if not st["agent_online"]:
        try:
            await asyncio.to_thread(twin_controller.ensure_agent, st["session_id"])
        except Exception as exc:
            await ws.close(code=1011, reason=str(exc)[:100])
            return

    agent_url = f"ws://127.0.0.1:{AGENT_PORT}/ws/stream?quality={quality}"
    try:
        async with websockets.connect(agent_url, max_size=8 * 1024 * 1024, proxy=None) as upstream:
            async def client_to_agent():
                try:
                    while True:
                        msg = await ws.receive_text()
                        await upstream.send(msg)
                except Exception:
                    pass

            async def agent_to_client():
                try:
                    async for frame in upstream:
                        if isinstance(frame, bytes):
                            await ws.send_bytes(frame)
                        else:
                            await ws.send_text(frame)
                except Exception:
                    pass

            t1 = asyncio.create_task(client_to_agent())
            t2 = asyncio.create_task(agent_to_client())
            done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
    except Exception:
        try:
            await ws.close(code=1011)
        except Exception:
            pass


@app.websocket("/ws/twin/input")
async def ws_twin_input(ws: WebSocket):
    await ws.accept()
    agent_url = f"ws://127.0.0.1:{AGENT_PORT}/ws/input"
    try:
        async with websockets.connect(agent_url, proxy=None) as upstream:
            while True:
                msg = await ws.receive_text()
                await upstream.send(msg)
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await ws.close(code=1011)
        except Exception:
            pass


# -------------------- Static Frontend Hosting (SPA) --------------------
if FRONTEND_DIST_DIR.is_dir():
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = (FRONTEND_DIST_DIR / full_path).resolve()
        if full_path and FRONTEND_DIST_DIR.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        index = FRONTEND_DIST_DIR / "index.html"
        if index.is_file():
            return FileResponse(index)
        return PlainTextResponse("前端尚未构建，请运行 npm run build。", status_code=503)
