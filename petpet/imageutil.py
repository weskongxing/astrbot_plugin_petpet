"""图像处理与变换工具模块。

提供逐帧背景图加载、图像适配、椭圆遮罩、透明度处理、风格滤镜、裁剪、
透视变换、旋转贴图及动图与静态图编码等功能。
严格遵守纯 Pillow + numpy + 标准库实现，禁止使用第三方计算机视觉库。
"""

import io
import math
import os
import re
from typing import List, Tuple

import numpy as np
from PIL import Image, ImageChops, ImageDraw

__all__ = [
    "load_frames",
    "fit_image",
    "ellipse_mask",
    "apply_alpha",
    "apply_styles",
    "crop_percent",
    "crop_pixel",
    "warp_quad",
    "paste_rotated",
    "encode_gif",
    "encode_png",
]

_FRAME_RE = re.compile(r"^(\d+)\.(png|jpg|jpeg|webp)$", re.IGNORECASE)


def load_frames(template_dir: str) -> List[Image.Image]:
    """按数字升序读取模板目录内的帧图，统一转换为 RGBA 模式。

    支持 png/jpg/jpeg/webp。若目录内没有数字命名的帧图，返回空列表。

    Args:
        template_dir: 模板目录绝对路径或相对路径。

    Returns:
        按帧序号升序排列的 RGBA 图像列表。
    """
    if not os.path.isdir(template_dir):
        return []

    indexed_files = []
    for filename in os.listdir(template_dir):
        match = _FRAME_RE.match(filename)
        if match:
            index = int(match.group(1))
            indexed_files.append((index, filename))

    indexed_files.sort(key=lambda item: item[0])

    frames: List[Image.Image] = []
    for _, filename in indexed_files:
        full_path = os.path.join(template_dir, filename)
        with Image.open(full_path) as img:
            frames.append(img.convert("RGBA"))
    return frames


def fit_image(img: Image.Image, w: int, h: int, fit: str = "FILL") -> Image.Image:
    """把图像适配到目标尺寸画布。

    Args:
        img: 输入图像。
        w: 目标宽度，必须 >= 1。
        h: 目标高度，必须 >= 1。
        fit: 适配模式：
            "FILL"    拉伸铺满（默认）；
            "COVER"   等比放大铺满后居中裁剪；
            "CONTAIN" 等比缩小完整放入，居中，四周透明；
            未知项按 FILL 处理。

    Returns:
        尺寸恰为 w x h 的 RGBA 图像。
    """
    target_w = max(1, int(round(w)))
    target_h = max(1, int(round(h)))
    src = img.convert("RGBA")
    rw, rh = src.size

    fit_mode = (fit or "FILL").upper()

    if fit_mode == "COVER":
        if rw * target_h < target_w * rh:
            sw = rw
            sh = max(1, int(round(target_h * rw / target_w)))
            sx = 0
            sy = max(0, (rh - sh) // 2)
        else:
            sh = rh
            sw = max(1, int(round(target_w * rh / target_h)))
            sx = max(0, (rw - sw) // 2)
            sy = 0
        cropped = src.crop((sx, sy, sx + sw, sy + sh))
        return cropped.resize((target_w, target_h), Image.Resampling.BICUBIC)

    if fit_mode == "CONTAIN":
        scale = min(target_w / rw, target_h / rh)
        dw = max(1, int(round(rw * scale)))
        dh = max(1, int(round(rh * scale)))
        scaled = src.resize((dw, dh), Image.Resampling.BICUBIC)
        canvas = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
        dx = (target_w - dw) // 2
        dy = (target_h - dh) // 2
        canvas.alpha_composite(scaled, (dx, dy))
        return canvas

    # 默认与未知情况：FILL 拉伸铺满
    return src.resize((target_w, target_h), Image.Resampling.BICUBIC)


def ellipse_mask(size: Tuple[int, int], antialias: bool = True) -> Image.Image:
    """返回指定尺寸的 8 位内切椭圆遮罩。

    Args:
        size: 遮罩尺寸 (宽, 高)。
        antialias: 是否开启超采样抗锯齿。

    Returns:
        模式为 'L' 的遮罩图像，椭圆内部为 255，外部为 0。
    """
    w = max(1, int(round(size[0])))
    h = max(1, int(round(size[1])))

    if antialias:
        scale = 2
        big_mask = Image.new("L", (w * scale, h * scale), 0)
        draw = ImageDraw.Draw(big_mask)
        draw.ellipse((0, 0, w * scale - 1, h * scale - 1), fill=255)
        return big_mask.resize((w, h), Image.Resampling.BILINEAR)

    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, w - 1, h - 1), fill=255)
    return mask


def apply_alpha(img: Image.Image, opacity: float) -> Image.Image:
    """整体应用不透明度系数。

    Args:
        img: 输入图像。
        opacity: 不透明度，范围 0.0 到 1.0。

    Returns:
        应用不透明度后的新图像，不修改原图。
    """
    clamped_opacity = max(0.0, min(1.0, float(opacity)))
    src = img.convert("RGBA")
    if clamped_opacity >= 1.0:
        return src.copy()

    arr = np.array(src, copy=True)
    arr[..., 3] = np.clip(arr[..., 3].astype(np.float32) * clamped_opacity, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def apply_styles(img: Image.Image, styles: List[str]) -> Image.Image:
    """依次应用风格滤镜。

    Args:
        img: 输入图像。
        styles: 滤镜名称列表，包括 MIRROR / FLIP / GRAY / BINARIZATION。

    Returns:
        应用滤镜后的新 RGBA 图像。
    """
    res = img.convert("RGBA")
    for s in styles:
        mode = s.upper()
        if mode == "MIRROR":
            res = res.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        elif mode == "FLIP":
            res = res.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        elif mode == "GRAY":
            r, g, b, a = res.split()
            gray = res.convert("L").convert("RGBA")
            gray.putalpha(a)
            res = gray
        elif mode == "BINARIZATION":
            r, g, b, a = res.split()
            gray = res.convert("L")
            binary = gray.point(lambda p: 255 if p >= 128 else 0).convert("RGBA")
            binary.putalpha(a)
            res = binary
    return res


def crop_percent(img: Image.Image, box: Tuple[float, float, float, float],
                 canvas_w: int, canvas_h: int) -> Image.Image:
    """按画布尺寸的百分比裁剪图像。

    box 对应 (x1%, y1%, x2%, y2%)，取值 0 到 100。
    坐标会转换为画布像素后在图像边界内钳制，最小尺寸保证为 1x1。

    Args:
        img: 源图像。
        box: 百分比元组 (x1, y1, x2, y2)。
        canvas_w: 画布宽度。
        canvas_h: 画布高度。

    Returns:
        裁剪后的图像。
    """
    x1, y1, x2, y2 = box
    tx1 = int(round(x1 * canvas_w / 100.0))
    ty1 = int(round(y1 * canvas_h / 100.0))
    tx2 = int(round(x2 * canvas_w / 100.0))
    ty2 = int(round(y2 * canvas_h / 100.0))

    iw, ih = img.size
    left = max(0, min(tx1, iw - 1))
    top = max(0, min(ty1, ih - 1))
    right = max(left + 1, min(tx2, iw))
    bottom = max(top + 1, min(ty2, ih))
    return img.crop((left, top, right, bottom))


def crop_pixel(img: Image.Image, box: Tuple[float, float, float, float]) -> Image.Image:
    """按绝对像素裁剪图像。

    Args:
        img: 源图像。
        box: 像素元组 (x1, y1, x2, y2)。

    Returns:
        裁剪后的图像，最小尺寸为 1x1。
    """
    x1, y1, x2, y2 = box
    iw, ih = img.size
    left = max(0, min(int(round(x1)), iw - 1))
    top = max(0, min(int(round(y1)), ih - 1))
    right = max(left + 1, min(int(round(x2)), iw))
    bottom = max(top + 1, min(int(round(y2)), ih))
    return img.crop((left, top, right, bottom))


def warp_quad(src: Image.Image, quad: List[Tuple[float, float]]) -> Image.Image:
    """把源图的四个角透视映射到 quad 指定的 4 个目标坐标点。

    四角对应顺序：
    p0=左上(0, 0), p1=左下(0, h), p2=右下(w, h), p3=右上(w, 0)。
    输出尺寸为 quad 的最小外接包围盒尺寸，包围盒外的多边形区域透明。

    Args:
        src: 源 RGBA 图像。
        quad: 4 个二维坐标点列表 [(x0,y0), (x1,y1), (x2,y2), (x3,y3)]。

    Returns:
        透视变形后的 RGBA 图像。
    """
    src_rgba = src.convert("RGBA")
    sw, sh = src_rgba.size

    min_x = min(p[0] for p in quad)
    min_y = min(p[1] for p in quad)
    max_x = max(p[0] for p in quad)
    max_y = max(p[1] for p in quad)

    bw = max(1, int(math.ceil(max_x - min_x)))
    bh = max(1, int(math.ceil(max_y - min_y)))

    rel_quad = [(p[0] - min_x, p[1] - min_y) for p in quad]
    dest_pts = rel_quad
    src_pts = [(0.0, 0.0), (0.0, float(sh)), (float(sw), float(sh)), (float(sw), 0.0)]

    # 构造单应矩阵线性方程组求解从目标空间回测源空间的透视变换参数
    # xs = (a*xd + b*yd + c) / (g*xd + h*yd + 1)
    # ys = (d*xd + e*yd + f) / (g*xd + h*yd + 1)
    matrix_a = np.zeros((8, 8), dtype=np.float64)
    vector_b = np.zeros(8, dtype=np.float64)
    for i in range(4):
        xd, yd = dest_pts[i]
        xs, ys = src_pts[i]
        matrix_a[2 * i, 0] = xd
        matrix_a[2 * i, 1] = yd
        matrix_a[2 * i, 2] = 1.0
        matrix_a[2 * i, 6] = -xd * xs
        matrix_a[2 * i, 7] = -yd * xs
        vector_b[2 * i] = xs

        matrix_a[2 * i + 1, 3] = xd
        matrix_a[2 * i + 1, 4] = yd
        matrix_a[2 * i + 1, 5] = 1.0
        matrix_a[2 * i + 1, 6] = -xd * ys
        matrix_a[2 * i + 1, 7] = -yd * ys
        vector_b[2 * i + 1] = ys

    try:
        sol = np.linalg.lstsq(matrix_a, vector_b, rcond=None)[0]
        params = tuple(float(x) for x in sol)
        warped = src_rgba.transform((bw, bh), Image.Transform.PERSPECTIVE, params, Image.Resampling.BICUBIC)
    except Exception:
        # 若单应求解奇异或失败，返回透明图像
        return Image.new("RGBA", (bw, bh), (0, 0, 0, 0))

    # 使用多边形遮罩去除包围盒内、四边形外的溢出像素
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).polygon(rel_quad, fill=255)
    r, g, b, a = warped.split()
    warped.putalpha(ImageChops.multiply(a, mask))
    return warped


def paste_rotated(canvas: Image.Image, img: Image.Image, xy: Tuple[int, int],
                  angle: float, origin: str = "DEFAULT") -> None:
    """把图像以 xy 为左上角贴到画布上，支持指定原点旋转。

    origin == "CENTER" 时旋转中心为 (xy.x + w/2, xy.y + h/2)，
    否则（DEFAULT）为 (xy.x, xy.y)。原地修改 canvas。

    Args:
        canvas: 目标画布（RGBA 模式）。
        img: 贴入图像（RGBA 模式）。
        xy: 左上角坐标 (x, y)。
        angle: 顺时针旋转角度（度）。
        origin: 旋转中心类型，"DEFAULT" 或 "CENTER"。
    """
    x, y = xy
    w, h = img.size
    norm_angle = angle % 360.0

    canvas_w, canvas_h = canvas.size
    if abs(norm_angle) < 1e-5:
        left = int(round(x))
        top = int(round(y))
        if left >= canvas_w or top >= canvas_h or left + w <= 0 or top + h <= 0:
            return
        canvas.alpha_composite(img.convert("RGBA"), (left, top))
        return

    src_rgba = img.convert("RGBA")
    origin_mode = (origin or "DEFAULT").upper()
    if origin_mode == "CENTER":
        rx = x + w / 2.0
        ry = y + h / 2.0
    else:
        rx = float(x)
        ry = float(y)

    rad = math.radians(norm_angle)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    # 计算源图四角经绕 (rx, ry) 顺时针旋转后的画布坐标
    corners = [(float(x), float(y)), (float(x + w), float(y)),
               (float(x + w), float(y + h)), (float(x), float(y + h))]
    rot_corners = []
    for px, py in corners:
        vx, vy = px - rx, py - ry
        nx = rx + vx * cos_a - vy * sin_a
        ny = ry + vx * sin_a + vy * cos_a
        rot_corners.append((nx, ny))

    min_x = min(p[0] for p in rot_corners)
    min_y = min(p[1] for p in rot_corners)
    max_x = max(p[0] for p in rot_corners)
    max_y = max(p[1] for p in rot_corners)

    # 计算包围盒局部像素 (bx, by) 映射回源图 (sx, sy) 的仿射矩阵
    # sx = cos_a * bx + sin_a * by + c1
    # sy = -sin_a * bx + cos_a * by + c2
    base_c1 = rx - x + (min_x - rx) * cos_a + (min_y - ry) * sin_a
    base_c2 = ry - y - (min_x - rx) * sin_a + (min_y - ry) * cos_a

    # 把变换区域裁剪到画布范围，避免对大图做无意义的整幅变换
    clip_x0 = max(0, int(math.floor(min_x)))
    clip_y0 = max(0, int(math.floor(min_y)))
    clip_x1 = min(canvas_w, int(math.ceil(max_x)))
    clip_y1 = min(canvas_h, int(math.ceil(max_y)))
    if clip_x1 <= clip_x0 or clip_y1 <= clip_y0:
        return

    shift_x = clip_x0 - min_x
    shift_y = clip_y0 - min_y
    c1 = base_c1 + cos_a * shift_x + sin_a * shift_y
    c2 = base_c2 - sin_a * shift_x + cos_a * shift_y

    affine_matrix = (cos_a, sin_a, c1, -sin_a, cos_a, c2)
    warped = src_rgba.transform(
        (clip_x1 - clip_x0, clip_y1 - clip_y0),
        Image.Transform.AFFINE,
        affine_matrix,
        Image.Resampling.BICUBIC,
    )

    canvas.alpha_composite(warped, (clip_x0, clip_y0))


def encode_gif(frames: List[Image.Image], duration_ms: int, loop: int = 0) -> bytes:
    """把帧图像列表编码为 GIF 动图字节流。

    Args:
        frames: RGBA 图像列表。
        duration_ms: 单帧显示时长（毫秒）。
        loop: 循环播放次数，0 表示无限循环。

    Returns:
        编码后的 GIF 字节流。
    """
    if not frames:
        return b""

    # 单帧情况
    if len(frames) == 1:
        bio = io.BytesIO()
        frames[0].save(bio, format="GIF", duration=duration_ms, loop=loop)
        return bio.getvalue()

    bio = io.BytesIO()
    # GIF stores centiseconds. Round cumulative timestamps to preserve total duration.
    dur = max(10, duration_ms)
    durations = [
        ((index * dur + 5) // 10 - ((index - 1) * dur + 5) // 10) * 10
        for index in range(1, len(frames) + 1)
    ]
    # 为多帧动图开启 disposal=2 防止帧之间重叠残留
    frames[0].save(
        bio,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=loop,
        disposal=2,
    )
    return bio.getvalue()


def encode_png(img: Image.Image) -> bytes:
    """把图像编码为 PNG 字节流。

    Args:
        img: 输入图像。

    Returns:
        编码后的 PNG 字节流。
    """
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue()
