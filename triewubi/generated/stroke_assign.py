from __future__ import annotations

import functools
import math
from triewubi.generated.ids import parse_top_components



def split_strokes_to_keys(stroke_indices: list[int], keys: list[int]) -> dict:
    result = {}
    _ = 0
    while (_ < len(stroke_indices)):
        si = stroke_indices[_]
        _ += 1
        result[si] = []
    n_strokes = len(stroke_indices)
    n_keys = len(keys)
    if (n_strokes == 0):
        return result
    if (n_keys >= n_strokes):
        ki_idx = 0
        while (ki_idx < n_keys):
            si_idx = int(min(int(ki_idx * n_strokes / n_keys), n_strokes - 1))
            result[stroke_indices[si_idx]].append(keys[ki_idx])
            ki_idx += 1
    else:
        j = 0
        while (j < n_strokes):
            ki = int(min(int(j * n_keys / n_strokes), n_keys - 1))
            result[stroke_indices[j]].append(keys[ki])
            j += 1
    return result



def _is_key_face(stem: str) -> bool:
    if (len(stem) != 4):
        return False
    ch = stem[0]
    i = 1
    while (i < 4):
        if (stem[i] != ch):
            return False
        i += 1
    return True



def id_code_keys(stem: str, n_components: int) -> dict:
    result = {}
    if (len(stem) == 0 or n_components <= 0 or n_components >= len(stem)):
        return result
    i = n_components
    while (i < len(stem)):
        result[i] = True
        i += 1
    return result



def leaf_radical_count(comp_str: str, decompositions: dict | None, max_depth: int) -> int:
    if (max_depth <= 0 or decompositions == None):
        return 1
    if (len(comp_str) == 1):
        decomp = decompositions[comp_str] if (comp_str in decompositions) else ""
        if (len(decomp) > 0 and decomp != "？"):
            sub = parse_top_components(decomp)
            if (len(sub) > 1):
                total = 0
                _ = 0
                while (_ < len(sub)):
                    s = sub[_]
                    _ += 1
                    total += leaf_radical_count(s, decompositions, max_depth - 1)
                return total
        return 1
    sub = parse_top_components(comp_str)
    if (len(sub) > 1):
        total = 0
        _ = 0
        while (_ < len(sub)):
            s = sub[_]
            _ += 1
            total += leaf_radical_count(s, decompositions, max_depth - 1)
        return total
    return 1



def per_component_leaf_counts(components: list[str], decompositions: dict | None, stem_len: int) -> list[int]:
    counts = []
    _ = 0
    while (_ < len(components)):
        c = components[_]
        _ += 1
        counts.append(leaf_radical_count(c, decompositions, 3))
    total = 0
    _ = 0
    while (_ < len(counts)):
        ct = counts[_]
        _ += 1
        total += ct
    if (total > stem_len):
        counts = []
        i = 0
        while (i < len(components)):
            counts.append(1)
            i += 1
    return counts



def assign_strokes_to_keys(matches: list[list[int] | None], key_indices: list[int], num_strokes: int, stem: str, decompositions: dict | None, decomposition: str) -> list[list[int] | None]:
    if (len(key_indices) == 0):
        result = []
        i = 0
        while (i < num_strokes):
            result.append(None)
            i += 1
        return result
    if (_is_key_face(stem)):
        result = []
        i = 0
        while (i < num_strokes):
            result.append([key_indices[0]])
            i += 1
        return result
    top_components = {}
    _ = 0
    while (_ < len(matches)):
        m = matches[_]
        _ += 1
        if (m != None and len(m) > 0):
            top_components[m[0]] = True
    has_any = False
    for _ in top_components:
        has_any = True
        break
    if (not has_any):
        all_strokes = []
        i = 0
        while (i < num_strokes):
            all_strokes.append(i)
            i += 1
        stroke_key_map = split_strokes_to_keys(all_strokes, key_indices)
        result = []
        i = 0
        while (i < num_strokes):
            result.append(stroke_key_map[i] if (i in stroke_key_map) else None)
            i += 1
        return result
    sorted_components = []
    for k in top_components:
        sorted_components.append(k)
    sorted_components.sort(key=functools.cmp_to_key(_compare_ints))
    n_comp = len(sorted_components)
    comp_names = []
    if (decompositions != None and len(decomposition) > 0):
        comp_names = parse_top_components(decomposition)
    leaf_counts: list[int]
    if (len(comp_names) > 0 and len(comp_names) == n_comp):
        leaf_counts = per_component_leaf_counts(comp_names, decompositions, len(stem))
    else:
        leaf_counts = []
        i = 0
        while (i < n_comp):
            leaf_counts.append(1)
            i += 1
    total_leaves = 0
    _ = 0
    while (_ < len(leaf_counts)):
        lc = leaf_counts[_]
        _ += 1
        total_leaves += lc
    id_positions = id_code_keys(stem, total_leaves)
    radical_keys = []
    pos = 0
    while (pos < len(key_indices)):
        if (not pos in id_positions):
            radical_keys.append(key_indices[pos])
        pos += 1
    if (len(radical_keys) == 0):
        radical_keys = list(key_indices)
    num_radical_keys = len(radical_keys)
    comp_keys = {}
    key_cursor = 0
    i = 0
    while (i < n_comp):
        comp_idx = sorted_components[i]
        if (i < n_comp - 1):
            nk = int(max(1, int(leaf_counts[i] * num_radical_keys / total_leaves)))
            nk = int(min(nk, num_radical_keys - key_cursor - (n_comp - 1 - i)))
            nk = int(max(1, nk))
            comp_keys[comp_idx] = radical_keys[key_cursor:key_cursor + nk]
            key_cursor += nk
        else:
            comp_keys[comp_idx] = radical_keys[key_cursor:]
        i += 1
    comp_strokes = {}
    _ = 0
    while (_ < len(sorted_components)):
        c = sorted_components[_]
        _ += 1
        comp_strokes[c] = []
    si = 0
    while (si < num_strokes):
        match_ = matches[si] if (si < len(matches)) else None
        if (match_ != None and len(match_) > 0):
            comp_idx = match_[0]
            if (comp_idx in comp_strokes):
                comp_strokes[comp_idx].append(si)
        si += 1
    stroke_key_map = {}
    ci = 0
    while (ci < len(sorted_components)):
        comp_idx = sorted_components[ci]
        ks = comp_keys[comp_idx]
        strokes = comp_strokes[comp_idx]
        if (len(ks) <= 1 or len(strokes) == 0):
            key = ks[0] if (len(ks) > 0) else key_indices[len(key_indices) - 1]
            si2 = 0
            while (si2 < len(strokes)):
                stroke_key_map[strokes[si2]] = [key]
                si2 += 1
        else:
            sub_groups = subdivide_component(comp_idx, strokes, matches, len(ks))
            sub_keys = []
            for sk in sub_groups:
                sub_keys.append(sk)
            sub_keys.sort(key=functools.cmp_to_key(_compare_tuple_keys))
            if (len(sub_keys) >= len(ks)):
                gi = 0
                while (gi < len(sub_keys)):
                    ki = int(min(gi, len(ks) - 1))
                    group_strokes = sub_groups[sub_keys[gi]]
                    gs = 0
                    while (gs < len(group_strokes)):
                        stroke_key_map[group_strokes[gs]] = [ks[ki]]
                        gs += 1
                    gi += 1
            else:
                split_result = split_strokes_to_keys(strokes, ks)
                si3 = 0
                while (si3 < len(strokes)):
                    if (strokes[si3] in split_result):
                        value = split_result[strokes[si3]]
                        stroke_key_map[strokes[si3]] = value
                    si3 += 1
        ci += 1
    result = []
    i = 0
    while (i < num_strokes):
        result.append(stroke_key_map[i] if (i in stroke_key_map) else None)
        i += 1
    return result



def subdivide_component(comp_idx: int, strokes: list[int], matches: list[list[int] | None], n_keys: int) -> dict:
    best = {}
    depth = 2
    max_depth = 5
    while (depth <= max_depth):
        groups = {}
        _ = 0
        while (_ < len(strokes)):
            si = strokes[_]
            _ += 1
            m = matches[si] if (si < len(matches)) else None
            key: str
            if (m != None and len(m) >= depth):
                key = _serialize_tuple(m, depth)
            elif (m != None):
                key = _serialize_tuple(m, len(m))
            else:
                key = str(comp_idx)
            if (not key in groups):
                groups[key] = []
            groups[key].append(si)
        best = groups
        count = 0
        for _ in groups:
            count += 1
        if (count >= n_keys):
            break
        depth += 1
    return best



def _compare_ints(a: int, b: int) -> int:
    return a - b



def _compare_tuple_keys(a: str, b: str) -> int:
    parts_a = a.split(",")
    parts_b = b.split(",")
    min_len = int(min(len(parts_a), len(parts_b)))
    idx = 0
    while (idx < min_len):
        va = int(parts_a[idx])
        vb = int(parts_b[idx])
        if (va != vb):
            return va - vb
        idx += 1
    return len(parts_a) - len(parts_b)



def _serialize_tuple(arr: list[int], count: int) -> str:
    parts = []
    i = 0
    while (i < count):
        parts.append(str(arr[i]))
        i += 1
    return ",".join(parts)



def inherit_neighbors(assignments: list[list[int] | None]) -> list[list[int] | None]:
    result = list(assignments)
    i = 0
    while (i < len(result)):
        if (result[i] == None):
            val = None
            j = i + 1
            while (j < len(result)):
                if (result[j] != None):
                    val = result[j]
                    break
                j += 1
            if (val == None):
                j = i - 1
                while (j >= 0):
                    if (result[j] != None):
                        val = result[j]
                        break
                    j -= 1
            result[i] = val
        i += 1
    return result



def expand_active_by_component(assignments: list[list[int] | None], matches: list[list[int] | None], active_stem_positions: list[int], active_color_indices: list[int]) -> dict:
    pos_to_color = {}
    idx = 0
    while (idx < len(active_stem_positions)):
        pos_to_color[active_stem_positions[idx]] = active_color_indices[idx]
        idx += 1
    pos_to_comp = {}
    i = 0
    while (i < len(assignments)):
        a = assignments[i]
        if (a != None):
            _ = 0
            while (_ < len(a)):
                ki = a[_]
                _ += 1
                if (not ki in pos_to_comp):
                    m = matches[i] if (i < len(matches)) else None
                    if (m != None and len(m) > 0):
                        pos_to_comp[ki] = m[0]
                    else:
                        pos_to_comp[ki] = None
        i += 1
    comp_to_color = {}
    for pos in pos_to_color:
        if (pos in pos_to_comp):
            comp = pos_to_comp[pos]
            if (comp != None and not comp in comp_to_color):
                comp_to_color[comp] = pos_to_color[pos]
    expanded = {}
    for pos in pos_to_color:
        expanded[pos] = pos_to_color[pos]
    for pos in pos_to_comp:
        if (not pos in expanded):
            comp = pos_to_comp[pos]
            if (comp != None and comp in comp_to_color):
                expanded[pos] = comp_to_color[comp]
    return expanded
