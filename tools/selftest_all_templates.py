"""离线全量模板自检脚本。

对 data/xmmt.dituon.petpet 下的全部模板逐个执行「解析 + 渲染」，
打开编码后的产物验证格式、尺寸与帧数，并输出耗时与产物统计。

用法：
    python tools/selftest_all_templates.py [--data-dir <路径>] [--out <目录>] [--save]
"""

import argparse
import io
import os
import sys
import time
import traceback
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw, ImageSequence

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from petpet.registry import Registry  # noqa: E402
from petpet.render_v1 import render_v1  # noqa: E402
from petpet.render_v4 import render_v4  # noqa: E402
from petpet.template_v1 import load_template_v1  # noqa: E402
from petpet.template_v4 import load_template_v4  # noqa: E402

DEFAULT_DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "xmmt.dituon.petpet",
)


def make_avatar(color: Tuple[int, int, int], size: int = 300) -> Image.Image:
    """生成一张带明显标记的测试头像。

    Args:
        color: 主色 RGB 三元组。
        size: 图像边长。

    Returns:
        RGBA 测试头像。
    """
    image = Image.new("RGBA", (size, size), color + (255,))
    draw = ImageDraw.Draw(image)
    draw.ellipse((20, 20, size - 20, size - 20), fill=(255, 255, 255, 255))
    draw.line((0, 0, size, size), fill=(0, 0, 0, 255), width=6)
    return image


def run(data_dir: str, out_dir: str, save: bool) -> int:
    """执行全量自检。

    Args:
        data_dir: 模板目录。
        out_dir: 产物输出目录。
        save: 是否把渲染结果写入磁盘。

    Returns:
        进程退出码，0 表示全部通过。
    """
    registry = Registry(data_dir)
    total = registry.load()
    print(f"[信息] 扫描到模板 {total} 个，目录 {data_dir}")
    if not total:
        print("[失败] 没有发现可验证的模板")
        return 1

    to_image = make_avatar((200, 40, 40))
    from_image = make_avatar((40, 80, 200))
    images: Dict[str, Any] = {
        "to": to_image,
        "from": from_image,
        "random": to_image,
    }
    text_context = {"to": "测试对象", "from": "测试发起人", "group": "测试群", "bot": "测试机娘"}

    if save:
        os.makedirs(out_dir, exist_ok=True)

    failures: List[Tuple[str, str]] = []
    slow: List[Tuple[str, int]] = []
    total_bytes = 0
    durations: List[int] = []

    for info in sorted(registry.all(), key=lambda item: item.name):
        started = time.time()
        try:
            if info.format == "v1":
                template = load_template_v1(info.path, info.name)
                result = render_v1(template, images, text_context)
            else:
                template = load_template_v4(info.path, info.name)
                result = render_v4(template, images, text_context)
            if not result or not result.data:
                raise RuntimeError("渲染结果为空")
            expected = "GIF" if template.type.lower() == "gif" else "PNG"
            with Image.open(io.BytesIO(result.data)) as image:
                if image.format != expected or image.size != (result.width, result.height):
                    raise RuntimeError(f"产物实际格式或尺寸与预期不符: {image.format} {image.size}")
                frames = 0
                for frame in ImageSequence.Iterator(image):
                    frame.load()
                    frames += 1
                if not 1 <= frames <= result.frames or (expected == "PNG" and frames != 1):
                    raise RuntimeError(f"产物帧数异常: {frames} / {result.frames}")
            total_bytes += len(result.data)
            if save:
                with open(os.path.join(out_dir, f"{info.name}.{result.ext}"), "wb") as handle:
                    handle.write(result.data)
        except Exception as exc:  # noqa: BLE001 - 自检需要收集所有失败
            failures.append((info.name, f"{type(exc).__name__}: {exc}"))
            traceback.print_exc()
        elapsed = int((time.time() - started) * 1000)
        durations.append(elapsed)
        if elapsed > 1500:
            slow.append((info.name, elapsed))

    passed = total - len(failures)
    print("")
    print(f"[结果] 通过 {passed} / {total}")
    print(f"[结果] 产物总体积 {total_bytes / 1024 / 1024:.2f} MB")
    if durations:
        print(
            f"[结果] 单模板耗时 最小 {min(durations)} ms / 中位 "
            f"{sorted(durations)[len(durations) // 2]} ms / 最大 {max(durations)} ms"
        )
    if slow:
        print(f"[警告] 耗时超过 1500 ms 的模板 {len(slow)} 个：")
        for name, elapsed in slow:
            print(f"  - {name}: {elapsed} ms")
    if failures:
        print(f"[失败] 共 {len(failures)} 个模板渲染失败：")
        for name, message in failures:
            print(f"  - {name}: {message}")
        return 1
    print("[完成] 全部模板渲染通过")
    return 0


def main() -> int:
    """命令行入口。

    Returns:
        进程退出码。
    """
    parser = argparse.ArgumentParser(description="Petpet 全量模板离线自检")
    parser.add_argument("--data-dir", default=DEFAULT_DATA_DIR, help="模板目录")
    parser.add_argument(
        "--out",
        default=os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "tests",
            "out_all",
        ),
        help="产物输出目录",
    )
    parser.add_argument("--save", action="store_true", help="把渲染结果写入磁盘")
    args = parser.parse_args()
    return run(args.data_dir, args.out, args.save)


if __name__ == "__main__":
    sys.exit(main())
