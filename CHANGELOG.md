# 变更记录

## v1.2.3

- 将 1,039 张模板素材转换为无损 WebP，并更新素材引用。全部 148 个模板均可离线使用。
- 新增群聊和用户白名单、黑名单。四项默认留空，黑名单优先。群聊同时检查群组和发送者，私聊只检查发送者。

## v1.2.2

- 新增原创「摸头猫」插件图标，用于 AstrBot 插件页和 GitHub README。
- 在插件元数据中声明 20 个 AstrBot 适配器。图片收发和引用能力由各适配器提供。
- 新增 `png_only_platforms` 配置，可按适配器把动图的首帧作为 PNG 发送。LINE 使用此模式。

## v1.2.1

- 修复 AstrBot 4.17.0 加载异常，为图片下载、文件读取和解码应用统一上限。
- 统一主指令与独立指令的模板解析，略过开头用于唤醒的机器人提及。支持用 `--` 输入模板文案。
- 恢复旧模板的动态画布与 GIF 时间轴，改用 4 个已验证的新版模板，并复用头像请求和模板缓存。

## v1.2.0

### 变更

- 指令名全面中文化：模板指令的指令名改为该模板的中文别名，
  英文指令名（hammer / kiss / rub 等）不再注册。
  例如现在用 /锤、/亲、/舔，不再用 /hammer、/kiss、/rub。
- 多个模板共用同一中文别名时，用各自独有的中文别名消歧，
  不再使用「中文(英文目录名)」后缀：
  左上对称 / 左下对称 / 右上对称 / 右下对称、开门 / 汤姆、
  旋转丢 / 扔、咖波蹭 / 蹭、虎视子 / 展示 / 喜多 等。
- 原素材没有中文别名的模板（dlss5 / hello / key_list / osu / php / thump）
  保留英文原名，不臆造中文名。
- 模板指令的别名同样只保留中文；功能指令的英文简写别名
  （petpethelp / pphelp / petpetlist / pplist / petpetrandom / pprandom）一并移除，
  仅保留中文写法（petpet帮助 / pp帮助 / petpet列表 / pp列表 / petpet随机 / pp随机）。
- /petpet列表 展示的即中文指令名，不再出现英文后缀。

### 修复

- 修复主指令别名与功能指令名重叠导致同一事件被两条指令重复处理、
  回复发两遍的问题（如 /petpet列表 一次发 4 条）。

### 开源发布

- 仓库地址：https://github.com/weskongxing/astrbot_plugin_petpet
- 补充 AGPL-3.0 许可证全文（LICENSE），与上游 Dituon/petpet 的许可保持一致。
- 补充 .gitignore，排除 __pycache__、测试产物与打包临时文件。
- 重写 README，新增效果演示图、目录导航、快速开始、配置项与项目结构说明。
- metadata.yaml 的 repo 字段修正为本仓库地址。
- 新增 tools/make_demo_images.py，可离线生成 README 演示图。
- 离线全量自检：148 个模板全部渲染通过（0 失败），实际输出 58 个 GIF 与 90 个 PNG。


## v1.1.0

### 变更

- 指令注册全面改造为 AstrBot 官方规范：移除 regex 派发方案，
  改为使用 filter.command 把 147 个模板逐个注册为标准指令
  （指令名为模板目录名，别名为该模板的全部中文别名），
  AstrBot 的指令管理与指令列表现在可以完整识别、检索与启停每一条模板指令。
- petpet 模板的别名并入主指令 petpet，因此 /摸头 @群友 与
  /petpet 摸头 @群友 两种写法都可用。
- 新增独立功能指令：petpet帮助、petpet列表、petpet随机（各带英文与简写别名）。
- /petpet列表 不再截断，完整展示全部 148 个模板；
  单条消息过长时自动分片发送；重名别名自动附加模板目录名以便区分。
- 移除配置项 group_require_prefix：指令唤醒行为统一交由 AstrBot 的
  wake_prefix 与 @ 机器人机制管理。

### 修复

- 修复 /petpet列表 只展示前 80 个模板的问题。
- 修复模板指令无法被 AstrBot 指令体系识别（仅靠正则旁路派发）的问题。

## v1.0.0

首个可用版本。

### 新增

- 插件骨架：`metadata.yaml`、`main.py`、`requirements.txt`、`_conf_schema.json`
- 内置 148 个 Petpet 模板素材（离线可用）
- 旧格式（data.json）模板解析与渲染引擎
  - ZOOM 逐帧 XYWH 坐标、DEFORM 5 点透视变形
  - `round` 椭圆裁剪、`rotate` 旋转过渡、`fit` 适配、`crop` 裁剪
  - `style` 滤镜：MIRROR / FLIP / GRAY / BINARIZATION
  - `text` 文本元素：描边、自动缩放、换行、模板变量
  - `avatarOnTop` 层级控制、`delay` 帧间隔、`reverse` 倒放
- 新格式（template.json）模板解析与渲染引擎
  - 画布尺寸表达式、`fit` / `position`、`crop` 多边形
  - 文本模板变量、幻影坦克（mirage）滤镜
- 指令体系
  - 模板别名直接作为指令
  - `/petpet 模板名` 统一入口
  - `/petpet帮助`、`/petpet列表`、`/petpet随机`
- 目标解析：@群友、QQ 号、消息图片、回复图片、回复发送者、发送者本人
- 头像拉取与缓存（腾讯头像 CDN + TTL/LRU 内存缓存）
- 模板对象缓存、并发限流、输出体积上限保护
- 测试与工具
  - 46 项单元测试
  - 全量模板离线渲染自检脚本
  - 模板索引生成脚本
  - AstrBot API 实证文档
- 端到端验收脚本（通过 OneBot v11 反向 WebSocket 注入真实群消息事件）

### 修复

- 插件包内模块改为相对导入，修复部署后 `No module named 'petpet'` 问题
- 支持 `/petpet帮助` 这类无空格写法
- 清理适配器渲染进纯文本的 `@昵称(QQ号)` 片段，避免污染参数解析
- 净化模板别名中的表情符号，保证输出不含表情符号
- 上游乱码或纯表情别名补充规范中文别名（干嘛 / 鹿 / 击剑 / 龟）

### 已知限制

- 未实现滤镜：`blur`、`hsb`、`swim`、`swirl`、`bulge`、`oil`（优雅降级忽略）
- `group`、`bot` 头像占位自动复用 `to` / `from`
