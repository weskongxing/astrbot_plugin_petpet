"""插件内部共享的数据类型定义。

本模块只包含数据结构，不包含任何解析或渲染逻辑，供 template_v4 / template_v1 /
render_v4 / render_v1 / registry 等模块共同引用，避免循环依赖。
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

__all__ = [
    "RenderResult",
    "AvatarSlotV4",
    "TextSlotV4",
    "TemplateV4",
    "ElementV1",
    "TemplateV1",
]


@dataclass
class RenderResult:
    """一次渲染的产物。

    Attributes:
        data: 编码后的图片字节流。
        ext: 扩展名，不含点，取值为 "gif" 或 "png"。
        width: 输出图片宽度。
        height: 输出图片高度。
        frames: 输出帧数（静态图为 1）。
    """

    data: bytes
    ext: str
    width: int
    height: int
    frames: int

    @property
    def mime(self) -> str:
        """返回该产物对应的 MIME 类型字符串。"""
        return "image/gif" if self.ext == "gif" else "image/png"


@dataclass
class AvatarSlotV4:
    """旧格式 data.json 中的一个 avatar 元素。

    Attributes:
        index: 在 avatar 数组中的下标。
        key: 请求上下文键名，取值 from / to / group / bot / random。
        raw_type: 原始 type 字符串，如 FROM / TO。
        pos_type: 坐标类型，ZOOM 或 DEFORM。
        frames: 逐帧坐标列表；元素为 None 表示该帧不绘制。
            ZOOM 帧形如 [x, y, w, h]；DEFORM 帧形如 [[x, y], ...] 共 5 点。
        round: 是否椭圆裁剪。
        rotate: 是否启用旋转过渡（0 到 360 度线性）。
        angle: 固定旋转角度（度）。
        origin: 旋转原点，DEFAULT 或 CENTER。
        opacity: 不透明度，0.0 到 1.0。
        fit: 适配方式，FILL / CONTAIN / COVER。
        style: 风格滤镜列表，MIRROR / FLIP / GRAY / BINARIZATION。
        crop: 裁剪框 (x1, y1, x2, y2)；无裁剪为 None。
        crop_type: 裁剪类型，NONE / PIXEL / PERCENT。
        avatar_on_top: 是否绘制在背景帧之上。
    """

    index: int = 0
    key: str = "to"
    raw_type: str = "TO"
    pos_type: str = "ZOOM"
    frames: List[Optional[Any]] = field(default_factory=list)
    round: bool = False
    rotate: bool = False
    angle: float = 0.0
    origin: str = "DEFAULT"
    opacity: float = 1.0
    fit: str = "FILL"
    style: List[str] = field(default_factory=list)
    crop: Optional[Tuple[float, float, float, float]] = None
    crop_type: str = "NONE"
    avatar_on_top: bool = True
    raw_position: Any = None


@dataclass
class TextSlotV4:
    """旧格式 data.json 中的一个 text 元素。

    Attributes:
        index: 在 text 数组中的下标。
        text: 原始模板串，可能包含 $txt1[...] 与 ${...} 占位符。
        frames: 逐帧坐标 [x, y, w]；元素为 None 表示该帧不绘制。
        color: 颜色，形如 #rrggbb 或 #rrggbbaa。
        font: 字体名。
        size: 字号。
        align: 水平对齐，LEFT / CENTER / RIGHT。
        wrap: 换行模式，ZOOM / BREAK 或 None。
        style: 字体风格列表，BOLD / ITALIC。
        position: 垂直定位关键字。
        greedy: 是否使用整段输入替换首个旧版文案变量。
        stroke_color: 描边颜色。
        stroke_size: 描边宽度。
    """

    index: int = 0
    text: str = ""
    frames: List[Optional[Any]] = field(default_factory=list)
    color: str = "#000000"
    font: Optional[str] = None
    size: int = 30
    align: str = "LEFT"
    wrap: Optional[str] = None
    style: List[str] = field(default_factory=list)
    position: Optional[str] = None
    greedy: bool = False
    stroke_color: Optional[str] = None
    stroke_size: int = 0


@dataclass
class TemplateV4:
    """旧格式模板（模板目录下的 data.json）。

    Attributes:
        name: 模板目录名。
        path: 模板目录绝对路径。
        type: GIF 或 IMG。
        avatars: 头像元素列表。
        texts: 文本元素列表。
        aliases: 别名列表（不含目录名本身）。
        delay: 单帧时长，毫秒。
        reverse: 是否倒放。
        hidden: 是否在列表中隐藏。
        in_random_list: 是否参与随机模板。
        canvas_width: 画布宽度。
        canvas_height: 画布高度。
        frame_count: 逻辑帧数。优先使用背景图片数量，否则使用配置的背景长度。
        frames: 背景帧图像列表（RGBA）。
        background_size: 无编号背景图时使用的宽高表达式。
        background_color: 画布底色。
    """

    name: str = ""
    path: str = ""
    type: str = "GIF"
    avatars: List[AvatarSlotV4] = field(default_factory=list)
    texts: List[TextSlotV4] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    delay: int = 65
    reverse: bool = False
    hidden: bool = False
    in_random_list: bool = False
    canvas_width: int = 0
    canvas_height: int = 0
    frame_count: int = 0
    frames: List[Image.Image] = field(default_factory=list)
    background_size: Optional[Tuple[Any, Any]] = None
    background_color: str = "transparent"


@dataclass
class ElementV1:
    """新格式 template.json 中的一个 element 原始描述。

    Attributes:
        type: 元素类型，image 或 text。
        raw: 原始 JSON 对象，由渲染引擎按需取值。
    """

    type: str = "image"
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TemplateV1:
    """新格式模板（模板目录下的 template.json）。

    Attributes:
        name: 模板目录名。
        path: 模板目录绝对路径。
        type: gif 或 image。
        elements: 元素列表。
        aliases: 别名列表（不含目录名本身）。
        delay: 单帧时长，毫秒。
        canvas_width: 画布宽度表达式，int 或字符串。
        canvas_height: 画布高度表达式，int 或字符串。
        canvas_color: 画布底色。
        frame_count: 背景帧数量。
        frames: 背景帧图像列表（RGBA）。
    """

    name: str = ""
    path: str = ""
    type: str = "image"
    elements: List[ElementV1] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    delay: int = 65
    canvas_width: Any = 0
    canvas_height: Any = 0
    canvas_color: str = "transparent"
    frame_count: int = 0
    frames: List[Image.Image] = field(default_factory=list)
