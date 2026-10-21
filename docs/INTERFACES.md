# astrbot_plugin_petpet 内部接口契约（所有模块必须严格遵守）

工程根目录：`D:/develop/astrbot_plugin_petpet`
包目录：`D:/develop/astrbot_plugin_petpet/petpet`
素材目录：`D:/develop/astrbot_plugin_petpet/data/xmmt.dituon.petpet/<模板名>/`
参考 Java/Kotlin 源码：`D:/develop/astrbot_plugin_petpet/docs/ref/`

全局硬性规范：
- 禁止在任何源码、注释、文档、日志、异常信息中出现 emoji，一律使用纯中文标签（[完成]/[失败]/[警告]）或 ASCII 符号。
- 只使用 Pillow + numpy + 标准库。禁止引入其它第三方依赖（不要用 scipy、opencv、skimage）。
- 所有模块必须可被 `python -c "import petpet.xxx"` 直接导入，禁止在模块顶层执行重量级 IO 或读环境变量。
- Python 3.9+ 语法（目标运行环境 3.12）。禁止使用 3.10+ 独有语法（如 match 语句）。
- 类型注解必须存在，函数必须有 docstring（中文）。

---

## 1. `petpet/types.py`（由基建负责人提供，其它模块只读引用）

```python
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image

@dataclass
class RenderResult:
    """渲染产物"""
    data: bytes                 # 编码后的图片字节
    ext: str                    # 扩展名，不含点，取值 "gif" 或 "png"
    width: int
    height: int
    frames: int

    @property
    def mime(self) -> str: ...  # "image/gif" 或 "image/png"

@dataclass
class AvatarSlotV4:
    """旧格式 data.json 的一个 avatar 元素"""
    index: int                  # 在 avatar 数组中的下标
    key: str                    # "from" / "to" / "group" / "bot" / "random"
    raw_type: str               # "FROM" / "TO" / ...
    pos_type: str               # "ZOOM" / "DEFORM"
    frames: List[Optional[Any]] # 逐帧坐标；None 表示该帧不绘制
                                # ZOOM 帧: [x, y, w, h]
                                # DEFORM 帧: [[x, y] * 5]
    round: bool
    rotate: bool
    angle: float                # 度
    origin: str                 # "DEFAULT" / "CENTER"
    opacity: float
    fit: str                    # "FILL" / "CONTAIN" / "COVER"
    style: List[str]            # ["MIRROR","FLIP","GRAY","BINARIZATION"]
    crop: Optional[Tuple[float, float, float, float]]  # (x1,y1,x2,y2)
    crop_type: str              # "NONE" / "PIXEL" / "PERCENT"
    avatar_on_top: bool

@dataclass
class TextSlotV4:
    """旧格式 data.json 的一个 text 元素"""
    index: int
    text: str                   # 原始模板串，含 $txt1[...] / ${...}
    frames: List[Optional[Any]] # 逐帧 [x, y, w]；None 表示该帧不绘制
    color: str                  # "#rrggbb" 或 "#rrggbbaa"
    font: Optional[str]
    size: int
    align: str                  # "LEFT" / "CENTER" / "RIGHT"
    wrap: Optional[str]         # "ZOOM" / "BREAK" / None
    style: List[str]            # ["BOLD","ITALIC"]
    position: Optional[str]
    greedy: bool
    stroke_color: Optional[str]
    stroke_size: int

@dataclass
class TemplateV4:
    """旧格式模板（data.json）"""
    name: str
    path: str                   # 模板目录绝对路径
    type: str                   # "GIF" / "IMG"
    avatars: List[AvatarSlotV4]
    texts: List[TextSlotV4]
    aliases: List[str]
    delay: int                  # 单帧毫秒，默认 65
    reverse: bool
    hidden: bool
    in_random_list: bool
    canvas_width: int
    canvas_height: int
    frame_count: int
    frames: List[Image.Image]   # 背景帧（RGBA），长度 == frame_count

@dataclass
class ElementV1:
    """新格式 template.json 的一个 element"""
    type: str                   # "image" / "text"
    raw: Dict[str, Any]         # 原始 JSON 对象（引擎按需取值）

@dataclass
class TemplateV1:
    """新格式模板（template.json）"""
    name: str
    path: str
    type: str                   # "gif" / "image"
    elements: List[ElementV1]
    aliases: List[str]
    delay: int
    canvas_width: Any           # int 或 "830px" / "to_width" 等表达式
    canvas_height: Any
    canvas_color: str
    frame_count: int
    frames: List[Image.Image]   # 目录内的 0.png / 1.png ... （RGBA）
```

---

## 2. `petpet/imageutil.py`（由「渲染引擎 v4」负责人实现）

```python
def load_frames(template_dir: str) -> List[Image.Image]:
    """按 0.png,1.png,2.png... 数字升序读取模板目录内的帧图，统一转 RGBA。
    支持 png/jpg/jpeg/webp。若目录内没有数字命名的帧图，返回空列表。"""

def fit_image(img: Image.Image, w: int, h: int, fit: str = "FILL") -> Image.Image:
    """把 img 适配到 w x h 画布（返回 RGBA，尺寸恰为 w x h）。
    fit == "FILL"    拉伸铺满（默认）
    fit == "COVER"   等比放大铺满后居中裁剪
    fit == "CONTAIN" 等比缩小完整放入，居中，四周透明
    未知 fit 按 FILL 处理。w/h 必须 >= 1。"""

def ellipse_mask(size: Tuple[int, int], antialias: bool = True) -> Image.Image:
    """返回 size 尺寸的 8 位椭圆（内切圆/椭圆）遮罩，值为 255/0。"""

def apply_alpha(img: Image.Image, opacity: float) -> Image.Image:
    """整体乘 alpha，opacity 0.0-1.0。返回新图，不修改入参。"""

def apply_styles(img: Image.Image, styles: List[str]) -> Image.Image:
    """依次应用旧格式 style 滤镜，返回新图。
    "MIRROR"      水平镜像
    "FLIP"        垂直翻转
    "GRAY"        灰度（保持 RGBA）
    "BINARIZATION" 二值化（阈值 128，保持 RGBA）
    未知项忽略。"""

def crop_percent(img: Image.Image, box: Tuple[float, float, float, float],
                 canvas_w: int, canvas_h: int) -> Image.Image:
    """按画布百分比裁剪，box=(x1%, y1%, x2%, y2%)，均为 0-100。
    返回值做边界钳制，最小 1x1。"""

def crop_pixel(img: Image.Image, box: Tuple[float, float, float, float]) -> Image.Image:
    """按绝对像素裁剪 (x1, y1, x2, y2)，边界钳制，最小 1x1。"""

def warp_quad(src: Image.Image, quad: List[Tuple[float, float]]) -> Image.Image:
    """把 src 的四个角 (0,0)-(0,h)-(w,h)-(w,0) 透视映射到 quad 的 4 个点
    （顺序与源码一致：p0=左上, p1=左下, p2=右下, p3=右上），
    输出为 quad 包围盒尺寸的 RGBA 图，包围盒之外的像素透明。
    使用 numpy 求单应矩阵 + PIL Image.transform(PERSPECTIVE)。"""

def paste_rotated(canvas: Image.Image, img: Image.Image, xy: Tuple[int, int],
                  angle: float, origin: str = "DEFAULT") -> None:
    """把 img 以 xy 为左上角贴到 canvas 上；若 angle 非 0 则绕旋转中心旋转后贴。
    origin == "CENTER" 时旋转中心为 (xy.x + w/2, xy.y + h/2)，
    否则（DEFAULT/LEFT_TOP）为 (xy.x, xy.y)。原地修改 canvas。"""

def encode_gif(frames: List[Image.Image], duration_ms: int, loop: int = 0) -> bytes: ...
def encode_png(img: Image.Image) -> bytes: ...
```

---

## 3. `petpet/template_v4.py` + `petpet/render_v4.py`（由「渲染引擎 v4」负责人实现）

```python
# petpet/template_v4.py
def load_template_v4(template_dir: str, name: str = "") -> TemplateV4:
    """解析模板目录下的 data.json，返回 TemplateV4。
    解析规则严格对齐 docs/ref/OldAvatarTemplate.kt 与 OldTextTemplate.kt。
    必须容错：缺失字段用默认值；无法识别的 pos 结构抛 ValueError 并由调用方跳过。
    同时读取模板目录内的背景帧图填充 frames / canvas_width / canvas_height / frame_count。
    """

# petpet/render_v4.py
def render_v4(template: TemplateV4, images: Dict[str, Image.Image]) -> RenderResult:
    """渲染旧格式模板。
    images: 请求上下文提供的头像图，key 为 "from" / "to" / "group" / "bot" / "random"，
            值是已解码的 PIL RGBA 图（多帧头像时取第一帧，由调用方保证）。
    绘制顺序：先画所有 avatar_on_top == False 的头像 -> 背景帧 -> 所有 avatar_on_top == True 的头像 -> 文本。
    若 template.type == "GIF"：输出 GIF，帧数 = template.frame_count，duration = template.delay。
    若 template.type == "IMG"：只输出第 0 帧 PNG。
    若 template.frame_count == 0（无背景帧）：画布尺寸取 300x300 且直接输出 PNG。
    """
```

---

## 4. `petpet/template_v1.py` + `petpet/render_v1.py`（由「渲染引擎 v1」负责人实现）

```python
# petpet/template_v1.py
def load_template_v1(template_dir: str, name: str = "") -> TemplateV1:
    """解析模板目录下的 template.json，返回 TemplateV1。"""

# petpet/render_v1.py
def render_v1(template: TemplateV1, images: Dict[str, Image.Image]) -> RenderResult:
    """渲染新格式 template.json。支持能力（其余优雅降级忽略）：
    - canvas: width/height 支持 int、"830px"、"100cw"、"100ch"、"to_width"、"to_height"
    - canvas.color: "#rrggbb"/"#rrggbbaa"/"transparent"
    - elements[].type == "image":
        src        相对路径静态图（相对模板目录）
        key        "to"/"from"/... 取请求头像
        coords     [x,y,w,h] 或逐帧数组（元素为 null 表示该帧不绘制）
                   或 5 点 DEFORM 数组（逐帧）
        fit        "fill"/"contain"/"cover"/"scale-down"/"none"
        position   "center center"/"left bottom"/"-10% center"
        crop       [[...]] 百分比裁剪（支持 ["50%",0] 形式）
        filter     [{"type":"mirage","key":"from"}] 特殊：把 key 指定的头像
                   按当前元素做「幻影坦克」合成（见下）
        长度表达式  "22vw"、"35vh"、"100cw"、"100ch"、纯数字(px)
    - elements[].type == "text":
        text       支持 ${name} 变量与 ${0:-默认值} 形式
        coords     [x, y, width]
        align/baseline/wrap/color/size/font
    mirage 滤镜语义：输出尺寸 = to 头像尺寸；前景 = to 头像；背景 = from 头像
      经 alpha 映射后叠加；最终为不透明 RGB（白色底图下显示 to，黑色底图下显示 from）。
    """
```

---

## 5. `petpet/fonts.py`（由「素材与注册表」负责人实现）

```python
FONT_DIR: str  # data/xmmt.dituon.petpet/fonts

def resolve_font(name: Optional[str], style: List[str] = ()) -> Optional[str]:
    """把模板中的字体名（如 "MiSans"、"MiSans-Bold"、"Aller"、"Handel-Gothic"）
    解析为本地 ttf 绝对路径；解析不到返回 None（调用方回退默认字体）。
    匹配规则：忽略大小写与 "-Bold"/"-Regular" 后缀做包含匹配。
    当 style 含 "BOLD" 且存在同族 Bold 字体时优先返回 Bold。"""

def load_font(size: int, name: Optional[str] = None, style: List[str] = ()) -> ImageFont.FreeTypeFont:
    """返回可直接用于 ImageDraw.text 的字体对象，找不到时回退 ImageFont.load_default()。
    必须带缓存（functools.lru_cache），size 至少为 1。"""
```

---

## 6. `petpet/registry.py`（由「素材与注册表」负责人实现）

```python
@dataclass
class TemplateInfo:
    name: str                   # 目录名
    path: str                   # 绝对路径
    aliases: List[str]          # 含目录名自身、data.json/template.json 的 alias、index.map.json 的 alias
    format: str                 # "v4" / "v1"
    type: str                   # "GIF" / "IMG" / "gif" / "image"
    frame_count: int
    hidden: bool
    in_random_list: bool
    display: str                # 用于帮助列表展示的“主别名”

class Registry:
    def __init__(self, data_dir: str): ...
    def load(self) -> int:
        """扫描 data_dir 下所有含 data.json 或 template.json 的模板目录，
        构建索引；返回模板数量。必须容错：单个模板解析失败只跳过并记录警告。"""
    def find(self, key: str) -> Optional[TemplateInfo]:
        """按别名/目录名精确查找（忽略大小写、去除首尾空白）；
        精确未命中时再做一次“别名包含 key”的模糊匹配（按别名长度升序取最短者）。"""
    def random(self) -> Optional[TemplateInfo]: ...
    def all(self) -> List[TemplateInfo]: ...
    def names(self) -> List[str]: ...
```

---

## 7. `petpet/avatar.py`（由「头像获取」负责人实现）

```python
async def fetch_avatar_by_qq(qq: str, size: int = 640, timeout: float = 10.0) -> Optional[bytes]:
    """按 QQ 号拉取头像原始字节。依次尝试 q1.qlogo.cn 与 q2.qlogo.cn（g?b=qq&nk=<qq>&s=<size>）。
    失败返回 None，不抛异常。必须设置 User-Agent。"""

async def fetch_image_bytes(url: str, timeout: float = 10.0,
                            max_bytes: int = 8 * 1024 * 1024) -> Optional[bytes]:
    """下载任意图片 URL（http/https），带 UA、超时与体积上限，失败返回 None。"""

def to_rgba_image(data: bytes, target: int = 0) -> Optional[Image.Image]:
    """把图片字节解码为 RGBA。GIF 等多帧图取第一帧。
    target > 0 时先等比缩放到不超过 target x target 再返回。失败返回 None。"""

class AvatarCache:
    """基于内存的 TTL + LRU 缓存，key 为字符串，value 为 bytes。"""
    def __init__(self, max_items: int = 256, ttl: int = 1800): ...
    def get(self, key: str) -> Optional[bytes]: ...
    def put(self, key: str, value: bytes) -> None: ...
    def clear(self) -> None: ...
```

所有网络函数必须使用 `httpx`（本地 Python 3.14.6 与容器内均可用，已装 0.28.1），禁止使用 aiohttp（本地未安装，无法自测）。

---

## 8. `main.py`（由「插件胶水层」负责人实现，依赖上面全部模块）

AstrBot Star 插件，元数据与 API 必须严格依据官方文档与容器内源码实证。
