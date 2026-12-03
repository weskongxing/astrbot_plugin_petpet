"""Render trusted template placeholders without re-parsing supplied text."""

import re
from typing import Any, Mapping


_TOKENS = re.compile(r"\$\{|\$(?:txt([1-9][0-9]*)\[|(to|from|group|bot)(?![A-Za-z0-9_]))")
_BRACE_TOKENS = re.compile(r"\$\{|}")
_LEGACY_DEFAULTS = {"to": "你", "from": "我", "group": "本群", "bot": "机娘"}


def resolve_text(
    pattern: str, values: Mapping[str, Any], *, legacy: bool = False, greedy: bool = False,
) -> str:
    parts = []
    cursor = 0
    for match in _TOKENS.finditer(pattern):
        if match.start() < cursor:
            continue
        parts.append(pattern[cursor:match.start()])
        end = match.end()
        index, name = match.groups()
        if match.group() == "${":
            depth = 1
            for token in _BRACE_TOKENS.finditer(pattern, end):
                depth += 1 if token.group() == "${" else -1
                if depth == 0:
                    key, _, default = pattern[end:token.start()].partition(":")
                    value = values.get(key.strip())
                    fallback = default.removeprefix("-")
                    parts.append(str(value) if value else resolve_text(fallback, values, legacy=legacy))
                    end = token.end()
                    break
            else:
                parts.append(match.group())
        elif legacy and index:
            closing = pattern.find("]", end)
            if closing == -1:
                parts.append(match.group())
            else:
                key = "raw" if greedy else f"txt{index}"
                greedy = False
                value = values.get(key)
                default = pattern[end:closing]
                parts.append(str(value) if value else resolve_text(default, values, legacy=True))
                end = closing + 1
        elif legacy and name:
            parts.append(str(values.get(name) or _LEGACY_DEFAULTS[name]))
        else:
            parts.append(match.group())
        cursor = end
    parts.append(pattern[cursor:])
    return "".join(parts)
