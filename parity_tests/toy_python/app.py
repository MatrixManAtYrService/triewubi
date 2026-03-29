"""Toy FastAPI + WebSocket app mirroring triewubi's architecture."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

app = FastAPI()
STATIC = Path(__file__).parent / "static"


@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"})


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    state = {"buffer": "", "committed": []}
    try:
        while True:
            key = await websocket.receive_text()
            if key == "Backspace":
                state["buffer"] = state["buffer"][:-1]
            elif key == " ":
                if state["buffer"]:
                    state["committed"].append(state["buffer"])
                    state["buffer"] = ""
            elif len(key) == 1 and "a" <= key <= "z":
                state["buffer"] += key

            if state["buffer"]:
                status = "composing"
            elif state["committed"]:
                status = "committed"
            else:
                status = "idle"

            await websocket.send_json({
                "status": status,
                "buffer": state["buffer"],
                "committed": state["committed"],
            })
    except WebSocketDisconnect:
        pass
