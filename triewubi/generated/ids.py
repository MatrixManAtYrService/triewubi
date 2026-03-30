from __future__ import annotations

_IDS_ARITY: dict[str, int] = {
    "⿰": 2, "⿱": 2, "⿴": 2, "⿵": 2, "⿶": 2, "⿷": 2,
    "⿸": 2, "⿹": 2, "⿺": 2, "⿻": 2, "⿲": 3, "⿳": 3,
}



def split_chars(s: str) -> list[str]:
    result = []
    i = 0
    while (i < len(s)):
        code = ord(s[i])
        if (code >= 55296 and code <= 56319 and i + 1 < len(s)):
            result.append(s[i:i + 2])
            i += 2
        else:
            result.append(s[i])
            i += 1
    return result



def parse_ids_subtree(chars: list[str], start: int) -> tuple:
    if (start >= len(chars)):
        return ("", start)
    ch = chars[start]
    if (ch in _IDS_ARITY):
        arity = _IDS_ARITY[ch]
        pos = start + 1
        children = []
        i = 0
        while (i < arity):
            sub = parse_ids_subtree(chars, pos)
            children.append(sub[0])
            pos = sub[1]
            i += 1
        joined = ""
        _ = 0
        while (_ < len(children)):
            c = children[_]
            _ += 1
            joined += c
        return (ch + joined, pos)
    return (ch, start + 1)



def parse_top_components(decomposition: str) -> list[str]:
    if (len(decomposition) == 0):
        return []
    chars = split_chars(decomposition)
    if (not chars[0] in _IDS_ARITY):
        return [decomposition]
    arity = _IDS_ARITY[chars[0]]
    pos = 1
    components = []
    i = 0
    while (i < arity):
        sub = parse_ids_subtree(chars, pos)
        components.append(sub[0])
        pos = sub[1]
        i += 1
    return components
