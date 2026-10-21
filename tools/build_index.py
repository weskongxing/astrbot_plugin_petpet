"""构建模板索引文件脚本。

扫描素材目录，通过 petpet.registry 生成标准化索引文件 templates.json。
"""

import argparse
from datetime import datetime, timezone
import json
import os
import sys

# 确保工程根目录可被 Python 检索
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from petpet.dispatch import strip_emoji
from petpet.registry import Registry


def build_index(data_dir: str, out_path: str) -> None:
    """扫描指定素材目录并将模板索引写入目标 JSON 文件。

    Args:
        data_dir: 素材模板根目录。
        out_path: 输出 JSON 文件路径。
    """
    reg = Registry(data_dir=data_dir)
    count = reg.load()
    templates = reg.all()

    # 按 name 排序
    templates.sort(key=lambda t: t.name)

    items = []
    for t in templates:
        items.append({
            "name": t.name,
            "format": t.format,
            "type": t.type,
            "aliases": [a for a in (strip_emoji(x) for x in t.aliases) if a],
            "display": t.display,
            "frame_count": t.frame_count,
            "hidden": t.hidden,
        })

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(items),
        "templates": items,
    }

    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"[完成] 成功构建模板索引，总计: {len(items)} 个模板")
    print(f"[完成] 输出文件: {os.path.abspath(out_path)}")
    print("[信息] 前 5 条模板示例:")
    for item in items[:5]:
        print(f"  - {item['name']} ({item['format']}, {item['type']}): 别名={item['aliases']}, display={item['display']}, 帧数={item['frame_count']}, hidden={item['hidden']}")


def main() -> None:
    """命令行主入口。"""
    default_data_dir = os.path.abspath(
        os.path.join(SCRIPT_DIR, "..", "data", "xmmt.dituon.petpet")
    )
    default_out_path = os.path.abspath(
        os.path.join(SCRIPT_DIR, "..", "data", "templates.json")
    )

    parser = argparse.ArgumentParser(description="构建 petpet 模板索引文件")
    parser.add_argument("--data-dir", default=default_data_dir, help="模板素材根目录路径")
    parser.add_argument("--out", default=default_out_path, help="输出 JSON 目标路径")
    args = parser.parse_args()

    build_index(data_dir=args.data_dir, out_path=args.out)


if __name__ == "__main__":
    main()
