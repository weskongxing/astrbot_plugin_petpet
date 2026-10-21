from __future__ import annotations

import ast
import io
import logging
import math
import os
import re
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

from .types import RenderResult, TemplateV1

__all__ = ["render_v1"]

logger = logging.getLogger(__name__)

# 尝试优先导入可能存在的外部工具
try:
    from .imageutil import fit_image as _ext_fit_image
except Exception:
    _ext_fit_image = None

try:
    from .imageutil import warp_quad as _ext_warp_quad
except Exception:
    _ext_warp_quad = None

try:
    from .fonts import load_font as _ext_load_font
except Exception:
    _ext_load_font = None


# ---------------------------------------------------------------------------
# 尺寸与数值表达式解析辅助函数
# ---------------------------------------------------------------------------

def _eval_math_expression(expr_str: str, variables: Dict[str, float]) -> float:
    """使用受控 AST 对只包含基础数学运算的表达式进行安全求值。

    Args:
        expr_str: 待计算的数学表达式字符串。
        variables: 变量替换映射表（如 {"to_width": 200, ...}）。

    Returns:
        计算得出的浮点数结果。

    Raises:
        ValueError: 当表达式包含非法节点或非法函数时抛出。
    """
    clean_str = str(expr_str).strip()
    for key, val in variables.items():
        clean_str = re.sub(rf"\b{re.escape(key)}\b", str(val), clean_str)

    clean_str = re.sub(r"(\d+(?:\.\d+)?)\s*px\b", r"\1", clean_str)

    tree = ast.parse(clean_str, mode="eval")

    allowed_nodes = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.Constant,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.FloorDiv,
        ast.Mod,
        ast.Pow,
        ast.USub,
        ast.UAdd,
        ast.Call,
        ast.Name,
        ast.Load,
    )
    for node in ast.walk(tree):
        if not isinstance(node, allowed_nodes):
            raise ValueError(f"[失败] 不支持的表达式节点: {type(node)}")
        if isinstance(node, ast.Name) and node.id not in ("min", "max", "round", "abs", "float", "int"):
            raise ValueError(f"[失败] 未知变量或函数: {node.id}")

    code = compile(tree, filename="<math>", mode="eval")
    safe_env = {
        "__builtins__": None,
        "min": min,
        "max": max,
        "round": round,
        "abs": abs,
        "float": float,
        "int": int,
    }
    return float(eval(code, safe_env))


def _eval_canvas_dimension(val: Any, to_w: int, to_h: int, from_w: int, from_h: int) -> int:
    """计算画布宽度或高度表达式的值。

    Args:
        val: 尺寸定义，可以是 int、float 或形如 "830px"、"to_width"、"min(...)" 的表达式。
        to_w: 请求上下文中的 to 图像宽度。
        to_h: 请求上下文中的 to 图像高度。
        from_w: 请求上下文中的 from 图像宽度。
        from_h: 请求上下文中的 from 图像高度。

    Returns:
        计算得出的画布像素尺寸，至少为 1。
    """
    if isinstance(val, (int, float)):
        return max(1, int(round(val)))

    s = str(val).strip()
    if s == "to_width":
        return max(1, to_w)
    if s == "to_height":
        return max(1, to_h)
    if s == "from_width":
        return max(1, from_w)
    if s == "from_height":
        return max(1, from_h)

    vars_map = {
        "to_width": float(to_w),
        "to_height": float(to_h),
        "from_width": float(from_w),
        "from_height": float(from_h),
    }

    try:
        res = _eval_math_expression(s, vars_map)
        return max(1, int(round(res)))
    except Exception:
        # 降级尝试提取纯数字
        nums = re.findall(r"\d+(?:\.\d+)?", s)
        if nums:
            return max(1, int(round(float(nums[0]))))
        return 200


def _eval_coord_value(val: Any, canvas_w: int, canvas_h: int, is_w: bool) -> float:
    """计算坐标中的单一数值（支持 vw、vh、cw、ch、%、px 以及纯数字）。

    Args:
        val: 坐标值。
        canvas_w: 画布当前宽度。
        canvas_h: 画布当前高度。
        is_w: 是否为横向（宽度或 X 轴）尺寸。

    Returns:
        转换后的浮点像素值。
    """
    if isinstance(val, (int, float)):
        return float(val)

    s = str(val).strip()
    if s.endswith("px"):
        try:
            return float(s[:-2].strip())
        except ValueError:
            return 0.0

    if s.endswith("vw") or s.endswith("cw"):
        try:
            pct = float(s[:-2].strip()) / 100.0
            return canvas_w * pct
        except ValueError:
            return 0.0

    if s.endswith("vh") or s.endswith("ch"):
        try:
            pct = float(s[:-2].strip()) / 100.0
            return canvas_h * pct
        except ValueError:
            return 0.0

    if s.endswith("%"):
        try:
            pct = float(s[:-1].strip()) / 100.0
            base = canvas_w if is_w else canvas_h
            return base * pct
        except ValueError:
            return 0.0

    try:
        return float(s)
    except ValueError:
        return 0.0


def _parse_color(color_val: Any) -> Tuple[int, int, int, int]:
    """将颜色定义字符串解析为 RGBA 4 元组。

    Args:
        color_val: 颜色字符串，如 "#ffffff"、"#00000000"、"transparent"。

    Returns:
        (r, g, b, a) 颜色元组，通道范围 0-255。
    """
    if not color_val:
        return (0, 0, 0, 0)

    s = str(color_val).strip().lower()
    if s == "transparent":
        return (0, 0, 0, 0)

    if s.startswith("#"):
        hex_str = s[1:]
        if len(hex_str) == 3:  # #rgb
            r = int(hex_str[0] * 2, 16)
            g = int(hex_str[1] * 2, 16)
            b = int(hex_str[2] * 2, 16)
            return (r, g, b, 255)
        if len(hex_str) == 4:  # #rgba
            r = int(hex_str[0] * 2, 16)
            g = int(hex_str[1] * 2, 16)
            b = int(hex_str[2] * 2, 16)
            a = int(hex_str[3] * 2, 16)
            return (r, g, b, a)
        if len(hex_str) == 6:  # #rrggbb
            r = int(hex_str[0:2], 16)
            g = int(hex_str[2:4], 16)
            b = int(hex_str[4:6], 16)
            return (r, g, b, 255)
        if len(hex_str) == 8:  # #rrggbbaa
            r = int(hex_str[0:2], 16)
            g = int(hex_str[2:4], 16)
            b = int(hex_str[4:6], 16)
            a = int(hex_str[6:8], 16)
            return (r, g, b, a)

    return (0, 0, 0, 0)


# ---------------------------------------------------------------------------
# 图像变换、滤镜与对齐辅助函数
# ---------------------------------------------------------------------------

def _parse_position(pos_str: str) -> Tuple[float, float]:
    """解析 position 属性字符串，返回横向与纵向的比例偏移。

    Args:
        pos_str: 类似 "center center"、"left bottom"、"-10% center" 的字符串。

    Returns:
        (x_ratio, y_ratio) 比例二元组。
    """
    tokens = str(pos_str).strip().split()
    if not tokens:
        return (0.5, 0.5)

    def parse_one(token: str) -> float:
        t = token.lower()
        if t in ("left", "top"):
            return 0.0
        if t in ("center", "middle"):
            return 0.5
        if t in ("right", "bottom"):
            return 1.0
        if t.endswith("%"):
            try:
                return float(t[:-1]) / 100.0
            except ValueError:
                return 0.5
        try:
            return float(t)
        except ValueError:
            return 0.5

    x_ratio = parse_one(tokens[0])
    y_ratio = parse_one(tokens[1]) if len(tokens) > 1 else 0.5
    return (x_ratio, y_ratio)


def _fit_and_position(
    img: Image.Image,
    target_w: int,
    target_h: int,
    fit: str = "fill",
    pos_str: str = "center center",
) -> Tuple[Image.Image, int, int]:
    """按照指定的 fit 与 position 规则对图像进行缩放与对齐计算。

    Args:
        img: 输入图像（RGBA）。
        target_w: 目标区域宽度。
        target_h: 目标区域高度。
        fit: 适配方式，包含 fill/contain/cover/scale-down/none。
        pos_str: 定位方式描述字符串。

    Returns:
        (处理后的图像, 相对目标左上角 x 偏移, 相对目标左上角 y 偏移)。
    """
    orig_w, orig_h = img.size
    fit_mode = str(fit).lower()
    x_ratio, y_ratio = _parse_position(pos_str)

    target_w = max(1, target_w)
    target_h = max(1, target_h)

    if fit_mode == "contain":
        scale = min(target_w / orig_w, target_h / orig_h)
        dw = max(1, int(round(orig_w * scale)))
        dh = max(1, int(round(orig_h * scale)))
        resized = img.resize((dw, dh), Image.Resampling.BILINEAR)
        dx = int(round((target_w - dw) * x_ratio))
        dy = int(round((target_h - dh) * y_ratio))
        return resized, dx, dy

    elif fit_mode == "cover":
        scale = max(target_w / orig_w, target_h / orig_h)
        sw = max(1, int(round(orig_w * scale)))
        sh = max(1, int(round(orig_h * scale)))
        scaled = img.resize((sw, sh), Image.Resampling.BILINEAR)

        extra_x = sw - target_w
        extra_y = sh - target_h
        crop_x = int(round(extra_x * x_ratio))
        crop_y = int(round(extra_y * y_ratio))
        crop_x = max(0, min(crop_x, extra_x))
        crop_y = max(0, min(crop_y, extra_y))

        cropped = scaled.crop((crop_x, crop_y, crop_x + target_w, crop_y + target_h))
        return cropped, 0, 0

    elif fit_mode == "scale-down":
        if orig_w <= target_w and orig_h <= target_h:
            dx = int(round((target_w - orig_w) * x_ratio))
            dy = int(round((target_h - orig_h) * y_ratio))
            return img.copy(), dx, dy
        return _fit_and_position(img, target_w, target_h, "contain", pos_str)

    elif fit_mode == "none":
        dx = int(round((target_w - orig_w) * x_ratio))
        dy = int(round((target_h - orig_h) * y_ratio))
        return img.copy(), dx, dy

    else:
        # 默认 fill 拉伸铺满
        resized = img.resize((target_w, target_h), Image.Resampling.BILINEAR)
        return resized, 0, 0


def _apply_border_radius(img: Image.Image, radius_val: Any, is_round: bool = False) -> Image.Image:
    """对图像应用圆角或椭圆遮罩。

    Args:
        img: 输入图像（RGBA）。
        radius_val: border_radius 参数值。
        is_round: 是否强制椭圆/圆形裁剪。

    Returns:
        应用遮罩后的新图像。
    """
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)

    if is_round or str(radius_val).strip() == "50%":
        draw.ellipse((0, 0, w - 1, h - 1), fill=255)
    else:
        r = 0
        if isinstance(radius_val, (int, float)):
            r = int(radius_val)
        elif isinstance(radius_val, str):
            clean_r = radius_val.replace("px", "").strip()
            if clean_r.isdigit():
                r = int(clean_r)
        if r > 0:
            draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
        else:
            return img

    result = img.copy()
    orig_alpha = result.getchannel("A")
    new_alpha = ImageChops.multiply(orig_alpha, mask)
    result.putalpha(new_alpha)
    return result


def _apply_crop(img: Image.Image, crop_val: Any) -> Image.Image:
    """根据模板定义的 crop 参数对图像进行裁剪。

    支持三点多边形形式 [[["50%",0],[0,"100%"],["100%","100%"]]] 与 [x1,y1,x2,y2] 矩形形式。

    Args:
        img: 输入图像。
        crop_val: crop 原始参数。

    Returns:
        裁剪后的图像。
    """
    if not crop_val:
        return img

    w, h = img.size
    val = crop_val
    while (
        isinstance(val, list)
        and len(val) == 1
        and isinstance(val[0], list)
        and len(val[0]) > 0
        and isinstance(val[0][0], list)
    ):
        val = val[0]

    if isinstance(val, list):
        # 多边形格式
        if len(val) >= 3 and isinstance(val[0], list):
            pts: List[Tuple[float, float]] = []
            for item in val:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    px = _eval_coord_value(item[0], w, h, is_w=True)
                    py = _eval_coord_value(item[1], w, h, is_w=False)
                    pts.append((px, py))
            if len(pts) >= 3:
                mask = Image.new("L", (w, h), 0)
                ImageDraw.Draw(mask).polygon(pts, fill=255)
                masked_img = img.copy()
                masked_img.putalpha(ImageChops.multiply(masked_img.getchannel("A"), mask))

                min_x = max(0, int(round(min(p[0] for p in pts))))
                min_y = max(0, int(round(min(p[1] for p in pts))))
                max_x = min(w, max(min_x + 1, int(round(max(p[0] for p in pts)))))
                max_y = min(h, max(min_y + 1, int(round(max(p[1] for p in pts)))))
                return masked_img.crop((min_x, min_y, max_x, max_y))

        # 4 元组 [x1, y1, x2, y2]
        elif len(val) == 4 and not isinstance(val[0], list):
            x1 = max(0, int(round(_eval_coord_value(val[0], w, h, is_w=True))))
            y1 = max(0, int(round(_eval_coord_value(val[1], w, h, is_w=False))))
            x2 = min(w, max(x1 + 1, int(round(_eval_coord_value(val[2], w, h, is_w=True)))))
            y2 = min(h, max(y1 + 1, int(round(_eval_coord_value(val[3], w, h, is_w=False)))))
            return img.crop((x1, y1, x2, y2))

    return img


def _find_perspective_coeffs(
    src_coords: List[Tuple[float, float]],
    dst_coords: List[Tuple[float, float]],
) -> List[float]:
    """计算透视变换（单应性）矩阵系数。

    Args:
        src_coords: 原图的 4 个角坐标。
        dst_coords: 目标区域对应的 4 个角坐标。

    Returns:
        包含 8 个系数的列表供 PIL PERSPECTIVE 变换使用。
    """
    matrix: List[List[float]] = []
    for (sx, sy), (dx, dy) in zip(src_coords, dst_coords):
        matrix.append([dx, dy, 1.0, 0.0, 0.0, 0.0, -dx * sx, -dy * sx])
        matrix.append([0.0, 0.0, 0.0, dx, dy, 1.0, -dx * sy, -dy * sy])
    a_mat = np.array(matrix, dtype=np.float64)
    b_vec = np.array([coord for pt in src_coords for coord in pt], dtype=np.float64)
    return list(np.linalg.solve(a_mat, b_vec))


def _warp_quad(
    src: Image.Image,
    quad: List[Tuple[float, float]],
    out_size: Tuple[int, int],
) -> Image.Image:
    """将图像的四个顶点透视变换映射到目标四边形顶点。

    四点顺序：p0=左上, p1=左下, p2=右下, p3=右上。
    四边形之外的像素填充为透明。

    Args:
        src: 原图像（RGBA）。
        quad: 目标四边形在输出画布上的四个顶点坐标。
        out_size: 输出图像尺寸 (width, height)。

    Returns:
        透视变换后的图像（RGBA）。
    """
    if _ext_warp_quad is not None:
        try:
            return _ext_warp_quad(src, quad)
        except Exception:
            pass

    bw, bh = out_size
    bw = max(1, bw)
    bh = max(1, bh)

    w, h = src.size
    src_quad = [(0.0, 0.0), (0.0, float(h)), (float(w), float(h)), (float(w), 0.0)]

    try:
        coeffs = _find_perspective_coeffs(src_quad, quad)
        warped = src.transform((bw, bh), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)
    except Exception as e:
        logger.warning(f"[警告] 透视变换求解失败，回退双线性缩放: {e}")
        return src.resize((bw, bh), Image.Resampling.BILINEAR)

    # 用多边形遮罩去除外边界多余像素
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).polygon(quad, fill=255)
    warped.putalpha(ImageChops.multiply(warped.getchannel("A"), mask))
    return warped


def _mirage_filter(cover_img: Image.Image, inner_img: Image.Image) -> Image.Image:
    """根据 PetpetMirageFilter 算法实现幻影坦克合成。

    输出尺寸与 cover_img（to 头像）一致。
    前景 = cover_img (to), 背景 = inner_img (from)。

    Args:
        cover_img: 表层图片（白底可见图像，通常为 to 头像）。
        inner_img: 底层图片（黑底可见图像，通常为 from 头像）。

    Returns:
        合成后的 RGBA 图像。
    """
    w, h = cover_img.size
    inner_resized = inner_img.resize((w, h), Image.Resampling.BICUBIC).convert("RGBA")
    cover_rgba = cover_img.convert("RGBA")

    scale_i = 0.3
    scale_c = 0.8
    weight_i = 0.7

    c_arr = np.array(cover_rgba, dtype=np.float32)
    i_arr = np.array(inner_resized, dtype=np.float32)

    c_rgb = c_arr[..., :3]
    i_rgb = i_arr[..., :3]

    c_gray = 0.299 * c_rgb[..., 0] + 0.587 * c_rgb[..., 1] + 0.114 * c_rgb[..., 2]
    i_gray = 0.299 * i_rgb[..., 0] + 0.587 * i_rgb[..., 1] + 0.114 * i_rgb[..., 2]

    i_data = i_rgb * scale_i
    c_data = 255.0 - (255.0 - c_rgb) * scale_c

    alpha = (255.0 + i_gray * scale_i - (255.0 - (255.0 - c_gray) * scale_c)) / 255.0
    alpha = np.clip(alpha, 0.0, 1.0)
    ai = np.floor(255.0 * alpha).astype(np.float32)

    a_safe = np.where(alpha < 1e-4, 1e-4, alpha)[..., np.newaxis]
    ai_exp = ai[..., np.newaxis]

    num = (i_data - ai_exp + 255.0 - c_data) * weight_i + ai_exp - 255.0 + c_data
    rgb = num / a_safe
    rgb = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    ai_uint8 = np.clip(np.round(ai), 0, 255).astype(np.uint8)

    out_arr = np.dstack([rgb, ai_uint8])
    return Image.fromarray(out_arr, "RGBA")


def _resolve_template_text(pattern_str: str, context: Dict[str, Any]) -> str:
    """递归解析 ${name} 与 ${0:-默认值} 格式的模板字符串。

    Args:
        pattern_str: 含占位符的文本模板字符串。
        context: 变量环境字典。

    Returns:
        替换后的纯文本字符串。
    """
    regex = re.compile(r"\$\{([^{}]+)\}")

    def repl(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        if ":-" in inner:
            key, default = inner.split(":-", 1)
            key = key.strip()
            val = context.get(key)
            if val is not None and str(val).strip() != "":
                return str(val)
            return default
        val = context.get(inner)
        if val is not None:
            return str(val)
        return ""

    prev = None
    curr = pattern_str
    # 递归替换嵌套占位符
    while prev != curr:
        prev = curr
        curr = regex.sub(repl, curr)
    return curr


def _load_font(size: int, font_name: Optional[str] = None) -> ImageFont.FreeTypeFont:
    """加载指定字号与名称的字体。找不到时优雅降级。

    Args:
        size: 字号大小。
        font_name: 字体名称或字体族名。

    Returns:
        FreeTypeFont 或 PIL 默认字体。
    """
    if _ext_load_font is not None:
        try:
            return _ext_load_font(size, font_name)
        except Exception:
            pass

    size = max(1, size)

    # 尝试在本地已知字体目录检索
    search_dirs = [
        os.path.join(os.path.dirname(__file__), "..", "data", "xmmt.dituon.petpet", "fonts"),
        "D:/develop/astrbot_plugin_petpet/data/xmmt.dituon.petpet/fonts",
        "data/xmmt.dituon.petpet/fonts",
    ]

    target_files = []
    if font_name:
        target_files.append(f"{font_name}.ttf")
        target_files.append(f"{font_name}-Bold.ttf")
        target_files.append(f"{font_name}-Regular.ttf")
    # 常用默认中文字体
    target_files.extend(["MiSans-Bold.ttf", "Aller-Bold.ttf", "Handel-Gothic.ttf"])

    for s_dir in search_dirs:
        if not os.path.isdir(s_dir):
            continue
        for t_file in target_files:
            f_path = os.path.join(s_dir, t_file)
            if os.path.isfile(f_path):
                try:
                    return ImageFont.truetype(f_path, size)
                except Exception:
                    continue

    return ImageFont.load_default()


def _load_dir_frames(dir_path: str) -> List[Image.Image]:
    """读取相对模板目录下的纯数字序列帧图片。

    Args:
        dir_path: 目录路径。

    Returns:
        按数字升序排序的 RGBA 图片列表。
    """
    if not os.path.isdir(dir_path):
        return []

    entries = []
    try:
        for f in os.listdir(dir_path):
            name, ext = os.path.splitext(f)
            if ext.lower() in (".png", ".jpg", ".jpeg", ".webp") and name.isdigit():
                entries.append((int(name), os.path.join(dir_path, f)))
    except OSError:
        return []

    entries.sort(key=lambda x: x[0])
    frames = []
    for _, path in entries:
        try:
            with Image.open(path) as img:
                frames.append(img.convert("RGBA"))
        except Exception:
            continue
    return frames


def _encode_gif(frames: List[Image.Image], durations: Union[int, List[int]], loop: int = 0) -> bytes:
    """将多帧 RGBA 图片编码为 GIF 二进制数据。

    Args:
        frames: RGBA 图片列表。
        durations: 单帧毫秒数或逐帧毫秒数列表。
        loop: 循环次数，0 为无限循环。

    Returns:
        GIF 二进制字节流。
    """
    if not frames:
        return b""

    bio = io.BytesIO()
    if len(frames) == 1:
        frames[0].save(bio, format="GIF")
        return bio.getvalue()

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


def _encode_png(img: Image.Image) -> bytes:
    """将单帧图片编码为 PNG 二进制数据。

    Args:
        img: PIL 图像。

    Returns:
        PNG 二进制字节流。
    """
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue()


# ---------------------------------------------------------------------------
# 模板渲染主流程
# ---------------------------------------------------------------------------

def render_v1(
    template: TemplateV1,
    images: Dict[str, Image.Image],
    text_context: Optional[Dict[str, Any]] = None,
) -> RenderResult:
    """渲染新格式 template.json 模板。

    支持画布动态尺寸计算、静态图片/头像贴图、逐帧坐标与 5 点透视变形、
    crop 裁切、圆角/椭圆遮罩、文字排版变量替换与自动缩字号、幻影坦克滤镜等。
    其余未实现滤镜采用优雅降级忽略。

    Args:
        template: 解析好的 TemplateV1 模板对象。
        images: 请求上下文提供的头像字典（如 "to", "from", "group", "bot" 等）。

    Returns:
        包含编码数据和尺寸属性的 RenderResult 实例。
    """
    # 提取头像基准尺寸
    to_img = images.get("to")
    to_w = to_img.width if to_img else 200
    to_h = to_img.height if to_img else 200

    from_img = images.get("from")
    from_w = from_img.width if from_img else 200
    from_h = from_img.height if from_img else 200

    # 1. 计算画布尺寸
    canvas_w = _eval_canvas_dimension(template.canvas_width, to_w, to_h, from_w, from_h)
    canvas_h = _eval_canvas_dimension(template.canvas_height, to_w, to_h, from_w, from_h)

    # 2. 计算画布底色
    canvas_bg_color = _parse_color(template.canvas_color)

    # 3. 计算输出总帧数
    raw_canvas = getattr(template, "_raw_canvas", {})
    canvas_explicit_length = raw_canvas.get("length")

    if template.type == "image":
        total_frames = 1
    else:
        if isinstance(canvas_explicit_length, int) and canvas_explicit_length > 0:
            total_frames = canvas_explicit_length
        else:
            candidates = [template.frame_count]
            raw_delays = getattr(template, "_raw_delays", None)
            if raw_delays:
                candidates.append(len(raw_delays))

            for elem in template.elements:
                c_coords = elem.raw.get("coords")
                if isinstance(c_coords, list):
                    # 判断是否为逐帧结构
                    if len(c_coords) > 5 or (len(c_coords) > 0 and (c_coords[0] is None or isinstance(c_coords[0], list))):
                        # 若不是单个 5 点 DEFORM
                        if not (len(c_coords) == 5 and all(isinstance(p, list) and len(p) == 2 for p in c_coords)):
                            candidates.append(len(c_coords))

                c_opacity = elem.raw.get("opacity")
                if isinstance(c_opacity, list):
                    candidates.append(len(c_opacity))

                c_end = elem.raw.get("end")
                if isinstance(c_end, int) and c_end >= 0:
                    candidates.append(c_end + 1)

            total_frames = max(max(candidates), 1)

    # 4. 计算逐帧时长 duration
    raw_delays_attr = getattr(template, "_raw_delays", None)
    if raw_delays_attr and isinstance(raw_delays_attr, list) and len(raw_delays_attr) > 0:
        durations: Union[int, List[int]] = [
            raw_delays_attr[i % len(raw_delays_attr)] for i in range(total_frames)
        ]
    else:
        durations = template.delay if template.delay > 0 else 65

    # 预加载所有 element 可能引用的目录帧图
    elem_dir_frames: Dict[int, List[Image.Image]] = {}
    for idx, elem in enumerate(template.elements):
        if elem.type == "image":
            src = elem.raw.get("src")
            if src:
                src_path = os.path.normpath(os.path.join(template.path, src))
                if os.path.isdir(src_path):
                    elem_dir_frames[idx] = _load_dir_frames(src_path)

    rendered_frames: List[Image.Image] = []

    # 5. 逐帧合成
    for frame_idx in range(total_frames):
        # 创建画布底帧
        canvas_frame = Image.new("RGBA", (canvas_w, canvas_h), canvas_bg_color)

        for elem_idx, elem in enumerate(template.elements):
            raw = elem.raw
            start = raw.get("start", 0)
            end = raw.get("end", -1)

            if frame_idx < start:
                continue
            if end >= 0 and frame_idx > end:
                continue

            # A. 图像元素渲染
            if elem.type == "image":
                curr_img: Optional[Image.Image] = None

                # 获取图源
                key = raw.get("key")
                src = raw.get("src")

                if key and key in images:
                    curr_img = images[key].convert("RGBA").copy()
                elif src:
                    src_path = os.path.normpath(os.path.join(template.path, src))
                    if elem_idx in elem_dir_frames:
                        df_list = elem_dir_frames[elem_idx]
                        if df_list:
                            # 相对 start 的帧偏移
                            offset_i = (frame_idx - start) % len(df_list)
                            curr_img = df_list[offset_i].copy()
                    elif os.path.isfile(src_path):
                        try:
                            with Image.open(src_path) as s_img:
                                curr_img = s_img.convert("RGBA").copy()
                        except Exception:
                            curr_img = None

                if curr_img is None:
                    continue

                # 滤镜处理
                filters = raw.get("filter")
                if isinstance(filters, list):
                    for f_item in filters:
                        if not isinstance(f_item, dict):
                            continue
                        f_type = f_item.get("type")
                        if f_type == "mirage":
                            inner_key = f_item.get("key", "from")
                            inner_source = images.get(inner_key)
                            if inner_source is not None:
                                curr_img = _mirage_filter(curr_img, inner_source)
                        else:
                            # 优雅降级说明：未实现的滤镜类型（如 blur/hsb/swing_twist/swirl 等）保持原图
                            logger.debug(f"[降级] 忽略未实现的滤镜: {f_type}")

                # 裁剪处理
                if "crop" in raw:
                    curr_img = _apply_crop(curr_img, raw["crop"])

                # 圆角与椭圆处理
                is_round = bool(raw.get("round", False))
                border_radius = raw.get("borderRadius") or raw.get("border_radius")
                if is_round or border_radius is not None:
                    curr_img = _apply_border_radius(curr_img, border_radius, is_round)

                # 坐标与位置计算
                coords_raw = raw.get("coords")
                if coords_raw is None:
                    continue

                # 判断逐帧 coords
                cur_coords = coords_raw
                if isinstance(coords_raw, list):
                    is_p4a = (
                        len(coords_raw) == 5
                        and all(isinstance(pt, list) and len(pt) == 2 for pt in coords_raw)
                    )
                    is_xywh = (
                        len(coords_raw) == 4
                        and not any(isinstance(pt, list) for pt in coords_raw)
                    )
                    if not is_p4a and not is_xywh:
                        # 逐帧数组
                        coord_idx = (frame_idx - start) % len(coords_raw)
                        cur_coords = coords_raw[coord_idx]

                if cur_coords is None:
                    # null 帧不绘制
                    continue

                # 5 点 DEFORM 透视变换模式
                if (
                    isinstance(cur_coords, list)
                    and len(cur_coords) == 5
                    and all(isinstance(pt, list) and len(pt) == 2 for pt in cur_coords)
                ):
                    p0 = cur_coords[0]
                    p1 = cur_coords[1]
                    p2 = cur_coords[2]
                    p3 = cur_coords[3]
                    anchor = cur_coords[4]

                    # 像素绝对坐标
                    pts_abs = [
                        (
                            _eval_coord_value(pt[0], canvas_w, canvas_h, is_w=True),
                            _eval_coord_value(pt[1], canvas_w, canvas_h, is_w=False),
                        )
                        for pt in (p0, p1, p2, p3)
                    ]
                    anchor_x = _eval_coord_value(anchor[0], canvas_w, canvas_h, is_w=True)
                    anchor_y = _eval_coord_value(anchor[1], canvas_w, canvas_h, is_w=False)

                    ltx = min(pt[0] for pt in pts_abs)
                    lty = min(pt[1] for pt in pts_abs)

                    rel_quad = [(pt[0] - ltx, pt[1] - lty) for pt in pts_abs]
                    bw = max(1, int(round(max(pt[0] for pt in rel_quad))))
                    bh = max(1, int(round(max(pt[1] for pt in rel_quad))))

                    warped_img = _warp_quad(curr_img, rel_quad, (bw, bh))

                    # 透明度
                    opacity_val = raw.get("opacity", 1.0)
                    if isinstance(opacity_val, list):
                        op = float(opacity_val[frame_idx % len(opacity_val)])
                    else:
                        op = float(opacity_val)

                    if op < 1.0:
                        op_clamped = max(0.0, min(1.0, op))
                        a_chan = warped_img.getchannel("A")
                        a_chan = a_chan.point(lambda p: int(round(p * op_clamped)))
                        warped_img.putalpha(a_chan)

                    paste_x = int(round(anchor_x + ltx))
                    paste_y = int(round(anchor_y + lty))

                    temp_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                    temp_layer.paste(warped_img, (paste_x, paste_y))
                    canvas_frame.alpha_composite(temp_layer)

                # 4 元素矩形 [x, y, w, h] 模式
                elif isinstance(cur_coords, list) and len(cur_coords) >= 4:
                    cx = _eval_coord_value(cur_coords[0], canvas_w, canvas_h, is_w=True)
                    cy = _eval_coord_value(cur_coords[1], canvas_w, canvas_h, is_w=False)
                    cw = _eval_coord_value(cur_coords[2], canvas_w, canvas_h, is_w=True)
                    ch = _eval_coord_value(cur_coords[3], canvas_w, canvas_h, is_w=False)

                    target_w = max(1, int(round(cw)))
                    target_h = max(1, int(round(ch)))

                    fit_mode = raw.get("fit", "fill")
                    pos_mode = raw.get("position", "center center")

                    fitted_img, dx, dy = _fit_and_position(curr_img, target_w, target_h, fit_mode, pos_mode)

                    # 透明度
                    opacity_val = raw.get("opacity", 1.0)
                    if isinstance(opacity_val, list):
                        op = float(opacity_val[frame_idx % len(opacity_val)])
                    else:
                        op = float(opacity_val)

                    if op < 1.0:
                        op_clamped = max(0.0, min(1.0, op))
                        a_chan = fitted_img.getchannel("A")
                        a_chan = a_chan.point(lambda p: int(round(p * op_clamped)))
                        fitted_img.putalpha(a_chan)

                    paste_x = int(round(cx + dx))
                    paste_y = int(round(cy + dy))

                    temp_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                    temp_layer.paste(fitted_img, (paste_x, paste_y))
                    canvas_frame.alpha_composite(temp_layer)

            # B. 文本元素渲染
            elif elem.type == "text":
                raw_text = raw.get("text", "")
                text_ctx = {
                    "to": "ta",
                    "from": "ta",
                }
                if isinstance(images, dict):
                    for _key, _val in images.items():
                        if isinstance(_val, str):
                            text_ctx[_key] = _val
                if text_context:
                    text_ctx.update(text_context)
                display_text = _resolve_template_text(raw_text, text_ctx)

                coords = raw.get("coords", [0, 0, 0])
                tx = _eval_coord_value(coords[0], canvas_w, canvas_h, is_w=True) if len(coords) > 0 else 0.0
                ty = _eval_coord_value(coords[1], canvas_w, canvas_h, is_w=False) if len(coords) > 1 else 0.0
                max_width = _eval_coord_value(coords[2], canvas_w, canvas_h, is_w=True) if len(coords) > 2 else 0.0

                font_size = int(raw.get("size", 32))
                font_name = raw.get("font")
                font = _load_font(font_size, font_name)

                # zoom 自适应缩小字号
                wrap_mode = str(raw.get("wrap", "")).lower()
                if wrap_mode == "zoom" and max_width > 0:
                    draw_tmp = ImageDraw.Draw(canvas_frame)
                    bbox = draw_tmp.textbbox((0, 0), display_text, font=font)
                    text_w = bbox[2] - bbox[0]
                    if text_w > max_width and text_w > 0:
                        scale = max_width / text_w
                        font_size = max(1, int(round(font_size * scale)))
                        font = _load_font(font_size, font_name)

                color_tuple = _parse_color(raw.get("color", "#000000"))
                stroke_color_tuple = _parse_color(raw.get("strokeColor") or raw.get("stroke_color")) if (raw.get("strokeColor") or raw.get("stroke_color")) else None
                stroke_size = int(raw.get("strokeSize") or raw.get("stroke_size") or 0)

                align = str(raw.get("align", "left")).lower()
                baseline = str(raw.get("baseline", "top")).lower()

                draw = ImageDraw.Draw(canvas_frame)
                bbox = draw.textbbox((0, 0), display_text, font=font)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]

                if align == "center":
                    draw_x = tx - bbox[0] - tw / 2.0
                elif align == "right":
                    draw_x = tx - bbox[0] - tw
                else:
                    draw_x = tx - bbox[0]

                if baseline in ("middle", "center"):
                    draw_y = ty - bbox[1] - th / 2.0
                elif baseline == "bottom":
                    draw_y = ty - bbox[3]
                else:
                    draw_y = ty - bbox[1]

                draw.text(
                    (draw_x, draw_y),
                    display_text,
                    font=font,
                    fill=color_tuple,
                    stroke_fill=stroke_color_tuple,
                    stroke_width=stroke_size,
                )

        rendered_frames.append(canvas_frame)

    # 6. 结果编码
    if template.type == "gif":
        data = _encode_gif(rendered_frames, durations)
        ext = "gif"
    else:
        data = _encode_png(rendered_frames[0])
        ext = "png"

    return RenderResult(
        data=data,
        ext=ext,
        width=canvas_w,
        height=canvas_h,
        frames=len(rendered_frames),
    )
