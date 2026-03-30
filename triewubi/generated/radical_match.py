from __future__ import annotations

from triewubi.generated.ids import parse_top_components



def match_radicals(char: str, stem: str, decomposition: str, decompositions: dict, key_radicals: dict, override_radicals: dict) -> dict:
    if (len(stem) == 0):
        return {}
    result = {}
    for pos2 in override_radicals:
        radical = override_radicals[pos2]
        if (pos2 < len(stem)):
            key = stem[pos2]
            if (not key in result):
                value = {}
                result[key] = value
            this1 = result[key]
            this1[radical] = True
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
            temp_maybe_map: dict[str, bool] | None
            if (key in key_radicals):
                temp_maybe_map = key_radicals[key]
            else:
                temp_maybe_map = {}
            kr = temp_maybe_map
            if (char in kr):
                s = {}
                s[char] = True
                result[key] = s
            return result
    if (len(decomposition) == 0):
        i = 0
        while (i < len(stem)):
            key = stem[i]
            temp_maybe_map1: dict[str, bool] | None
            if (key in key_radicals):
                temp_maybe_map1 = key_radicals[key]
            else:
                temp_maybe_map1 = {}
            kr = temp_maybe_map1
            if (char in kr):
                if (not key in result):
                    value = {}
                    result[key] = value
                this1 = result[key]
                this1[char] = True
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
        temp_maybe_map2: dict[str, bool] | None
        if (key in key_radicals):
            temp_maybe_map2 = key_radicals[key]
        else:
            temp_maybe_map2 = {}
        kr = temp_maybe_map2
        if (comp in kr):
            if (not key in result):
                value = {}
                result[key] = value
            this1 = result[key]
            this1[comp] = True
            i += 1
            continue
        sub_components: list[str]
        if (len(comp) > 1):
            sub_components = parse_top_components(comp)
        else:
            sub_components = []
        if (len(sub_components) == 0):
            temp_maybe_string: str | None
            if (comp in decompositions):
                temp_maybe_string = decompositions[comp]
            else:
                temp_maybe_string = ""
            comp_decomp = temp_maybe_string
            if (len(comp_decomp) > 0):
                sub_components = parse_top_components(comp_decomp)
        _g = 0
        while (_g < len(sub_components)):
            sub = sub_components[_g]
            _g += 1
            if (sub in kr):
                if (not key in result):
                    value = {}
                    result[key] = value
                this1 = result[key]
                this1[sub] = True
                break
        i += 1
    return result
