from __future__ import annotations

from triewubi.generated.ids import parse_top_components



def match_radicals(char: str, stem: str, decomposition: str, decompositions: dict, key_radicals: dict, override_radicals: dict) -> dict:
    if (len(stem) == 0):
        return {}
    result = {}
    for pos in override_radicals:
        radical = override_radicals[pos]
        if (pos < len(stem)):
            key = stem[pos]
            if (not key in result):
                result[key] = {}
            result[key][radical] = True
    if (len(stem) >= 4):
        all_same = True
        first = stem[0]
        i = 1
        while (i < len(stem)):
            if (stem[i] != first):
                all_same = False
                break
            i += 1
        if (all_same):
            key = stem[0]
            kr = key_radicals[key] if (key in key_radicals) else {}
            if (char in kr):
                s = {}
                s[char] = True
                result[key] = s
            return result
    if (len(decomposition) == 0):
        i = 0
        while (i < len(stem)):
            key = stem[i]
            kr = key_radicals[key] if (key in key_radicals) else {}
            if (char in kr):
                if (not key in result):
                    result[key] = {}
                result[key][char] = True
            i += 1
        return result
    components = parse_top_components(decomposition)
    if (len(components) == 0):
        return result
    i = 0
    while (i < len(components)):
        if (i >= len(stem)):
            break
        comp = components[i]
        key = stem[i]
        kr = key_radicals[key] if (key in key_radicals) else {}
        if (comp in kr):
            if (not key in result):
                result[key] = {}
            result[key][comp] = True
            i += 1
            continue
        sub_components: list[str]
        if (len(comp) > 1):
            sub_components = parse_top_components(comp)
        else:
            sub_components = []
        if (len(sub_components) == 0):
            comp_decomp = decompositions[comp] if (comp in decompositions) else ""
            if (len(comp_decomp) > 0):
                sub_components = parse_top_components(comp_decomp)
        _ = 0
        while (_ < len(sub_components)):
            sub = sub_components[_]
            _ += 1
            if (sub in kr):
                if (not key in result):
                    result[key] = {}
                result[key][sub] = True
                break
        i += 1
    return result
