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
    temp_bool: bool
    this1 = _IDS_ARITY
    temp_bool = ch in this1
    if (temp_bool):
        temp_maybe_number: int | None
        this1 = _IDS_ARITY
        temp_maybe_number = this1[ch]
        arity = temp_maybe_number
        pos = start + 1
        children = []
        i = 0
        while (i < arity):
            sub = parse_ids_subtree(chars, pos)
            children.append(sub[0])
            pos = sub[1]
            i += 1
        joined = ""
        _g = 0
        while (_g < len(children)):
            c = children[_g]
            _g += 1
            joined += c
        return (ch + joined, pos)
    return (ch, start + 1)



def parse_top_components(decomposition: str) -> list[str]:
    if (len(decomposition) == 0):
        return []
    chars = split_chars(decomposition)
    temp_bool: bool
    this1 = _IDS_ARITY
    temp_bool = chars[0] in this1
    if (not temp_bool):
        return [decomposition]
    temp_maybe_number: int | None
    this1 = _IDS_ARITY
    temp_maybe_number = this1[chars[0]]
    arity = temp_maybe_number
    pos = 1
    components = []
    i = 0
    while (i < arity):
        sub = parse_ids_subtree(chars, pos)
        components.append(sub[0])
        pos = sub[1]
        i += 1
    return components
