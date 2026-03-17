#!/usr/bin/env python3
"""
Kimi Bridge 本地程序
连接中继服务，收到 prompt 时调用 kimi --wire，将流式输出回传。
复用同一 Kimi 进程处理多轮对话，避免每轮重启导致的问题。
"""

import argparse
import asyncio
import json
import logging
import random
import string
import uuid

import websockets

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

KIMI_CMD = "kimi"


def generate_device_code() -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=8))


async def kimi_worker(
    prompt_queue: asyncio.Queue,
    current_ws_ref: list,
    cancel_event: asyncio.Event,
) -> None:
    """常驻任务：从队列取 prompt，复用同一 kimi 进程处理"""
    proc = None

    async def send(msg: dict) -> bool:
        try:
            w = current_ws_ref[0] if current_ws_ref else None
            if w:
                await w.send(json.dumps(msg))
                return True
        except Exception as e:
            logger.warning("Send error: %s", e)
        return False

    while True:
        try:
            item = await prompt_queue.get()
            if item is None:
                prompt_queue.task_done()
                break
            content = item

            if proc is None or proc.returncode is not None:
                try:
                    proc = await asyncio.create_subprocess_exec(
                        KIMI_CMD,
                        "--wire",
                        "--yolo",
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    logger.info("Kimi 进程已启动")
                except FileNotFoundError:
                    await send({"type": "error", "message": f"未找到 {KIMI_CMD}"})
                    await send({"type": "done"})
                    prompt_queue.task_done()
                    continue

            req_id = str(uuid.uuid4())
            prompt_msg = json.dumps({
                "jsonrpc": "2.0",
                "method": "prompt",
                "id": req_id,
                "params": {"user_input": content},
            }) + "\n"

            try:
                proc.stdin.write(prompt_msg.encode())
                await proc.stdin.drain()
            except Exception as e:
                await send({"type": "error", "message": str(e)})
                await send({"type": "done"})
                proc = None
                prompt_queue.task_done()
                continue

            try:
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    line = line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    if cancel_event.is_set():
                        cancel_event.clear()
                        cancel_id = str(uuid.uuid4())
                        cancel_msg = json.dumps({
                            "jsonrpc": "2.0",
                            "method": "cancel",
                            "id": cancel_id,
                            "params": {},
                        }) + "\n"
                        try:
                            proc.stdin.write(cancel_msg.encode())
                            await proc.stdin.drain()
                        except Exception:
                            pass

                    if msg.get("method") == "event":
                        params = msg.get("params", {})
                        if params.get("type") == "ContentPart":
                            payload = params.get("payload", {})
                            if payload.get("type") == "text":
                                text = payload.get("text", "")
                                if text:
                                    await send({"type": "chunk", "content": text})

                    if msg.get("id") == req_id and "result" in msg:
                        break
                    if msg.get("id") == req_id and "error" in msg:
                        err = msg["error"]
                        await send({
                            "type": "error",
                            "message": err.get("message", "Unknown error"),
                        })
                        break
            except Exception as e:
                logger.exception("Kimi 读取错误")
                await send({"type": "error", "message": str(e)})
                proc = None

            await send({"type": "done"})

        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.exception("Worker error: %s", e)
        finally:
            prompt_queue.task_done()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Kimi Bridge - 连接中继，调用本地 Kimi CLI")
    parser.add_argument(
        "--relay",
        default="ws://localhost:8000/ws/bridge",
        help="中继服务 WebSocket URL",
    )
    parser.add_argument(
        "--device-code",
        dest="device_code",
        default=None,
        help="设备码，不填则自动生成并打印",
    )
    args = parser.parse_args()

    device_code = args.device_code
    if not device_code:
        device_code = generate_device_code()
        print(f"设备码: {device_code}")
        print("在测试页面输入此设备码以连接")

    base = args.relay.rstrip("/")
    if "?" in base:
        ws_url = f"{base}&device_code={device_code}"
    else:
        ws_url = f"{base}?device_code={device_code}"

    logger.info("连接中继: %s", ws_url)

    prompt_queue: asyncio.Queue = asyncio.Queue()
    current_ws_ref: list = []
    cancel_event = asyncio.Event()

    worker_task = asyncio.create_task(
        kimi_worker(prompt_queue, current_ws_ref, cancel_event)
    )

    try:
        async for ws in websockets.connect(
            ws_url,
            ping_interval=20,
            ping_timeout=10,
            close_timeout=5,
        ):
            try:
                logger.info("已连接中继")
                current_ws_ref.clear()
                current_ws_ref.append(ws)

                async for message in ws:
                    try:
                        data = json.loads(message)
                    except json.JSONDecodeError:
                        continue

                    msg_type = data.get("type")
                    if msg_type == "prompt":
                        content = data.get("content", "")
                        await prompt_queue.put(content)
                    elif msg_type == "cancel":
                        cancel_event.set()

            except websockets.ConnectionClosed as e:
                logger.info("连接关闭: %s，5 秒后重连", e)
                current_ws_ref.clear()
                await asyncio.sleep(5)
            except Exception as e:
                logger.exception("Bridge error: %s", e)
                current_ws_ref.clear()
                await asyncio.sleep(5)
    finally:
        await prompt_queue.put(None)
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass


if __name__ == "__main__":
    asyncio.run(main())
