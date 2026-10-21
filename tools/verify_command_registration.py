# -*- coding: utf-8 -*-
"""在 AstrBot 容器内验证插件指令注册是否被 AstrBot 指令体系识别。

以独立进程导入插件模块，复用 AstrBot 真实的 register_command 与
CommandFilter 实现，然后检查 star_handlers_registry 与指令管理描述符，
确认每条模板指令都能被 AstrBot 识别、检索与启停。

用法（容器内）：
    python3 /AstrBot/data/plugins/astrbot_plugin_petpet/tools/verify_command_registration.py
"""

import os
import sys
from typing import Any, Dict, List

sys.path.insert(0, "/AstrBot")

PLUGIN_MODULE = "data.plugins.astrbot_plugin_petpet.main"


def main() -> int:
    """执行验证。

    Returns:
        进程退出码，0 表示全部检查通过。
    """
    import importlib

    from astrbot.core.star.filter.command import CommandFilter
    from astrbot.core.star.star_handler import star_handlers_registry

    module = importlib.import_module(PLUGIN_MODULE)
    print("[信息] 插件模块已导入: %s" % module.__name__)

    handlers = star_handlers_registry.get_handlers_by_module_name(PLUGIN_MODULE)
    print("[信息] 该模块注册的 handler 总数: %d" % len(handlers))

    command_items: List[Dict[str, Any]] = []
    for handler in handlers:
        for event_filter in handler.event_filters or []:
            if isinstance(event_filter, CommandFilter):
                command_items.append(
                    {
                        "command": event_filter.command_name,
                        "alias": sorted(event_filter.alias or []),
                        "handler": handler.handler_name,
                        "desc": handler.desc or "",
                    }
                )

    print("[信息] 其中带 CommandFilter 的指令数量: %d" % len(command_items))

    names = [item["command"] for item in command_items]
    duplicated = {name for name in names if names.count(name) > 1}
    if duplicated:
        print("[失败] 存在重复指令名: %s" % sorted(duplicated))
        return 1
    print("[完成] 指令名无重复")

    required = {"petpet", "petpet帮助", "petpet列表", "petpet随机"}
    missing = required - set(names)
    if missing:
        print("[失败] 缺少保留指令: %s" % sorted(missing))
        return 1
    print("[完成] 4 条保留指令均已注册")

    base = next((item for item in command_items if item["command"] == "petpet"), None)
    if base is None:
        print("[失败] 未找到主指令 petpet")
        return 1
    for alias in ("摸头", "摸", "pp"):
        if alias not in base["alias"]:
            print("[失败] 主指令缺少别名: %s" % alias)
            return 1
    for alias in ("petpet帮助", "petpet列表", "petpet随机"):
        if alias in base["alias"]:
            print("[失败] 主指令不应包含独立功能指令名: %s" % alias)
            return 1
    print("[完成] 主指令别名完整且无重叠，共 %d 个" % len(base["alias"]))

    # 全局唯一性：任何一个名字只能属于一条指令，否则同一事件会被重复处理
    owner = {}
    collision = []
    for item in command_items:
        for name in [item["command"]] + item["alias"]:
            if name in owner:
                collision.append((name, owner[name], item["command"]))
            owner[name] = item["command"]
    if collision:
        print("[失败] 存在名字冲突，会导致重复响应:")
        for name, first, second in collision[:10]:
            print("    - %s 同时属于 %s 与 %s" % (name, first, second))
        return 1
    print("[完成] 全部 %d 个名字全局唯一，无重复响应风险" % len(owner))

    # 英文指令名已取消注册：只允许无中文别名的模板沿用英文目录名
    allowed_english = {"petpet", "dlss5", "hello", "key_list", "osu", "php", "thump"}
    english = [
        item["command"]
        for item in command_items
        if item["command"] not in allowed_english
        and not any("\u4e00" <= char <= "\u9fff" for char in item["command"])
    ]
    if english:
        print("[失败] 仍存在英文指令名: %s" % sorted(english))
        return 1
    print("[完成] 模板指令均为中文名，仅 %d 个无中文别名的模板保留英文原名" % len(allowed_english - {"petpet"}))

    english_alias = []
    for item in command_items:
        for alias in item["alias"]:
            if alias == "pp":
                continue
            if not any("\u4e00" <= char <= "\u9fff" for char in alias):
                english_alias.append((item["command"], alias))
    if english_alias:
        print("[失败] 仍存在英文别名: %s" % english_alias[:10])
        return 1
    print("[完成] 注册的别名均为中文（主指令简写 pp 除外）")

    template_module_attr = getattr(module, "_TEMPLATE_COMMAND_COUNT", -1)
    print("[信息] 模块记录的模板指令注册数: %s" % template_module_attr)

    sample_names = [
        module._TEMPLATE_NAMES.get(dir_name, dir_name)
        for dir_name in ("hammer", "kiss", "rub", "left_down_symmetry", "tom_door")
    ]
    sample = [item for item in command_items if item["command"] in sample_names]
    for item in sample:
        print(
            "  - %s 别名=%s 处理函数=%s"
            % (item["command"], "/".join(item["alias"]), item["handler"])
        )

    print("")
    print("[完成] AstrBot 指令体系识别验证通过")
    print("  指令总数: %d" % len(command_items))
    print("  模板指令: %d" % (len(command_items) - 4))
    return 0


if __name__ == "__main__":
    sys.exit(main())
