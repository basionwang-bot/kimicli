"""
Kimi Bridge 中继服务
接受 Bridge 和网页端的 WebSocket 连接，转发消息实现流式对话。
"""

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

RELAY_DIR = Path(__file__).parent
STATIC_DIR = RELAY_DIR / "static"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# device_code -> Bridge WebSocket
bridge_connections: dict[str, WebSocket] = {}
# device_code -> set of chat WebSockets (multiple web clients can watch same device)
chat_connections: dict[str, set[WebSocket]] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Relay server starting")
    yield
    bridge_connections.clear()
    for s in chat_connections.values():
        for ws in s:
            try:
                await ws.close()
            except Exception:
                pass
    chat_connections.clear()


app = FastAPI(title="Kimi Bridge Relay", lifespan=lifespan)


@app.get("/")
async def index():
    """返回测试页面"""
    return FileResponse(STATIC_DIR / "index.html")


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.websocket("/ws/bridge")
async def websocket_bridge(websocket: WebSocket):
    """Bridge 连接入口，query: ?device_code=xxx"""
    await websocket.accept()
    device_code = websocket.query_params.get("device_code", "").strip().lower()
    if not device_code or len(device_code) < 4:
        await websocket.send_json({"type": "error", "message": "device_code required"})
        await websocket.close()
        return

    # 若已有同设备码的 Bridge，先关闭旧连接
    if device_code in bridge_connections:
        try:
            await bridge_connections[device_code].close()
        except Exception:
            pass
        del bridge_connections[device_code]

    bridge_connections[device_code] = websocket
    chat_connections.setdefault(device_code, set())

    logger.info(f"Bridge connected: device_code={device_code}")

    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            msg_type = msg.get("type")

            # Bridge 发来的 chunk/done/error 需要转发给该设备的所有 chat 客户端
            if msg_type in ("chunk", "done", "error"):
                for chat_ws in list(chat_connections.get(device_code, [])):
                    try:
                        await chat_ws.send_text(data)
                    except Exception:
                        pass
            else:
                logger.warning(f"Unknown message type from bridge: {msg_type}")
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.exception(f"Bridge connection error: {e}")
    finally:
        if device_code in bridge_connections and bridge_connections[device_code] == websocket:
            del bridge_connections[device_code]
        logger.info(f"Bridge disconnected: device_code={device_code}")


@app.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket):
    """网页端连接，query: ?device_code=xxx"""
    await websocket.accept()
    device_code = websocket.query_params.get("device_code", "").strip().lower()
    if not device_code:
        await websocket.send_json({"type": "error", "message": "device_code required"})
        await websocket.close()
        return

    chat_connections.setdefault(device_code, set()).add(websocket)
    logger.info(f"Chat connected: device_code={device_code}")

    # 检查 Bridge 是否在线
    bridge_ws = bridge_connections.get(device_code)
    if not bridge_ws:
        await websocket.send_json({
            "type": "error",
            "message": f"设备 {device_code} 未连接，请先在本地运行 Bridge 并输入此设备码"
        })

    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            msg_type = msg.get("type")

            bridge_ws = bridge_connections.get(device_code)
            if not bridge_ws:
                await websocket.send_json({"type": "error", "message": "Bridge 未连接"})
                continue

            if msg_type == "prompt":
                try:
                    await bridge_ws.send_text(data)
                except Exception as e:
                    await websocket.send_json({"type": "error", "message": str(e)})
            elif msg_type == "cancel":
                try:
                    await bridge_ws.send_text(data)
                except Exception:
                    pass
            else:
                logger.warning(f"Unknown chat message type: {msg_type}")
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.exception(f"Chat connection error: {e}")
    finally:
        s = chat_connections.get(device_code)
        if s:
            s.discard(websocket)
            if not s:
                del chat_connections[device_code]
        logger.info(f"Chat disconnected: device_code={device_code}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
