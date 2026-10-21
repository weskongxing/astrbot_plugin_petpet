"""演示图生成脚本。

生成一套代表性的模板渲染演示图片，供文档与 README 展示使用。
包含合成头像素材生成、多模板离线渲染、文件有效性校验及文档生成。
"""

import importlib
import os
import sys
import types
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageSequence

# 确保项目根目录在导入路径中
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from petpet.registry import Registry, TemplateInfo  # noqa: E402
from petpet.render_v1 import render_v1  # noqa: E402
from petpet.render_v4 import render_v4  # noqa: E402
from petpet.template_v1 import load_template_v1  # noqa: E402
from petpet.template_v4 import load_template_v4  # noqa: E402

DATA_DIR = os.path.join(PROJECT_ROOT, "data", "xmmt.dituon.petpet")
AVATAR_PATH = os.path.join(PROJECT_ROOT, "tools", "_demo_avatar.png")
DEMO_DIR = os.path.join(PROJECT_ROOT, "docs", "demo")
README_PATH = os.path.join(DEMO_DIR, "README.md")

# 挑选的 6 个代表性模板（5 个 GIF 动图，1 个 PNG 静态图）
SELECTED_TEMPLATES: List[str] = [
    "hammer",
    "kiss",
    "pat",
    "rub",
    "symmetry",
    "throw",
]


def ensure_demo_avatar(output_path: str, size: int = 512) -> Image.Image:
    """生成或加载高质量几何人脸合成头像。

    使用纯 Pillow 矢量绘制，带平滑渐变背景、立体耳朵、大眼睛与微笑表情，
    保证缩放至模板各尺寸后依然清晰锐利。

    Args:
        output_path: 头像文件保存路径。
        size: 头像画布边长（像素）。

    Returns:
        RGBA 模式的 Pillow 图像对象。
    """
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # 1. 垂直平滑渐变背景
    for y in range(size):
        ratio = y / float(size)
        red = int(70 + (140 - 70) * ratio)
        green = int(130 + (80 - 130) * ratio)
        blue = int(240 + (255 - 240) * ratio)
        draw.line([(0, y), (size, y)], fill=(red, green, blue, 255))

    # 2. 顶部双耳
    ear_fill = (255, 235, 205, 255)
    ear_outline = (220, 180, 140, 255)
    inner_ear = (255, 182, 193, 255)
    # 左耳
    draw.ellipse((80, 70, 190, 180), fill=ear_fill, outline=ear_outline, width=6)
    draw.ellipse((105, 95, 165, 155), fill=inner_ear)
    # 右耳
    draw.ellipse((322, 70, 432, 180), fill=ear_fill, outline=ear_outline, width=6)
    draw.ellipse((347, 95, 407, 155), fill=inner_ear)

    # 3. 脸部轮廓
    draw.ellipse(
        (64, 110, 448, 450),
        fill=(255, 245, 230, 255),
        outline=(210, 170, 130, 255),
        width=8,
    )

    # 4. 左右脸颊腮红
    blush_color = (255, 170, 170, 220)
    draw.ellipse((95, 270, 165, 315), fill=blush_color)
    draw.ellipse((347, 270, 417, 315), fill=blush_color)

    # 5. 双眼与双层高光
    eye_color = (35, 35, 45, 255)
    # 左眼
    draw.ellipse((150, 210, 210, 275), fill=eye_color)
    draw.ellipse((162, 218, 182, 238), fill=(255, 255, 255, 255))
    draw.ellipse((188, 246, 198, 256), fill=(255, 255, 255, 255))
    # 右眼
    draw.ellipse((302, 210, 362, 275), fill=eye_color)
    draw.ellipse((314, 218, 334, 238), fill=(255, 255, 255, 255))
    draw.ellipse((340, 246, 350, 256), fill=(255, 255, 255, 255))

    # 6. 三角小鼻与微笑唇线
    draw.polygon([(256, 270), (248, 280), (264, 280)], fill=(230, 120, 120, 255))
    draw.arc((220, 285, 256, 320), start=0, end=180, fill=(70, 40, 30, 255), width=6)
    draw.arc((256, 285, 292, 320), start=0, end=180, fill=(70, 40, 30, 255), width=6)

    # 7. 额头标志性徽章圆环
    draw.ellipse((240, 145, 272, 177), fill=(255, 165, 0, 255))
    draw.ellipse((248, 153, 264, 169), fill=(255, 255, 255, 255))

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    image.save(output_path, format="PNG")
    return image


def load_main_template_names() -> Dict[str, str]:
    """从 main.py 获取模板目录名到中文指令名的映射表。

    在未安装完整 AstrBot 运行时的情况下，安全垫片模拟 AstrBot 核心 API，
    直接执行 main.py 中权威的 _plan_template_names 分配逻辑。

    Returns:
        字典：模板目录名 -> 中文指令名。
    """
    if "astrbot" not in sys.modules:
        mock_astrbot = types.ModuleType("astrbot")
        mock_api = types.ModuleType("astrbot.api")
        mock_api.logger = types.SimpleNamespace(
            info=lambda *a, **k: None,
            error=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            debug=lambda *a, **k: None,
        )
        mock_event = types.ModuleType("astrbot.api.event")
        mock_event.AstrMessageEvent = object
        mock_event.filter = types.SimpleNamespace(command=lambda *a, **k: lambda f: f)
        mock_star = types.ModuleType("astrbot.api.star")
        mock_star.Context = object
        mock_star.Star = object
        mock_star.StarTools = object
        mock_star.register = lambda *a, **k: lambda f: f
        mock_comp = types.ModuleType("astrbot.api.message_components")

        mock_api.event = mock_event
        mock_api.star = mock_star
        mock_api.message_components = mock_comp
        mock_astrbot.api = mock_api

        sys.modules["astrbot"] = mock_astrbot
        sys.modules["astrbot.api"] = mock_api
        sys.modules["astrbot.api.event"] = mock_event
        sys.modules["astrbot.api.star"] = mock_star
        sys.modules["astrbot.api.message_components"] = mock_comp

    parent_dir = os.path.dirname(PROJECT_ROOT)
    pkg_name = os.path.basename(PROJECT_ROOT)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

    main_module = importlib.import_module(f"{pkg_name}.main")
    return getattr(main_module, "_TEMPLATE_NAMES", {})


def render_template_to_bytes(
    info: TemplateInfo,
    avatar: Image.Image,
) -> Tuple[bytes, str, int, int, int]:
    """渲染指定模板并返回其字节流与规格信息。

    Args:
        info: 模板索引信息实体。
        avatar: 输入的测试头像对象。

    Returns:
        五元组：(图片字节流, 扩展名, 宽度, 高度, 帧数)。
    """
    images: Dict[str, Any] = {
        "to": avatar,
        "from": avatar,
        "random": avatar,
    }
    text_context = {
        "to": "测试对象",
        "from": "测试发起人",
        "group": "测试群",
        "bot": "测试机娘",
    }

    if info.format == "v1":
        template = load_template_v1(info.path, info.name)
        result = render_v1(template, images, text_context)
    else:
        template = load_template_v4(info.path, info.name)
        result = render_v4(template, images, text_context)

    if not result or not result.data:
        raise RuntimeError(f"模板 {info.name} 渲染产物为空")

    return result.data, result.ext.lower(), result.width, result.height, result.frames


def verify_generated_file(filepath: str, expected_ext: str) -> Tuple[str, Tuple[int, int], int, int]:
    """使用 Pillow 打开并校验生成的文件。

    Args:
        filepath: 目标文件路径。
        expected_ext: 期望的扩展名（gif 或 png）。

    Returns:
        四元组：(格式名称, 尺寸元组, 帧数, 字节数)。
    """
    if not os.path.isfile(filepath):
        raise FileNotFoundError(f"文件不存在: {filepath}")

    byte_size = os.path.getsize(filepath)
    if byte_size <= 1024:
        raise ValueError(f"文件大小异常（小于等于 1KB）: {filepath} ({byte_size} 字节)")

    with Image.open(filepath) as opened:
        fmt = (opened.format or "").upper()
        size = opened.size
        # 统计帧数
        frames = sum(1 for _ in ImageSequence.Iterator(opened))

    if expected_ext == "gif" and fmt != "GIF":
        raise ValueError(f"文件格式不符，期望 GIF 但得到 {fmt}: {filepath}")
    if expected_ext == "png" and fmt != "PNG":
        raise ValueError(f"文件格式不符，期望 PNG 但得到 {fmt}: {filepath}")

    return fmt, size, frames, byte_size


def generate_readme_table(records: List[Dict[str, Any]], readme_path: str) -> None:
    """生成 docs/demo/README.md 纯文本说明表格。

    Args:
        records: 各演示图的规格记录列表。
        readme_path: 输出 README.md 的绝对路径。
    """
    lines: List[str] = [
        "# Petpet 演示图一览",
        "",
        "本目录存放由 `tools/make_demo_images.py` 离线自动渲染生成的代表性模板效果演示图。",
        "所有演示图均使用本地纯矢量绘制的合成测试头像生成，不依赖任何外部网络资源。",
        "",
        "| 文件名 | 对应模板目录名 | 对应中文指令名 | 输出格式 | 尺寸 | 帧数 | 字节数 |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
    ]

    for item in records:
        line = (
            f"| `{item['filename']}` | `{item['template_name']}` | "
            f"{item['command_name']} | {item['format']} | "
            f"{item['size'][0]}x{item['size'][1]} | {item['frames']} | "
            f"{item['bytes']} |"
        )
        lines.append(line)

    lines.append("")

    with open(readme_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


def main() -> int:
    """主程序入口。

    Returns:
        退出状态码，0 表示全部成功。
    """
    print("[信息] 开始执行演示图生成流程")

    # 1. 生成并准备合成头像
    print(f"[信息] 准备合成头像素材: {AVATAR_PATH}")
    avatar = ensure_demo_avatar(AVATAR_PATH, size=512)
    print(f"[成功] 合成头像就绪，文件大小: {os.path.getsize(AVATAR_PATH)} 字节")

    # 2. 加载模板注册表与指令名映射
    registry = Registry(DATA_DIR)
    template_count = registry.load()
    print(f"[信息] 扫描到可用模板 {template_count} 个")

    template_names_map = load_main_template_names()
    print(f"[信息] 已加载中文指令名映射，覆盖 {len(template_names_map)} 个模板")

    os.makedirs(DEMO_DIR, exist_ok=True)

    records: List[Dict[str, Any]] = []

    # 3. 逐个渲染演示图
    for tpl_name in SELECTED_TEMPLATES:
        info = next((item for item in registry.all() if item.name == tpl_name), None)
        if not info:
            print(f"[失败] 模板未在注册表中找到: {tpl_name}")
            return 1

        cmd_name = template_names_map.get(tpl_name, tpl_name)
        print(f"[渲染] 正在渲染模板: {tpl_name} (中文指令: {cmd_name}, 格式版本: {info.format})")

        data, ext, width, height, frames = render_template_to_bytes(info, avatar)
        filename = f"{tpl_name}.{ext}"
        filepath = os.path.join(DEMO_DIR, filename)

        with open(filepath, "wb") as handle:
            handle.write(data)

        # 4. 校验生成产物
        fmt, size, verified_frames, byte_size = verify_generated_file(filepath, ext)
        print(
            f"[校验通过] 文件: {filename} | 格式: {fmt} | 尺寸: {size[0]}x{size[1]} | "
            f"帧数: {verified_frames} | 字节数: {byte_size}"
        )

        records.append(
            {
                "filename": filename,
                "template_name": tpl_name,
                "command_name": cmd_name,
                "format": fmt,
                "size": size,
                "frames": verified_frames,
                "bytes": byte_size,
            }
        )

    # 5. 生成文档表格
    generate_readme_table(records, README_PATH)
    print(f"[成功] 已生成说明文档: {README_PATH}")

    # 6. 统计产物分类
    gif_count = sum(1 for item in records if item["format"] == "GIF")
    png_count = sum(1 for item in records if item["format"] == "PNG")
    print(f"[完成] 全部 6 个演示图生成完毕 (GIF: {gif_count} 个, PNG: {png_count} 个)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
