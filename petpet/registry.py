"""模板注册表模块。

提供模板轻量级元数据扫描、别名索引、查找与随机选择功能。
严禁引入模板解析器与渲染引擎重依赖，仅使用 JSON 读取基础配置。
"""

import json
import logging
import os
import random
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("petpet.registry")

__all__ = ["TemplateInfo", "Registry", "ALIAS_SUPPLEMENT"]

# 上游素材中别名乱码或仅为表情符号的模板，补充规范中文别名。
ALIAS_SUPPLEMENT: Dict[str, List[str]] = {
    "ganma": ["干嘛"],
    "deer": ["鹿"],
    "fencing": ["击剑"],
    "turtle": ["龟"],
}

# When both formats exist, keep the old spelling and random policy for compatibility.
DUAL_TEMPLATE_FORMATS = {
    "ask": "v4",          # Canvas dimensions reference two text layers.
    "certificate": "v1",
    "control": "v1",
    "cum": "v1",
    "fogging": "v4",      # The new layout also depends on a blur filter.
    "no_response": "v4",  # The new layout depends on a processed avatar layer's height.
    "sad_news": "v1",
    "stew": "v4",         # The canvas height depends on a text layer's measured height.
}


@dataclass
class TemplateInfo:
    """模板元数据信息实体。"""

    name: str                   # 目录名
    path: str                   # 绝对路径
    aliases: List[str]          # 含目录名自身、data.json/template.json 的 alias、index.map.json 的 alias
    format: str                 # "v4" / "v1"
    type: str                   # "GIF" / "IMG" / "gif" / "image"
    frame_count: int
    hidden: bool
    in_random_list: bool
    display: str                # 用于帮助列表展示的主别名


class Registry:
    """模板注册表，管理全部可用模板的元数据与别名索引。"""

    def __init__(self, data_dir: str) -> None:
        """初始化注册表。

        Args:
            data_dir: 存放各个模板子目录的根路径。
        """
        self.data_dir: str = os.path.abspath(data_dir)
        self._templates: List[TemplateInfo] = []
        self._templates_by_name: Dict[str, TemplateInfo] = {}

    def load(self) -> int:
        """扫描 data_dir 下所有含 data.json 或 template.json 的模板目录并构建索引。

        单个模板解析失败只记录警告日志并跳过，不抛出异常。
        目录不存在时返回 0 且不抛出异常。

        Returns:
            成功加载的模板数量。
        """
        self._templates.clear()
        self._templates_by_name.clear()

        if not os.path.isdir(self.data_dir):
            logger.warning("[警告] 模板目录不存在: %s", self.data_dir)
            return 0

        # 尝试加载 index.map.json
        index_map: Dict[str, Any] = {}
        candidate_map_paths = [
            os.path.join(self.data_dir, "index.map.json"),
            os.path.join(os.path.dirname(self.data_dir), "index.map.json"),
        ]
        for mp in candidate_map_paths:
            if os.path.isfile(mp):
                try:
                    with open(mp, "r", encoding="utf-8-sig") as f:
                        index_map = json.load(f)
                    break
                except Exception as e:
                    logger.warning("[警告] 读取 index.map.json 失败: %s, 异常: %s", mp, e)

        length_map: Dict[str, Any] = index_map.get("length", {})
        alias_map: Dict[str, Any] = index_map.get("alias", {})
        type_map: Dict[str, Any] = index_map.get("type", {})

        try:
            subdirs = sorted(os.listdir(self.data_dir))
        except Exception as e:
            logger.warning("[警告] 遍历模板目录失败: %s, 异常: %s", self.data_dir, e)
            return 0

        for d in subdirs:
            subdir_path = os.path.join(self.data_dir, d)
            if not os.path.isdir(subdir_path):
                continue

            p4 = os.path.join(subdir_path, "data.json")
            p1 = os.path.join(subdir_path, "template.json")

            fmt: str = ""
            json_path: str = ""
            if os.path.isfile(p4):
                fmt = DUAL_TEMPLATE_FORMATS.get(d, "v4") if os.path.isfile(p1) else "v4"
                json_path = p4
            elif os.path.isfile(p1):
                fmt = "v1"
                json_path = p1
            else:
                # 既无 data.json 又无 template.json，安静跳过
                continue

            try:
                with open(json_path, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)

                # 1. aliases 合并顺序：目录名 -> data.json/template.json 的 alias -> index.map.json 的 alias
                raw_aliases: List[Any] = [d]

                json_alias = data.get("alias")
                if json_alias is None and isinstance(data.get("metadata"), dict):
                    json_alias = data["metadata"].get("alias")

                if isinstance(json_alias, list):
                    raw_aliases.extend(json_alias)
                elif isinstance(json_alias, str):
                    raw_aliases.append(json_alias)

                map_aliases = alias_map.get(d)
                if isinstance(map_aliases, list):
                    raw_aliases.extend(map_aliases)
                elif isinstance(map_aliases, str):
                    raw_aliases.append(map_aliases)

                # 上游素材中存在乱码或纯表情的别名，这里补充规范中文别名
                raw_aliases.extend(ALIAS_SUPPLEMENT.get(d, ()))

                # 去重保持顺序，过滤空串
                aliases: List[str] = []
                seen: Set[str] = set()
                for a in raw_aliases:
                    if isinstance(a, str):
                        s = a.strip()
                        if s and s not in seen:
                            seen.add(s)
                            aliases.append(s)

                # 2. display：优先取含有文字字符的最短别名（空则用目录名）
                textual = [a for a in aliases if any(ch.isalnum() for ch in a)]
                pool = textual or aliases
                display: str = min(pool, key=len) if pool else d

                # 3. frame_count：优先 index.map.json 的 length[模板名]；
                # 缺失时 v4 从 data.json 的 avatar[].pos 数组最大长度推断，v1 取 canvas.length，仍无法推断记 1。
                frame_count: Optional[int] = None
                if d in length_map:
                    val = length_map[d]
                    if isinstance(val, int) and val > 0:
                        frame_count = val

                if frame_count is None:
                    if json_path == p4:
                        pos_lens: List[int] = []
                        avatars = data.get("avatar")
                        if isinstance(avatars, list):
                            for av in avatars:
                                if isinstance(av, dict):
                                    pos = av.get("pos")
                                    if isinstance(pos, list) and pos:
                                        if len(pos) == 4 and not isinstance(pos[0], list):
                                            pos_lens.append(1)
                                        elif isinstance(pos[0], list):
                                            pos_lens.append(len(pos))
                                        else:
                                            pos_lens.append(1)
                        if pos_lens:
                            frame_count = max(pos_lens)
                    elif fmt == "v1":
                        canvas = data.get("canvas")
                        if isinstance(canvas, dict):
                            c_len = canvas.get("length")
                            if isinstance(c_len, int) and c_len > 0:
                                frame_count = c_len

                if frame_count is None or frame_count <= 0:
                    frame_count = 1

                # 4. type 字段
                raw_type = data.get("type")
                if not raw_type and d in type_map:
                    raw_type = type_map[d]
                if not raw_type:
                    raw_type = "GIF" if frame_count > 1 else "IMG"
                template_type = str(raw_type)

                # 5. hidden 与 in_random_list
                hidden = bool(data.get("hidden", False))
                if not hidden and isinstance(data.get("metadata"), dict):
                    hidden = bool(data["metadata"].get("hidden", False))

                raw_in_random = data.get("inRandomList")
                if raw_in_random is None:
                    raw_in_random = data.get("in_random_list")
                if raw_in_random is None and isinstance(data.get("metadata"), dict):
                    raw_in_random = data["metadata"].get("inRandomList")
                in_random_list = bool(raw_in_random) if raw_in_random is not None else True

                info = TemplateInfo(
                    name=d,
                    path=os.path.abspath(subdir_path),
                    aliases=aliases,
                    format=fmt,
                    type=template_type,
                    frame_count=frame_count,
                    hidden=hidden,
                    in_random_list=in_random_list,
                    display=display,
                )
                self._templates.append(info)
                self._templates_by_name[d.casefold()] = info

            except Exception as e:
                logger.warning("[警告] 解析模板失败: %s (%s), 异常: %s", d, json_path, e)
                continue

        return len(self._templates)

    def get(self, name: str) -> Optional[TemplateInfo]:
        """Look up the stable directory name without applying alias matching."""
        return self._templates_by_name.get(name.casefold())

    def candidates(self, keyword: str) -> List[TemplateInfo]:
        """Return exact aliases first, otherwise all substring matches."""
        keyword = keyword.strip().casefold()
        if not keyword:
            return []
        exact = []
        partial = []
        for info in self._templates:
            aliases = [alias.casefold() for alias in info.aliases]
            if keyword in aliases:
                exact.append(info)
            elif any(keyword in alias for alias in aliases):
                partial.append(info)
        return exact or partial

    def find(self, key: str) -> Optional[TemplateInfo]:
        """查找模板。

        先忽略大小写与首尾空白精确匹配（目录名 + 全部别名）；
        未命中时做“别名包含 key”模糊匹配，按别名长度升序取最短者；否则返回 None。

        Args:
            key: 搜索关键词。

        Returns:
            命中的 TemplateInfo 实体，未命中返回 None。
        """
        if not key or not isinstance(key, str):
            return None

        target = key.strip().lower()
        if not target:
            return None

        # 1. 忽略大小写与首尾空白精确匹配
        for t in self._templates:
            if t.name.lower() == target:
                return t
            for a in t.aliases:
                if a.lower() == target:
                    return t

        # 2. 模糊匹配：别名包含 key，按别名长度升序取最短者
        matches: List[Tuple[int, int, TemplateInfo]] = []
        for idx, t in enumerate(self._templates):
            matched_lens = [len(a) for a in t.aliases if target in a.lower()]
            if matched_lens:
                matches.append((min(matched_lens), idx, t))

        if matches:
            matches.sort(key=lambda item: (item[0], item[1]))
            return matches[0][2]

        return None

    def random(self) -> Optional[TemplateInfo]:
        """随机选取一个可用于随机列表且未隐藏的模板。

        Returns:
            满足条件的 TemplateInfo 对象，若无可选项则返回 None。
        """
        candidates = [t for t in self._templates if t.in_random_list and not t.hidden]
        if not candidates:
            return None
        return random.choice(candidates)

    def all(self) -> List[TemplateInfo]:
        """获取所有已加载的模板列表。

        Returns:
            TemplateInfo 实体列表副本。
        """
        return list(self._templates)

    def names(self) -> List[str]:
        """获取所有已加载模板的目录名列表。

        Returns:
            模板名称字符串列表。
        """
        return [t.name for t in self._templates]
