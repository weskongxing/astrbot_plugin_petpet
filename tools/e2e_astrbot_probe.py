"""AstrBot Petpet 插件端到端验收探针（OneBot v11 反向 WebSocket 注入）。

在 AstrBot 容器内运行，以伪造 OneBot 客户端身份连接 aiocqhttp 反向 WS 服务端，
注入真实的群聊消息事件，并捕获 AstrBot 发出的 send_group_msg 调用以校验产物。

以伪造 NapCat 客户端的身份连接 AstrBot 的 aiocqhttp 反向 WS 服务端，
注入一条真实的群聊消息事件「/摸头 @某人」，然后接收 AstrBot 发出的
send_group_msg API 调用，取出其中的图片段并落盘校验。

用法：
    python3 petpet_e2e.py [--port 6197] [--command "/摸头"] [--out /AstrBot/data/petpet_e2e_out]
"""

import argparse
import asyncio
import base64
import json
import os
import sys
import time

import websockets

TOKEN = "hfqz6666"
SELF_ID = 3000000001
GROUP_ID = 900000001
SENDER_ID = 10001
TARGET_ID = 10002


async def run(
    port: int,
    command: str,
    out_prefix: str,
    timeout: float,
    ready_timeout: float = 180.0,
    expect: str = "image",
    collect_all: bool = False,
    with_at: bool = True,
    image_url: str = "",
    at_bot: bool = False,
) -> int:
    """执行一次端到端注入测试。

    Args:
        port: AstrBot 反向 WS 端口。
        command: 要注入的指令文本。
        out_prefix: 产物输出路径前缀。
        timeout: 等待响应的秒数。
        ready_timeout: 等待服务端就绪的最长秒数。
        expect: 期望的回复类型，image 表示必须带图片，text 表示只要求有回复，
            none 表示预期没有任何回复。
        collect_all: 为 True 时持续收集所有发送调用，直到超时。
        with_at: 是否在消息中附带 @ 段。
        image_url: 非空时在消息中附带一个该 URL 的图片段。
        at_bot: 是否在消息开头 @ 机器人自身。

    Returns:
        进程退出码，0 表示通过。
    """
    uri = "ws://127.0.0.1:%d/ws" % port
    headers = {
        "Authorization": "Bearer " + TOKEN,
        "X-Client-Role": "universal",
        "X-Self-ID": str(SELF_ID),
    }
    print("[信息] 连接 %s" % uri)

    # 等待 AstrBot 平台适配器就绪：插件加载完成前反向 WS 服务端可能尚未监听
    ready_deadline = time.time() + ready_timeout
    ws_conn = None
    last_error = None
    while time.time() < ready_deadline:
        try:
            ws_conn = await websockets.connect(
                uri, additional_headers=headers, max_size=None, open_timeout=10
            )
            break
        except Exception as exc:  # noqa: BLE001 - 需要重试等待服务端监听
            last_error = exc
            await asyncio.sleep(3)
    if ws_conn is None:
        print("[失败] 无法连接 AstrBot 反向 WS 服务端: %s" % last_error)
        return 1
    print("[信息] 连接成功")

    async with ws_conn as ws:
        await ws.send(
            json.dumps(
                {
                    "post_type": "meta_event",
                    "meta_event_type": "lifecycle",
                    "sub_type": "connect",
                    "self_id": SELF_ID,
                    "time": int(time.time()),
                }
            )
        )
        await asyncio.sleep(1.5)

        message = [{"type": "text", "data": {"text": command}}]
        if at_bot:
            message.insert(
                0, {"type": "at", "data": {"qq": str(SELF_ID), "name": "PetpetE2EBot"}}
            )
        if with_at:
            message.append(
                {"type": "at", "data": {"qq": str(TARGET_ID), "name": "测试对象"}}
            )
        if image_url:
            message.append({"type": "image", "data": {"url": image_url}})
        event = {
            "post_type": "message",
            "message_type": "group",
            "sub_type": "normal",
            "message_id": int(time.time()) % 100000,
            "group_id": GROUP_ID,
            "group_name": "Petpet 验收测试群",
            "user_id": SENDER_ID,
            "self_id": SELF_ID,
            "raw_message": command,
            "font": 0,
            "message": message,
            "sender": {
                "user_id": SENDER_ID,
                "nickname": "测试发起人",
                "card": "测试发起人",
                "role": "member",
            },
            "time": int(time.time()),
        }
        await ws.send(json.dumps(event))
        print("[信息] 已注入事件: %s @ %s" % (command, TARGET_ID))

        deadline = time.time() + timeout
        captured = []
        while time.time() < deadline:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=min(remaining, 5))
            except asyncio.TimeoutError:
                continue
            try:
                payload = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(payload, dict):
                continue

            action = payload.get("action")
            if not action:
                continue
            params = payload.get("params") or {}
            echo = payload.get("echo")

            data = {}
            if action == "get_login_info":
                data = {"user_id": SELF_ID, "nickname": "PetpetE2EBot"}
            elif action == "get_version_info":
                data = {
                    "app_name": "petpet-e2e",
                    "app_version": "1.0",
                    "protocol_version": "v11",
                }
            elif action == "get_group_info":
                data = {
                    "group_id": GROUP_ID,
                    "group_name": "Petpet 验收测试群",
                    "member_count": 3,
                }
            elif action in ("get_group_member_info", "get_stranger_info"):
                uid = params.get("user_id", 0)
                data = {
                    "user_id": uid,
                    "nickname": "用户%s" % uid,
                    "card": "用户%s" % uid,
                    "sex": "unknown",
                    "age": 0,
                }
            elif action == "get_msg":
                data = {
                    "message_id": params.get("message_id", 0),
                    "message": [],
                    "sender": {"user_id": SENDER_ID, "nickname": "测试发起人"},
                }
            elif action == "can_send_image":
                data = {"yes": True}
            elif action == "can_send_record":
                data = {"yes": True}

            await ws.send(
                json.dumps(
                    {"status": "ok", "retcode": 0, "data": data, "echo": echo}
                )
            )

            if action in ("send_group_msg", "send_msg", "send_private_msg"):
                captured.append(params)
                print("[信息] 捕获到 %s 调用" % action)
                if action in ("send_group_msg", "send_msg") and not collect_all:
                    break

        if not captured:
            if expect == "none":
                print("[完成] 符合预期：未产生任何回复")
                return 0
            print("[失败] 超时未捕获到任何发送调用")
            return 1
        if expect == "none":
            print("[失败] 预期不回复，但捕获到发送调用")
            return 1

        params = captured[0]
        segments = params.get("message")
        if isinstance(segments, str):
            print("[信息] 文本形式消息段: %s" % segments[:200])
            segments = []
        if not segments:
            print("[失败] 发送内容为空")
            return 1

        texts = []
        image_paths = []
        has_at = False
        for index, seg in enumerate(segments):
            seg_type = seg.get("type")
            seg_data = seg.get("data") or {}
            if seg_type == "text":
                texts.append(str(seg_data.get("text", "")))
            elif seg_type == "at":
                has_at = True
                texts.append("[At:%s]" % seg_data.get("qq"))
            elif seg_type == "image":
                raw_file = str(seg_data.get("file", ""))
                data = None
                if raw_file.startswith("base64://"):
                    data = base64.b64decode(raw_file[len("base64://") :])
                elif raw_file.startswith("file://"):
                    with open(raw_file[len("file://") :], "rb") as handle:
                        data = handle.read()
                elif os.path.isfile(raw_file):
                    with open(raw_file, "rb") as handle:
                        data = handle.read()
                if data:
                    ext = "gif" if data[:4] == b"GIF8" else "png"
                    path = "%s_%d.%s" % (out_prefix, index, ext)
                    with open(path, "wb") as handle:
                        handle.write(data)
                    image_paths.append((path, len(data), ext))

        print("[信息] 文本内容: %s" % "".join(texts).strip().replace("\n", " | "))
        print("[信息] 是否包含 At 段: %s" % has_at)
        if collect_all:
            print("[信息] 共捕获 %d 条发送调用" % len(captured))
            for seq, item in enumerate(captured, 1):
                segs = item.get("message")
                if isinstance(segs, str):
                    print("  [%d] 文本: %s" % (seq, segs.replace("\n", " | ")[:160]))
                    continue
                kinds = [seg.get("type") for seg in (segs or [])]
                joined = "".join(
                    str((seg.get("data") or {}).get("text", ""))
                    for seg in (segs or [])
                    if seg.get("type") == "text"
                )
                print(
                    "  [%d] 段类型=%s 文本长度=%d"
                    % (seq, ",".join(str(k) for k in kinds), len(joined))
                )

        if not image_paths:
            if expect == "text":
                print("[完成] 端到端验收通过（文本回复）")
                return 0
            print("[失败] 发送内容中不含图片")
            return 1

        for path, size, ext in image_paths:
            print("[完成] 图片已保存: %s (%s, %d 字节)" % (path, ext, size))
            try:
                from PIL import Image

                with Image.open(path) as img:
                    print(
                        "[完成] 图片校验: 格式=%s 尺寸=%sx%s 帧数=%s"
                        % (img.format, img.width, img.height, getattr(img, "n_frames", 1))
                    )
            except Exception as exc:  # noqa: BLE001 - 校验失败也要报告
                print("[警告] 图片二次校验失败: %s" % exc)

        print("[完成] 端到端验收通过")
        return 0


def main() -> int:
    """命令行入口。

    Returns:
        进程退出码。
    """
    parser = argparse.ArgumentParser(description="Petpet 插件端到端验收")
    parser.add_argument("--port", type=int, default=6197)
    parser.add_argument("--command", default="/摸头")
    parser.add_argument("--out", default="/AstrBot/data/petpet_e2e_out")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--ready-timeout", type=float, default=180.0)
    parser.add_argument("--expect", default="image", choices=["image", "text", "none"])
    parser.add_argument("--no-at", action="store_true")
    parser.add_argument("--image-url", default="")
    parser.add_argument("--at-bot", action="store_true")
    parser.add_argument("--all", action="store_true", dest="collect_all")
    args = parser.parse_args()
    return asyncio.run(
        run(
            args.port,
            args.command,
            args.out,
            args.timeout,
            ready_timeout=args.ready_timeout,
            expect=args.expect,
            collect_all=args.collect_all,
            with_at=not args.no_at,
            image_url=args.image_url,
            at_bot=args.at_bot,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
