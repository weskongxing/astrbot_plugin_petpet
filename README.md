# astrbot_plugin_petpet

<img src="logo.png" alt="Petpet 表情工坊图标" width="96" height="96">

**Petpet 表情工坊** —— 为 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 打造的头像动图生成插件。

在群聊或私聊中发一条指令，插件会自动抓取目标用户的头像或消息里的图片，
按模板合成为动图（GIF）或静态图（PNG），并回发到当前聊天流。

[![License](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)
[![AstrBot](https://img.shields.io/badge/AstrBot-%3E%3D4.17.0-green.svg)](https://github.com/AstrBotDevs/AstrBot)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![Templates](https://img.shields.io/badge/templates-148-orange.svg)](docs/template_list.txt)
[![Tests](https://img.shields.io/badge/tests-65%20passed-brightgreen.svg)](tests)

---

## 目录

- [一、效果演示](#一效果演示)
- [二、功能特性](#二功能特性)
- [三、快速开始](#三快速开始)
- [四、安装](#四安装)
- [五、使用方法](#五使用方法)
- [六、配置项](#六配置项)
- [七、项目结构](#七项目结构)
- [八、开发与自检](#八开发与自检)
- [九、排错](#九排错)
- [十、已知限制](#十已知限制)
- [十一、许可与致谢](#十一许可与致谢)

---

## 一、效果演示

下图为插件内置模板的实际渲染产物，均由 `tools/make_demo_images.py` 使用本地绘制的
合成头像离线生成，未使用任何真实用户头像。

| 指令 | 模板 | 效果 |
| :---: | :---: | :---: |
| `/锤` | hammer | ![锤](docs/demo/hammer.gif) |
| `/亲` | kiss | ![亲](docs/demo/kiss.gif) |
| `/拍` | pat | ![拍](docs/demo/pat.gif) |
| `/舔` | rub | ![舔](docs/demo/rub.gif) |
| `/扔` | throw | ![扔](docs/demo/throw.gif) |
| `/左对称` | symmetry | ![左对称](docs/demo/symmetry.png) |

完整的演示图清单（含格式、尺寸、帧数、字节数）见 [`docs/demo/README.md`](docs/demo/README.md)。

---

## 二、功能特性

### 2.1 内置 148 个模板

| 项目 | 数值 |
| --- | --- |
| 模板总数 | 148 |
| 旧格式（`data.json`，v4） | 134 |
| 新格式（`template.json`，v1） | 14 |
| 输出 GIF 动图的模板 | 58 |
| 输出 PNG 静态图的模板 | 90 |
| 动图帧数 合计 / 平均 / 最大 | 1020 / 17.6 / 60 |
| 帧数最多的模板 | `chase_train`（60 帧） |
| 离线全量自检通过率 | 148 / 148，0 失败 |

以上数值为 `tools/selftest_all_templates.py` 在本仓库当前版本上的实测结果，
不是素材索引的声明值。

素材来自 [Dituon/petpet](https://github.com/Dituon/petpet) 公开模板库，
已随插件离线打包，运行期不依赖外网（头像拉取除外）。

### 2.2 纯 Python 渲染引擎

渲染引擎由本项目独立实现，只依赖 Pillow 与 numpy，**不需要 Java 运行时**，
也不需要在服务器上额外部署任何原生二进制。

- 旧格式（v4）：`ZOOM` 逐帧 XYWH 坐标、`DEFORM` 五点透视变形、
  `fit`（FILL / COVER / CONTAIN）、`crop`（PIXEL / PERCENT）、
  `round` 椭圆裁剪、`rotate` 旋转过渡、`style` 滤镜
  （MIRROR / FLIP / GRAY / BINARIZATION）、`text` 文本元素
  （描边、自动缩放、换行、模板变量）、`avatarOnTop` 层级、`delay` 帧间隔、`reverse` 倒放
- 新格式（v1）：画布尺寸表达式（`px` / `vw` / `vh` / `cw` / `ch` / `to_width` / `min(...)`）、
  `fit`（fill / contain / cover / scale-down / none）与 `position`、
  `crop` 多边形、逐帧坐标、圆角与圆形遮罩、文本模板变量、幻影坦克（mirage）滤镜

### 2.3 四种目标解析方式

`@群友`、回复消息、直接指定 QQ 号、附带图片，四种方式自动按优先级解析，
未指定目标时默认对自己使用模板。详见 [5.2 目标解析](#52-目标解析)。

### 2.4 完整的指令体系

- 模板别名可直接当指令使用（`/摸头`、`/亲`、`/锤`）
- 统一入口 `/petpet 模板名`
- 帮助、列表、随机三个辅助指令
- 全部 147 条模板指令均以 AstrBot 官方 `filter.command` 注册，
  可在 AstrBot 面板的「指令管理」中单独查看、启停
- 指令名与别名全局唯一分配，任何一个名字只会命中一条指令，不会重复响应

### 2.5 性能与稳定性

- 头像按需下载，重复的并发头像请求共用结果，已加载头像按 TTL 和 LRU 缓存
- 已解析模板通过线程安全的 LRU 缓存复用
- 同时处理的图片请求数有限制，文件读取、解码和渲染在线程池执行
- 输出体积上限保护，超限主动放弃发送
- 单模板渲染失败不影响其他指令，异常一律转为友好纯文本提示

---

## 三、快速开始

```text
1. 把本插件放进 AstrBot 的插件目录并重启 AstrBot
2. 在群聊中发送：/摸头 @群友
3. 收到生成的动图
```

若发送后没有任何反应，请检查 AstrBot 主配置中的 `wake_prefix`：
群聊中必须以唤醒前缀开头（默认 `/`）或直接 @ 机器人。详见 [九、排错](#九排错)。

---

## 四、安装

### 4.1 通过 AstrBot 面板安装（推荐）

在 AstrBot 面板的「插件市场 / 插件管理」中填写本仓库地址：

```text
https://github.com/weskongxing/astrbot_plugin_petpet
```

安装完成后重启 AstrBot 或重载插件即可。

### 4.2 手动克隆安装

```bash
cd <AstrBot>/data/plugins
git clone https://github.com/weskongxing/astrbot_plugin_petpet.git
```

随后重启 AstrBot。AstrBot 会读取插件目录下的 `requirements.txt` 并自动补齐缺失依赖。

### 4.3 Docker 部署

先确认宿主机目录与容器内路径的映射关系：

```bash
docker inspect astrbot --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{"\n"}}{{end}}'
```

假设映射为 `/path/to/astrbot/data -> /AstrBot/data`，则：

```bash
# 方式一：直接拷贝到宿主机映射目录
cp -r astrbot_plugin_petpet /path/to/astrbot/data/plugins/

# 方式二：直接拷进容器
docker cp astrbot_plugin_petpet astrbot:/AstrBot/data/plugins/astrbot_plugin_petpet
```

精确重启 AstrBot 服务（请勿使用全局杀进程命令）：

```bash
cd <compose 工程目录> && docker compose restart astrbot
```

确认插件加载成功：

```bash
docker logs --since 2m astrbot | grep -a petpet
```

期望看到如下输出：

```text
Loading plugin astrbot_plugin_petpet ...
[petpet] 模板索引加载完成，共 148 个模板
[petpet] 已注册模板指令 147 条
Plugin astrbot_plugin_petpet (v1.2.3) by weskongxing: ...
[petpet] 插件初始化完成，模板总数 148
```

### 4.4 依赖

| 依赖 | 版本要求 | 说明 |
| --- | --- | --- |
| pillow | >= 10.0.0 | 图像解码、合成与 GIF 编码 |
| numpy | >= 1.24.0 | 透视变形与像素级合成 |
| aiohttp | >= 3.10.0 | 异步拉取头像与图片 |

以上依赖在 AstrBot 官方镜像中默认已安装，通常无需手动处理。

### 4.5 运行环境要求

- AstrBot >= 4.17.0
- Python >= 3.12
- 容器或主机需能访问腾讯头像 CDN `q1.qlogo.cn` / `q2.qlogo.cn`（仅 QQ 平台头像拉取需要）
- 建议系统安装中文字体（如 Noto Sans CJK），否则含中文文本的模板可能显示为方块

---

## 五、使用方法

### 5.1 基本用法

| 用法 | 示例 | 说明 |
| --- | --- | --- |
| `/模板名 @群友` | `/摸头 @张三` | 模板别名即指令名，直接可用 |
| `/petpet 模板名 @群友` | `/petpet 锤 @张三` | 统一入口，适合模板名不易输入的场合 |
| `/模板名 QQ号` | `/摸头 12345678` | 直接指定 QQ 号 |
| `/模板名` | `/亲` | 不指定目标时对自己使用模板 |
| 附带图片 | 发送图片 + `/摸头` | 以该图片作为素材 |
| 回复带图消息 | 回复某条带图消息 + `/摸头` | 以被回复消息中的图片作为素材 |
| 回复某人消息 | 回复张三的消息 + `/摸头` | 以张三的头像作为素材 |
| 两个 @ | `/舔 @张三 @李四` | 第一个为 `to`（被作用方），第二个为 `from`（发起方） |
| 自定义文案 | `/阿尼亚 12345678 -- 蛋糕` | 对支持文案的模板，独立的 `--` 分隔目标和文案，再用一个 `--` 填下一个槽 |

### 5.2 目标解析

OneBot 支持按 QQ 号或 @ 群友获取头像。QQ 官方机器人、Telegram、Discord、Slack、飞书、钉钉、微信、LINE、WebChat 等平台也可使用插件的通用图片消息流程。请在同一条消息中发送命令和图片，或回复带图消息后发送命令。附图、引用图及动图展示取决于相应 AstrBot 适配器。VoceChat 和 Matrix 需要先安装对应适配器。

LINE 使用静态 PNG。其他平台若无法显示 GIF，可在插件配置的 `png_only_platforms` 中加入适配器 ID。

插件按以下顺序确定 `to`（被作用方）：

1. 消息中的第一个目标 `@`（开头用于唤醒的机器人 `@` 会略过）
2. 指令文本中的 QQ 号
3. 消息中直接附带的图片
4. 被回复消息中的图片
5. 被回复消息的发送者
6. 指令发送者本人

`from`（发起方）的确定顺序：

1. 消息中的第二个 `@` 成员
2. 指令发送者本人

若模板只需要一个头像（多数模板只有 `to`），`from` 会自动复用 `to`。

### 5.3 辅助指令

| 指令 | 别名 | 说明 |
| --- | --- | --- |
| `/petpet帮助` | `pp帮助` | 显示用法说明 |
| `/petpet列表 [关键词]` | `pp列表` | 列出全部模板（不截断，超长自动分条发送） |
| `/petpet随机 [@群友]` | `pp随机` | 从可随机模板中随机选一个 |

`/petpet帮助` 这类无空格写法与 `/petpet 帮助` 这类带空格写法均支持。

在 AstrBot 指令管理中，启停只作用于所选的指令入口。独立模板指令关闭后，仍可通过已启用的主指令或随机指令使用该模板。

### 5.4 指令清单

插件共注册 **151 条指令**：147 条模板指令 + 4 条功能指令
（`petpet` 主指令、`petpet帮助`、`petpet列表`、`petpet随机`）。

模板指令的指令名优先取该模板的**中文别名**，多个模板共用同一中文别名时，
用各自独有的中文别名区分：

| 冲突别名 | 消歧后的指令名 |
| --- | --- |
| 中心对称 | 左上对称 / 左下对称 / 右上对称 / 右下对称 |
| 对称 | 左对称 / 右对称 / 上对称 / 下对称 |
| 汤姆 | 开门 / 汤姆 |
| 扔 | 旋转丢 / 扔 |
| 蹭 | 咖波蹭 / 蹭 |
| 展示 | 虎视子 / 展示 / 喜多 |

另有 6 个原素材没有中文别名的模板沿用英文目录名：
`dlss5`、`hello`、`key_list`、`osu`、`php`、`thump`。

`petpet` 模板自身的别名（摸头 / 摸）并入主指令 `petpet`，因此
`/摸头 @群友` 与 `/petpet 摸头 @群友` 两种写法都可用。
模板的英文目录名仍可作为 `/petpet` 主指令的参数使用，例如 `/petpet hammer`。

**全部 141 条中文模板指令：**

```text
喝彩 上瘾 要我一直 喜欢 鼓掌 问问 旋转丢 圣经 咬 波奇 大脑升级 击穿
凶 扣 膨胀 咖波蹭 菜单 丢 左上对称 喜报 追列车 开关 陪睡 挡
爬 射 抱歉 鹿 虎视子 恐龙 注意力 离婚 不要靠近 下对称 吃 啃地球
幻想时间 击剑 弹 爆炸 水雾 拿 干嘛 垃圾 启动 打胶 锤 举牌
应援 催眠app 手机 采访 杰瑞 么么 加入 凯露指 远离 踢球 重锤 亲
喜多 打 放大 左下对称 蹭 举起 永远喜欢 加载 寻狗启事 加好友 结婚 名作
幻影 单页 上香 纳米科技 需要 无响应 油画 画 拍 偷看 完美 捏合
玩 誓死效忠 康纳 警察 帕姆尼 土豆 捣 舔屏 打印 打拳 四棱锥 选择
唱片 创 倒放 报酬 变色 右下对称 右对称 右上对称 诈尸 推 舔 悲报
安全感 挠头 屏幕 卖 展示 砸 就是我 炖 吸 精神支柱 流汗 水下
扭曲 左对称 符咒 讲课 泡茶 撕 想 扔 黏 开门 龟 抱
上对称 大选 壁纸 平板 汤姆 老婆 膜拜 群青 合影
```

完整清单见 [`docs/template_list.txt`](docs/template_list.txt)，或使用 `/petpet列表` 查看。

### 5.5 关于唤醒前缀

插件全部指令均通过 AstrBot 官方 `filter.command` 机制注册，因此唤醒行为完全遵循
AstrBot 主配置：

- 群聊中需要以 `wake_prefix` 开头（默认 `["/"]`），或直接 @ 机器人
- 私聊默认可以直接发送
- 若希望 `#摸头` 也能生效，需在 AstrBot 主配置中把 `#` 加入 `wake_prefix`

---

## 六、配置项

配置文件为插件目录下的 [`_conf_schema.json`](_conf_schema.json)，
可在 AstrBot 面板的「插件配置」中修改。

| 配置键 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `max_concurrency` | int | `3` | 同时下载、解码和合成的请求数。繁忙时提示稍后重试 |
| `avatar_size` | int | `640` | 向腾讯头像 CDN 请求的头像尺寸，可选 `100` / `140` / `640` |
| `avatar_max_side` | int | `640` | 解码后头像长边上限，超出会先等比缩小；设为 `0` 表示不缩放 |
| `avatar_cache_size` | int | `256` | 头像字节缓存条数上限 |
| `avatar_cache_ttl` | int | `1800` | 头像缓存有效期（秒） |
| `template_cache_size` | int | `4` | 已解析模板对象缓存数量 |
| `reply_with_text` | bool | `true` | 回发图片前是否附带一行说明文本 |
| `at_target_in_reply` | bool | `true` | 回发时是否 @ 目标用户 |
| `max_output_mb` | int | `8` | 输出体积上限（MB），超出则放弃发送 |
| `group_whitelist` | list | `[]` | 允许使用插件的群组 ID |
| `group_blacklist` | list | `[]` | 禁止使用插件的群组 ID |
| `user_whitelist` | list | `[]` | 允许使用插件的发送者 ID |
| `user_blacklist` | list | `[]` | 禁止使用插件的发送者 ID |

每项填写一个 AstrBot 适配器提供的 ID，建议填写字符串以保留长数字。四项都留空时不限用。白名单非空时只允许名单内的 ID，同一个 ID 同时在白名单和黑名单中时以黑名单为准。群聊需要同时满足群组和发送者规则，私聊只检查发送者。用户名单检查发指令的人。规则适用于主指令、模板快捷指令、随机、列表和帮助。

---

## 七、项目结构

```text
astrbot_plugin_petpet/
|-- metadata.yaml                    插件元数据（AstrBot 必需）
|-- main.py                          插件入口，指令注册与主流程（1069 行）
|-- requirements.txt                 依赖声明
|-- _conf_schema.json                插件配置项 schema
|-- LICENSE                          AGPL-3.0 许可证全文
|-- README.md                        本文档
|-- CHANGELOG.md                     变更记录
|-- .gitignore
|-- petpet/                          核心实现包（共 3710 行）
|   |-- types.py                     共享数据结构（RenderResult / TemplateV4 / TemplateV1 等）
|   |-- dispatch.py                  指令文本解析（前缀、词元、QQ 提取、Emoji 净化）
|   |-- registry.py                  模板索引与别名查找
|   |-- fonts.py                     字体解析与加载
|   |-- avatar.py                    头像拉取、解码与 LRU 缓存
|   |-- imageutil.py                 图像基础工具（适配、遮罩、裁剪、透视变形、编码）
|   |-- template_v4.py               旧格式模板解析（data.json）
|   |-- render_v4.py                 旧格式渲染引擎
|   |-- template_v1.py               新格式模板解析（template.json）
|   `-- render_v1.py                 新格式渲染引擎
|-- data/
|   |-- index.json                   上游素材索引
|   |-- index.map.json               上游别名、帧数与类型索引
|   |-- templates.json               本插件生成的模板索引（148 条）
|   `-- xmmt.dituon.petpet/          148 个模板素材与字体目录（约 69 MB）
|-- tools/
|   |-- build_index.py               重新生成 data/templates.json
|   |-- selftest_all_templates.py    全量模板离线渲染自检
|   |-- make_demo_images.py          生成 README 演示图
|   |-- e2e_astrbot_probe.py         AstrBot 端到端验收探针
|   |-- verify_command_registration.py  在容器内验证指令注册是否被 AstrBot 识别
|   `-- upload_to_nas.js             SFTP 上传辅助脚本
|-- tests/                           单元测试（65 个用例）
`-- docs/
    |-- INTERFACES.md                模块接口契约
    |-- astrbot_api.md               AstrBot 插件 API 实证参考
    |-- template_list.txt            全部模板指令名清单
    |-- demo/                        演示图与规格清单
    `-- ref/                         上游渲染引擎参考源码（Java / Kotlin）
```

---

## 八、开发与自检

### 8.1 语法自检

```bash
python -m py_compile main.py petpet/*.py tools/*.py tests/*.py
```

### 8.2 运行单元测试

```bash
python -m unittest discover -s tests -v
```

共 65 个用例，覆盖范围：

| 测试文件 | 用例数 | 覆盖主题 |
| --- | ---: | --- |
| `tests/test_command_registration.py` | 19 | 指令注册、名字全局唯一性、列表输出 |
| `tests/test_dispatch.py` | 15 | 指令文本解析、前缀与词元切分、QQ 提取 |
| `tests/test_avatar.py` | 11 | 头像拉取、解码、缓存淘汰 |
| `tests/test_render_v4.py` | 8 | 旧格式渲染 |
| `tests/test_registry.py` | 7 | 模板索引与别名查找 |
| `tests/test_render_v1.py` | 5 | 新格式渲染 |

### 8.3 全量模板离线自检

```bash
python tools/selftest_all_templates.py --save
```

对全部 148 个模板逐个执行「解析 + 渲染」，输出通过数量、产物体积与单模板耗时。

### 8.4 重新生成模板索引

```bash
python tools/build_index.py
```

生成 `data/templates.json`。插件运行时不依赖该文件（会实时扫描素材目录），
该文件主要用于排查与文档生成。

### 8.5 生成演示图

```bash
python tools/make_demo_images.py
```

使用本地绘制的合成头像渲染代表性模板，产物输出到 `docs/demo/`。

### 8.6 指令注册验证（需在 AstrBot 容器内运行）

```bash
docker exec -w /AstrBot astrbot python3 \
  /AstrBot/data/plugins/astrbot_plugin_petpet/tools/verify_command_registration.py
```

输出会列出注册的指令总数、保留指令、别名唯一性检查结果。期望结果：

```text
[完成] 指令名无重复
[完成] 4 条保留指令均已注册
[完成] 全部 218 个名字全局唯一，无重复响应风险
[完成] AstrBot 指令体系识别验证通过
  指令总数: 151
  模板指令: 147
```

### 8.7 端到端验收（需在 AstrBot 容器内运行）

```bash
docker exec astrbot python3 \
  /AstrBot/data/plugins/astrbot_plugin_petpet/tools/e2e_astrbot_probe.py \
  --port 6197 --command "/摸头" --expect image --all
```

探针会以 OneBot v11 反向 WebSocket 客户端身份连接 AstrBot，注入一条真实群聊消息，
并捕获 AstrBot 发出的 `send_group_msg` 调用以校验产物。
`--expect` 可取 `image` / `text` / `none`，`--all` 会收集全部发送调用。

---

## 九、排错

| 现象 | 原因与处理 |
| --- | --- |
| 日志出现 `No module named 'petpet'` | 插件包内的模块必须使用相对导入，请确认使用的是完整发布包，且 `petpet/__init__.py` 存在 |
| 插件加载后无任何响应 | 指令走 AstrBot 标准唤醒逻辑，检查主配置 `wake_prefix`，群聊必须带前缀或 @ 机器人 |
| 指令管理里看不到模板指令 | 确认插件已加载成功（日志出现「已注册模板指令 147 条」），并重新加载 AstrBot 面板 |
| 提示「没有取到可用的头像或图片」 | 目标 QQ 号非法、头像 CDN 不可达，或消息中确实没有可用图片；请确认容器可访问 `q1.qlogo.cn` |
| 提示「生成的图片超过 N MB 上限」 | 调大 `max_output_mb`，或改用帧数较少的模板 |
| 提示「渲染失败」 | 查看日志中该模板的异常堆栈；单个模板异常不影响其他模板 |
| 生成结果与预期不符 | 该模板可能使用了未实现的滤镜（blur / hsb / swim / swirl / bulge / oil），插件会优雅降级忽略 |
| 中文显示为方块 | 系统缺少中文字体，请安装 Noto Sans CJK 等中文字体 |
| 修改代码后未生效 | 需要重启容器：`cd <compose 工程目录> && docker compose restart astrbot` |

---

## 十、已知限制

1. 部分高级滤镜未实现（`blur`、`hsb`、`swim`、`swirl`、`bulge`、`oil`），
   渲染时会被忽略，其余效果正常。
2. `group`、`bot` 两个头像占位目前不会单独取图，缺失时会自动复用 `to` / `from`。
3. 上游素材中 `ganma` 模板的原始别名存在乱码，插件已补充规范别名「干嘛」。
4. 模板素材体积约 69 MB，首次部署上传耗时较长；素材为离线内置，
   运行期不依赖外网（头像拉取除外）。
5. OneBot（`aiocqhttp`）的 QQ 号和手动指定的 QQ 号走腾讯头像 CDN。其他平台的账号 ID 需要用附带图片或引用图片提供素材，具体收发取决于适配器。
6. `贴贴`、`rua` 等别名不在当前素材库中，无法使用。
7. 输入图片限制为 8 MiB 和 1600 万像素。插件读取公网图片链接、Base64 图片和 AstrBot 临时媒体目录中的图片，附件地址或重定向指向内部网络时会提示更换图片来源。
8. 同时提供两种格式的模板中，`certificate`、`control`、`cum`、`sad_news` 使用新版。`ask`、`no_response`、`stew` 暂用旧版以兼容依赖图层尺寸的布局，`fogging` 暂用旧版以保留现有布局。

---

## 十一、许可与致谢

### 许可证

本项目采用 **GNU Affero General Public License v3.0（AGPL-3.0）** 许可，
全文见 [LICENSE](LICENSE)。

选择 AGPL-3.0 的原因是本项目内置的模板素材与模板格式定义来自上游
[Dituon/petpet](https://github.com/Dituon/petpet)，该项目同样以 AGPL-3.0 授权。
在 AGPL-3.0 下，你可以自由使用、修改与分发本项目，但分发衍生作品时
必须以相同许可开放源代码；若通过网络向用户提供服务，也需要向用户提供源代码。

### 致谢

- 模板素材与模板格式定义来自 [Dituon/petpet](https://github.com/Dituon/petpet)，
  本项目实现了其模板格式的纯 Python 渲染引擎。
- 需求原型参考 [B1gM8c/Petpet](https://github.com/B1gM8c/Petpet)（单模板摸头动图）。
- 运行框架为 [AstrBot](https://github.com/AstrBotDevs/AstrBot)。
- 插件本体代码由本项目独立实现，未包含上游的 Java / Kotlin 源码，
  仅在 `docs/ref/` 中保留了用于对照实现的参考源码。
