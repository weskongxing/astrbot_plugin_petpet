"""旧格式模板渲染引擎模块。

根据 TemplateV4 定义与头像输入字典，逐帧合成头像、背景帧与文本。
严格遵守 docs/ref/ 下的渲染规范与坐标计算契约。
"""

import functools
import os
from dataclasses import replace
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .imageutil import (
    apply_alpha,
    apply_styles,
    crop_percent,
    crop_pixel,
    ellipse_mask,
    encode_gif,
    encode_png,
    fit_image,
    paste_rotated,
    warp_quad,
)
from .text import resolve_text
from .template_v4 import evaluate_dimension, resolve_avatar_frames
from .types import AvatarSlotV4, RenderResult, TemplateV4, TextSlotV4

__all__ = ["render_v4"]

_FONTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "xmmt.dituon.petpet",
    "fonts",
)


def _parse_color(color_str: str) -> Tuple[int, int, int, int]:
    """解析 #rrggbb 或 #rrggbbaa 格式的十六进制颜色字符串。

    Args:
        color_str: 颜色字符串。

    Returns:
        RGBA 4 元组，范围 0-255。
    """
    s = color_str.strip().lstrip("#")
    if s.lower() == "transparent":
        return (0, 0, 0, 0)
    try:
        if len(s) == 6:
            r = int(s[0:2], 16)
            g = int(s[2:4], 16)
            b = int(s[4:6], 16)
            return (r, g, b, 255)
        if len(s) == 8:
            r = int(s[0:2], 16)
            g = int(s[2:4], 16)
            b = int(s[4:6], 16)
            a = int(s[6:8], 16)
            return (r, g, b, a)
    except Exception:
        pass
    return (0, 0, 0, 255)


@functools.lru_cache(maxsize=128)
def _load_font_cached(font_name: Optional[str], size: int, is_bold: bool) -> ImageFont.ImageFont:
    """加载并缓存字体对象。

    Args:
        font_name: 字体族名称。
        size: 字号大小。
        is_bold: 是否为加粗样式。

    Returns:
        Pillow 字体对象。
    """
    effective_size = max(8, int(size))

    # 尝试在 fonts 目录中查找可用字体
    candidate_path: Optional[str] = None
    if os.path.isdir(_FONTS_DIR):
        files = os.listdir(_FONTS_DIR)
        # 1. 尝试按名称匹配
        if font_name:
            norm_name = font_name.lower().replace("-", "").replace(" ", "")
            for f in files:
                f_norm = f.lower().replace("-", "").replace(" ", "")
                if norm_name in f_norm:
                    candidate_path = os.path.join(_FONTS_DIR, f)
                    if is_bold and "bold" in f.lower():
                        break

        # 2. 若未匹配或未指定，首选 MiSans-Bold.ttf
        if not candidate_path:
            for preferred in ("MiSans-Bold.ttf", "Aller-Bold.ttf", "Handel-Gothic.ttf"):
                p = os.path.join(_FONTS_DIR, preferred)
                if os.path.isfile(p):
                    candidate_path = p
                    break

    if candidate_path and os.path.isfile(candidate_path):
        try:
            return ImageFont.truetype(candidate_path, effective_size)
        except Exception:
            pass

    # 3. 回退默认字体
    try:
        return ImageFont.load_default()
    except Exception:
        return ImageFont.load_default()


def _draw_avatar_slot(
    canvas: Image.Image,
    slot: AvatarSlotV4,
    images: Dict[str, Image.Image],
    frame_index: int,
    total_frames: int,
    element_cache: Optional[Dict[Any, Image.Image]] = None,
) -> None:
    """在指定帧上绘制单个 AvatarSlotV4 头像元素。

    Args:
        canvas: 帧画布（RGBA 模式）。
        slot: 头像槽位配置。
        images: 输入头像字典。
        frame_index: 当前帧索引。
        total_frames: 动图总帧数。
        element_cache: 单次渲染内的元素图像缓存，避免逐帧重复缩放。
    """
    # 获取头像源图
    src = images.get(slot.key)
    if src is None:
        return

    # 获取当前帧坐标
    if not slot.frames:
        return
    coord = slot.frames[frame_index % len(slot.frames)]
    if coord is None:
        return

    source_key = (slot.index, "source")
    prepared = element_cache.get(source_key) if element_cache is not None else None
    if prepared is None:
        prepared = src.convert("RGBA")
        if slot.crop and slot.crop_type == "PERCENT":
            prepared = crop_percent(prepared, slot.crop, src.width, src.height)
        elif slot.crop and slot.crop_type == "PIXEL":
            prepared = crop_pixel(prepared, slot.crop)
        if slot.style:
            prepared = apply_styles(prepared, slot.style)
        if element_cache is not None:
            element_cache[source_key] = prepared
    src = prepared

    rw, rh = src.size
    if rw <= 0 or rh <= 0:
        return

    # 分支 A: ZOOM 坐标模式
    if slot.pos_type != "DEFORM":
        x, y, w, h = coord[0], coord[1], coord[2], coord[3]
        if int(w) == 0 and int(h) == 0:
            return
        if int(w) == 0:
            w = round(h * rw / rh)
        elif int(h) == 0:
            h = round(w * rh / rw)

        target_w = int(round(w))
        target_h = int(round(h))
        if target_w <= 0 or target_h <= 0:
            return

        cache_key = (slot.index, target_w, target_h)
        elem_img = None
        if element_cache is not None:
            elem_img = element_cache.get(cache_key)
        if elem_img is None:
            elem_img = fit_image(src, target_w, target_h, slot.fit)

            # 50% 椭圆圆角
            if slot.round:
                mask = ellipse_mask(elem_img.size)
                r, g, b, a = elem_img.split()
                elem_img.putalpha(ImageChops.multiply(a, mask))

            # 不透明度
            if slot.opacity < 1.0:
                elem_img = apply_alpha(elem_img, slot.opacity)

            if element_cache is not None:
                element_cache[cache_key] = elem_img

        # 旋转角度
        if slot.rotate:
            cur_angle = 360.0 * frame_index / (total_frames + 1)
        else:
            cur_angle = float(slot.angle)

        paste_rotated(canvas, elem_img, (int(round(x)), int(round(y))), cur_angle, slot.origin)
        return

    # 分支 B: DEFORM 5 点坐标模式
    src = src.copy()
    pts = [tuple(p) for p in coord[:4]]
    anchor = coord[4]

    # 变形前若 round=true 先对源图做内切椭圆遮罩
    if slot.round:
        mask = ellipse_mask((rw, rh))
        r, g, b, a = src.split()
        src.putalpha(ImageChops.multiply(a, mask))

    if slot.opacity < 1.0:
        src = apply_alpha(src, slot.opacity)

    min_x = min(p[0] for p in pts)
    min_y = min(p[1] for p in pts)

    warped = warp_quad(src, pts)

    dest_x = int(round(anchor[0] + min_x))
    dest_y = int(round(anchor[1] + min_y))

    if slot.rotate:
        cur_angle = 360.0 * frame_index / (total_frames + 1)
    else:
        cur_angle = float(slot.angle)

    if abs(cur_angle % 360.0) > 1e-5:
        paste_rotated(canvas, warped, (dest_x, dest_y), cur_angle, slot.origin)
    else:
        canvas.alpha_composite(warped, (dest_x, dest_y))


def _layout_text(slot: TextSlotV4, text_context: Optional[Dict[str, str]], max_w: float | None):
    text = resolve_text(slot.text, text_context or {}, legacy=True, greedy=slot.greedy)
    is_bold = "BOLD" in slot.style
    size = max(8, slot.size)
    font = _load_font_cached(slot.font, size, is_bold)
    wrap = (slot.wrap or "").upper()
    lines = text.splitlines() or [""]
    if wrap == "ZOOM" and max_w and max_w > 0:
        width = max(font.getlength(line) for line in lines)
        if width > max_w:
            size = max(8, int(size * max_w / width))
            font = _load_font_cached(slot.font, size, is_bold)
    if wrap == "BREAK" and max_w and max_w > 0:
        wrapped = []
        for line in lines:
            current = ""
            for character in line:
                if current and font.getlength(current + character) > max_w:
                    wrapped.append(current)
                    current = ""
                current += character
            wrapped.append(current)
        lines = wrapped
    return lines, font, int(size * 1.2)


def _text_position(slot: TextSlotV4) -> tuple[str, str]:
    if not slot.position:
        return "LEFT", "TOP"
    horizontal, _, vertical = slot.position.partition(" ")
    return horizontal.upper(), vertical.upper()


def _draw_text_slot(
    canvas: Image.Image,
    slot: TextSlotV4,
    frame_index: int,
    canvas_w: int,
    canvas_h: int,
    text_context: Optional[Dict[str, str]] = None,
) -> None:
    """在指定帧上绘制单个 TextSlotV4 文本元素。

    任何文本渲染异常均会被捕获并忽略，防止阻塞整体流程。

    Args:
        canvas: 帧画布（RGBA 模式）。
        slot: 文本槽位配置。
        frame_index: 当前帧索引。
        canvas_w: 画布宽度。
        canvas_h: 画布高度。
    """
    try:
        if not slot.frames:
            return
        coord = slot.frames[frame_index % len(slot.frames)]
        if coord is None:
            return

        x = float(coord[0])
        y = float(coord[1])
        max_w = float(coord[2]) if len(coord) > 2 and coord[2] is not None else None

        lines, font, line_height = _layout_text(slot, text_context, max_w)

        draw = ImageDraw.Draw(canvas)
        fill_color = _parse_color(slot.color)
        stroke_color = _parse_color(slot.stroke_color) if slot.stroke_color else None
        stroke_size = slot.stroke_size if stroke_color else 0

        align_mode = (slot.align or "LEFT").upper()
        horizontal, vertical = _text_position(slot)
        if horizontal == "CENTER":
            x += canvas_w / 2
        elif horizontal == "RIGHT":
            x += canvas_w
        if vertical == "CENTER":
            y += (canvas_h - line_height * len(lines)) / 2
        elif vertical == "BOTTOM":
            y += canvas_h - line_height * len(lines)

        for line_idx, line in enumerate(lines):
            line_bbox = font.getbbox(line)
            lw = line_bbox[2] - line_bbox[0]

            if horizontal == "CENTER":
                draw_x = x - lw / 2 - line_bbox[0]
            elif horizontal == "RIGHT":
                draw_x = x - lw - line_bbox[0]
            elif align_mode == "CENTER":
                if max_w and max_w > 0:
                    draw_x = x + (max_w - lw) / 2.0
                else:
                    draw_x = x - lw / 2.0
            elif align_mode == "RIGHT":
                if max_w and max_w > 0:
                    draw_x = x + max_w - lw
                else:
                    draw_x = x - lw
            else:
                draw_x = x

            draw_y = y + line_idx * line_height

            draw.text(
                (int(round(draw_x)), int(round(draw_y))),
                line,
                font=font,
                fill=fill_color,
                stroke_width=stroke_size,
                stroke_fill=stroke_color,
            )
    except Exception:
        # 异常跳过文本，保证渲染主流程继续
        pass


def _canvas_dimensions(
    template: TemplateV4, images: Dict[str, Image.Image], text_context: Optional[Dict[str, str]],
) -> Tuple[int, int]:
    base = (template.canvas_width or 300, template.canvas_height or 300)
    if template.background_size is None:
        return base

    sizes = {}
    slots = sorted(template.avatars, key=lambda slot: slot.avatar_on_top)
    for index, slot in enumerate(slots):
        image = images.get(slot.key)
        if image is None:
            continue
        widths, heights = [0.0], [0.0]
        for coord in resolve_avatar_frames(slot, image, base):
            if coord is None:
                continue
            if slot.pos_type == "DEFORM":
                xs, ys = zip(*coord[:4])
                width, height = max(xs) - min(xs), max(ys) - min(ys)
            else:
                width, height = coord[2:4]
                if not width:
                    width = height * image.width / image.height
                if not height:
                    height = width * image.height / image.width
            widths.append(width)
            heights.append(height)
        sizes[f"avatar{index}Width"] = max(widths)
        sizes[f"avatar{index}Height"] = max(heights)

    for index, slot in enumerate(template.texts):
        coord = next((frame for frame in slot.frames if frame is not None), [])
        max_w = coord[2] if len(coord) > 2 else None
        lines, font, line_height = _layout_text(slot, text_context, max_w)
        sizes[f"text{index}Width"] = max(font.getlength(line) for line in lines)
        sizes[f"text{index}Height"] = line_height * len(lines)

    dimensions = tuple(max(1, round(evaluate_dimension(value, sizes))) for value in template.background_size)
    return dimensions


def render_v4(
    template: TemplateV4,
    images: Dict[str, Image.Image],
    text_context: Optional[Dict[str, str]] = None,
) -> RenderResult:
    """渲染旧格式模板。

    绘制顺序：
    1. avatar_on_top == False 的底层头像；
    2. 背景帧；
    3. avatar_on_top == True 的顶层头像；
    4. 文本元素。

    Args:
        template: 已解析的 TemplateV4 对象。
        images: 请求上下文提供的头像字典，键为 "from" / "to" / "group" / "bot" / "random"，
            值为 PIL RGBA 图像。

    Returns:
        渲染产物 RenderResult。
    """
    canvas_w, canvas_h = _canvas_dimensions(template, images, text_context)
    color = _parse_color(template.background_color)
    avatars = [
        replace(slot, frames=resolve_avatar_frames(slot, images[slot.key], (canvas_w, canvas_h)))
        for slot in template.avatars if slot.key in images
    ]
    element_cache: Dict[Any, Image.Image] = {}
    is_image_type = template.type == "IMG"

    # 确定总帧数：若是单图类型只需渲染第 0 帧
    if is_image_type:
        total_frames = 1
    else:
        total_frames = max(1, template.frame_count)
    if canvas_w * canvas_h > 16_000_000 or canvas_w * canvas_h * total_frames > 64_000_000:
        raise ValueError("旧模板渲染画布超过像素预算")

    # 逐帧合成
    rendered_frames: List[Image.Image] = []
    for i in range(total_frames):
        frame_canvas = Image.new("RGBA", (canvas_w, canvas_h), color)

        # 1. 绘制底层头像
        for slot in avatars:
            if not slot.avatar_on_top:
                _draw_avatar_slot(
                    frame_canvas,
                    slot,
                    images,
                    i,
                    total_frames,
                    element_cache,
                )

        # 2. 绘制背景帧
        if template.frames and i < len(template.frames):
            frame_canvas.alpha_composite(template.frames[i])

        # 3. 绘制顶层头像
        for slot in avatars:
            if slot.avatar_on_top:
                _draw_avatar_slot(
                    frame_canvas,
                    slot,
                    images,
                    i,
                    total_frames,
                    element_cache,
                )

        # 4. 绘制文本
        for text_slot in template.texts:
            _draw_text_slot(
                frame_canvas, text_slot, i, canvas_w, canvas_h, text_context
            )

        rendered_frames.append(frame_canvas)

    # 处理倒放
    if template.reverse and len(rendered_frames) > 1:
        rendered_frames.reverse()

    # 编码输出
    if is_image_type:
        png_data = encode_png(rendered_frames[0])
        return RenderResult(
            data=png_data,
            ext="png",
            width=canvas_w,
            height=canvas_h,
            frames=1,
        )

    gif_data = encode_gif(rendered_frames, duration_ms=template.delay, loop=0)
    return RenderResult(
        data=gif_data,
        ext="gif",
        width=canvas_w,
        height=canvas_h,
        frames=len(rendered_frames),
    )
