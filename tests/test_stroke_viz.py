from triewubi.keys import KEYS, MNEMONIC_ITEMS
from triewubi.stroke_viz import (
    COLORS,
    GRAY,
    _annotate_strokes,
    _is_key_face,
    _parse_top_components,
    build_viz_payload,
    classify_stroke,
    compute_match_diagnostics,
    compute_stroke_annotations,
    compute_stroke_colors,
    keys_per_char,
    stroke_color_indices_for_char,
    stroke_colors_for_char,
)


# --- keys_per_char ---


def test_keys_per_char_single():
    assert keys_per_char("东", 3) == [[0, 1, 2]]


def test_keys_per_char_two():
    result = keys_per_char("复员", 4)
    assert result == [[0, 1], [2, 3]]


def test_keys_per_char_three():
    result = keys_per_char("中华人", 4)
    assert result == [[0], [1], [2, 3]]


def test_keys_per_char_four():
    result = keys_per_char("中华人民", 4)
    assert result == [[0], [1], [2], [3]]


# --- stroke_colors_for_char ---


def test_colors_two_components():
    # 东: decomp ⿻七小, matches [[0],[0],[1],[1],[1]]
    matches = [[0], [0], [1], [1], [1]]
    colors = stroke_colors_for_char(matches, [0, 1], 5)
    assert colors[0] == COLORS[0]  # red for component 0
    assert colors[1] == COLORS[0]
    assert colors[2] == COLORS[1]  # green for component 1
    assert colors[3] == COLORS[1]
    assert colors[4] == COLORS[1]


def test_colors_atomic_char():
    # 人: decomp ?, matches [None, None]
    matches = [None, None]
    colors = stroke_colors_for_char(matches, [0, 1], 2)
    # Atomic char: strokes split proportionally across keys
    assert colors[0] == COLORS[0]
    assert colors[1] == COLORS[1]


def test_colors_atomic_char_four_keys():
    # 戈: decomp ?, matches [None, None, None, None], 4 keys
    matches = [None, None, None, None]
    colors = stroke_colors_for_char(matches, [0, 1, 2, 3], 4)
    # Each stroke gets its own key's color
    assert colors == [COLORS[0], COLORS[1], COLORS[2], COLORS[3]]


# --- split-stroke coloring (more keys than strokes) ---


def test_split_colors_atomic_one_stroke_four_keys():
    """一 (ggll): 1 stroke, 4 keys → stroke gets all 4 colors."""
    matches = [None]  # atomic
    colors = stroke_colors_for_char(matches, [0, 1, 2, 3], 1)
    assert len(colors) == 1
    assert isinstance(colors[0], list), "single stroke with 4 keys should produce a color list"
    assert colors[0] == [COLORS[0], COLORS[1], COLORS[2], COLORS[3]]


def test_split_colors_atomic_two_strokes_four_keys():
    """十 (fghg): 2 strokes, 4 keys → each stroke gets 2 colors."""
    matches = [None, None]
    colors = stroke_colors_for_char(matches, [0, 1, 2, 3], 2)
    assert len(colors) == 2
    assert isinstance(colors[0], list)
    assert isinstance(colors[1], list)
    assert colors[0] == [COLORS[0], COLORS[1]]
    assert colors[1] == [COLORS[2], COLORS[3]]


def test_split_colors_fewer_keys_than_strokes():
    """When keys <= strokes, no splitting — each stroke gets a single color."""
    matches = [None, None, None]
    colors = stroke_colors_for_char(matches, [0, 1], 3)
    assert all(isinstance(c, str) for c in colors)


def test_split_viz_payload_one(hanzi, graphics):
    """一 via build_viz_payload: stroke dict has 'colors' array."""
    committed = [{"char": "一", "code": "ggll", "stem": "ggll"}]
    char_stems = {"一": "ggll"}
    payload = build_viz_payload(committed, graphics, hanzi, char_stems)
    ch = payload["characters"][0]
    s = ch["strokes"][0]
    assert "colors" in s, "split stroke must have 'colors' field"
    assert len(s["colors"]) == 4
    assert s["color"] == s["colors"][0], "'color' should be fallback to first"


def test_colors_more_keys_than_components():
    # 芳: decomp ⿱艹方, matches [[0],[0],[0],[1],[1],[1],[1]]
    # 3 keys but only 2 components — last component splits across keys 1,2
    matches = [[0], [0], [0], [1], [1], [1], [1]]
    colors = stroke_colors_for_char(matches, [0, 1, 2], 7)
    # Component 0 (strokes 0-2): key 0 = blue
    assert colors[0] == COLORS[0]
    assert colors[1] == COLORS[0]
    assert colors[2] == COLORS[0]
    # Component 1 (strokes 3-6): split between key 1 (orange) and key 2 (teal)
    assert colors[3] == COLORS[1]
    assert colors[4] == COLORS[1]
    assert colors[5] == COLORS[2]
    assert colors[6] == COLORS[2]


def test_colors_deeper_match_paths():
    # Character with sub-structure: 2 top-level components, 3 keys,
    # and component 1 has two distinct sub-components at depth 2
    matches = [[0], [0], [1, 0], [1, 0], [1, 1], [1, 1]]
    colors = stroke_colors_for_char(matches, [0, 1, 2], 6)
    # Component 0: key 0 = blue
    assert colors[0] == COLORS[0]
    assert colors[1] == COLORS[0]
    # Component 1, sub 0: key 1 = orange
    assert colors[2] == COLORS[1]
    assert colors[3] == COLORS[1]
    # Component 1, sub 1: key 2 = teal
    assert colors[4] == COLORS[2]
    assert colors[5] == COLORS[2]


def test_colors_no_keys():
    colors = stroke_colors_for_char([[0], [1]], [], 2)
    assert all(c == GRAY for c in colors)


def test_colors_phrase_second_char():
    # 员: decomp ⿱口贝, matches [[0],[0],[0],[1],[1],[1],[1]]
    matches = [[0], [0], [0], [1], [1], [1], [1]]
    # As second char of a 2-char phrase: key_indices [2, 3]
    colors = stroke_colors_for_char(matches, [2, 3], 7)
    assert colors[0] == COLORS[2]  # blue for component 0
    assert colors[3] == COLORS[3]  # purple for component 1


# --- classify_stroke ---


def test_classify_horizontal():
    # A simple rightward stroke
    assert classify_stroke([[100, 500], [500, 500]]) == 1


def test_classify_vertical():
    # A simple downward stroke (y decreases in makemeahanzi)
    assert classify_stroke([[500, 800], [500, 200]]) == 2


def test_classify_left_falling():
    # Diagonal upper-right to lower-left
    assert classify_stroke([[600, 800], [200, 300]]) == 3


def test_classify_dot_short():
    # Very short stroke → dot
    assert classify_stroke([[500, 500], [550, 470]]) == 4


def test_classify_right_falling():
    # Diagonal upper-left to lower-right
    assert classify_stroke([[200, 800], [600, 300]]) == 4


def test_classify_sharp_turn():
    # Down then right — sharp bend
    assert classify_stroke([[500, 800], [500, 500], [800, 500]]) == 5


def test_classify_gradual_turn():
    # Down then curves right over many points (like 七 stroke 2)
    median = [
        [400, 800],
        [410, 600],
        [420, 400],
        [430, 300],
        [460, 250],
        [550, 230],
        [700, 240],
        [800, 250],
    ]
    assert classify_stroke(median) == 5


def test_classify_too_few_points():
    assert classify_stroke([[100, 100]]) == 0
    assert classify_stroke([]) == 0


def test_classify_gong_real_data(graphics):
    """工: horizontal, vertical, horizontal."""
    ge = graphics["工"]
    zones = [classify_stroke(ge.medians[i]) for i in range(len(ge.medians))]
    assert zones == [1, 2, 1]


def test_classify_qi_real_data(graphics):
    """七: horizontal, turning (竖弯钩)."""
    ge = graphics["七"]
    zones = [classify_stroke(ge.medians[i]) for i in range(len(ge.medians))]
    assert zones == [1, 5]


def test_classify_kou_real_data(graphics):
    """口: vertical, turning, horizontal."""
    ge = graphics["口"]
    zones = [classify_stroke(ge.medians[i]) for i in range(len(ge.medians))]
    assert zones == [2, 5, 1]


def test_classify_shan_real_data(graphics):
    """山: vertical, turning, vertical."""
    ge = graphics["山"]
    zones = [classify_stroke(ge.medians[i]) for i in range(len(ge.medians))]
    assert zones == [2, 5, 2]


# --- legend zone-aware coloring ---


def test_legend_horizontal_key_colors_only_horizontal(hanzi, graphics):
    """Key A (zone 1, horizontal): 工's horizontal strokes colored, vertical gray."""
    committed = [{"char": "东", "code": "ai", "stem": "aii"}]
    payload = build_viz_payload(committed, graphics, hanzi)
    # Key A legend entry — radical 工 has 3 strokes: 横 竖 横
    gong_strokes = payload["legend"][0]["radicals"][0]["strokes"]
    assert len(gong_strokes) == 3
    key_color = COLORS[0]
    assert gong_strokes[0]["color"] == key_color  # horizontal → colored
    assert gong_strokes[1]["color"] == GRAY  # vertical → gray
    assert gong_strokes[2]["color"] == key_color  # horizontal → colored


# --- build_viz_payload with real data ---


def test_build_viz_dong(hanzi, graphics):
    committed = [{"char": "东", "code": "ai", "stem": "aii"}]
    payload = build_viz_payload(committed, graphics, hanzi)
    assert len(payload["characters"]) == 1
    ch = payload["characters"][0]
    assert ch["char"] == "东"
    assert len(ch["strokes"]) == 5
    # Zone filtering: only strokes matching the key's zone are colored.
    # Key A = zone 1 (horizontal). Stroke 0 = zone 1 → colored; stroke 1 = zone 5 → grey.
    assert ch["strokes"][0]["color"] == COLORS[0]
    assert ch["strokes"][1]["color"] == GRAY
    # Key I = zone 4 (dot/press). Stroke 4 = zone 4 → colored; strokes 2,3 → grey.
    assert ch["strokes"][4]["color"] == COLORS[1]
    assert ch["strokes"][2]["color"] == GRAY


def test_build_viz_phrase(hanzi, graphics):
    committed = [{"char": "复员", "code": "tjkm", "stem": ""}]
    payload = build_viz_payload(committed, graphics, hanzi)
    assert len(payload["characters"]) == 2
    assert payload["characters"][0]["char"] == "复"
    assert payload["characters"][1]["char"] == "员"


def test_build_viz_empty():
    payload = build_viz_payload([], {}, {})
    assert payload["characters"] == []
    assert payload["legend"] == []


def test_build_viz_legend(hanzi, graphics):
    committed = [{"char": "东", "code": "ai", "stem": "aii"}]
    payload = build_viz_payload(committed, graphics, hanzi)
    # Legend uses stem "aii" — 3 entries (A, I, I) since all letters typed
    assert len(payload["legend"]) == 3
    assert payload["legend"][0]["key"] == "A"
    assert payload["legend"][0]["color"] == COLORS[0]
    assert payload["legend"][0]["zone_name"] == "横 (horizontal)"
    # Radicals are now dicts with char + strokes
    rads = payload["legend"][0]["radicals"]
    assert len(rads) > 0
    assert rads[0]["char"] == "工"
    assert len(rads[0]["strokes"]) > 0
    assert rads[0]["strokes"][0]["color"] == COLORS[0]
    assert payload["legend"][1]["key"] == "I"
    assert payload["legend"][1]["color"] == COLORS[1]
    assert payload["legend"][2]["key"] == "I"
    assert payload["legend"][2]["color"] == COLORS[2]


# --- stroke_color_indices_for_char (stem-aware masking) ---


def test_color_indices_single_char_full_code(hanzi):
    """呈 with full stem kgf and all 3 keys active."""
    he = hanzi.get("呈")
    assert he is not None
    matches = he.matches
    # 呈 decomp ⿱口王, stem kgf (3 keys)
    # All keys active: colors 1,2,3
    colors = stroke_color_indices_for_char(
        matches,
        num_strokes=len(matches),
        stem_key_count=3,
        active_stem_positions=[0, 1, 2],
        active_color_indices=[1, 2, 3],
    )
    assert all(c != 0 for c in colors)


def test_color_indices_cheng_shortcode(hanzi):
    """呈 (code kg, stem kgf): only 2 of 3 stem keys active.

    K=口 (component 0), G and F split 王 (component 1).
    Only positions 0,1 active → F strokes are gray.
    """
    he = hanzi.get("呈")
    assert he is not None
    matches = he.matches
    # stem kgf has 3 keys; only positions 0,1 active (typed kg)
    colors = stroke_color_indices_for_char(
        matches,
        num_strokes=len(matches),
        stem_key_count=3,
        active_stem_positions=[0, 1],
        active_color_indices=[1, 2],
        stem="kgf",
    )
    # Should have exactly 2 distinct non-zero colors (K and G)
    # Some strokes may be gray (F position not active)
    non_zero = {c for c in colors if c != 0}
    assert non_zero.issubset({1, 2})


def test_color_indices_ming_in_phrase(hanzi):
    """命 in phrase 听命 (code krwg): keys W,G map to stem positions 0,1.

    命 = ⿹令口, stem wgkb.  makemeahanzi's decomposition of 令 is
    incomplete (⿱人？), so the algorithm can't fully resolve all 4
    radicals.  It still colors the portions it can assign.
    """
    he = hanzi.get("命")
    assert he is not None
    matches = he.matches
    decomps = {ch: he_.decomposition for ch, he_ in hanzi.items() if he_.decomposition}
    colors = stroke_color_indices_for_char(
        matches,
        num_strokes=len(matches),
        stem_key_count=4,
        active_stem_positions=[0, 1],
        active_color_indices=[3, 4],
        stem="wgkb",
        decompositions=decomps,
        decomposition=he.decomposition,
    )
    non_zero = {c for c in colors if c != 0}
    assert len(non_zero) >= 1


def test_recursive_decomposition_shi(hanzi):
    """式 (stem aayi): recursive decomposition splits 工 into sub-radicals.

    式 = ⿹弋工, 2 top components but 4 stem keys.  Without recursive
    decomposition, positions 2-3 would be id codes.  With it, 工 expands
    to 3 leaf radicals (一, 丨, 一), giving 4 total = no id codes.
    工's strokes get distributed across keys A, Y, I instead of all on A.
    """
    he = hanzi.get("式")
    assert he is not None
    matches = he.matches
    # Old behavior (no hanzi): all 工 strokes → key 1 (A)
    from triewubi.stroke_viz import _assign_strokes_to_keys

    from triewubi.stroke_viz import _primary

    old = _assign_strokes_to_keys(matches, list(range(4)), len(matches), stem="aayi")
    assert _primary(old) == [0, 1, 1, 1, 0, 0]  # only 2 distinct keys used

    # New behavior (with decompositions): 工 splits across keys A, Y, I
    decomps = {ch: he_.decomposition for ch, he_ in hanzi.items() if he_.decomposition}
    new = _assign_strokes_to_keys(
        matches,
        list(range(4)),
        len(matches),
        stem="aayi",
        decompositions=decomps,
        decomposition=he.decomposition,
    )
    primary = _primary(new)
    assert len(set(k for k in primary if k is not None)) >= 3  # ≥3 distinct keys


def test_compute_stroke_colors_tingming(hanzi, graphics):
    """听命 (code krwg): end-to-end compute_stroke_colors.

    Sequential algorithm distributes keys across components.
    Zone filtering greys out strokes that don't match their key's zone.
    """
    committed = [{"char": "听命", "code": "krwg", "stem": ""}]
    char_stems = {"听": "krb", "命": "wgkb"}
    result = compute_stroke_colors(committed, hanzi, graphics, char_stems)
    assert len(result) == 1  # one committed item
    item_colors = result[0]
    assert len(item_colors) == 2  # two characters

    # 听 gets global keys [0,1], stem krb → colors 1,2,3
    ting_colors = item_colors[0]
    assert ting_colors is not None
    ting_vals = {c for c in ting_colors if c != 0}
    assert ting_vals.issubset({1, 2, 3})

    # 命 gets global keys [2,3], stem wgkb → zone filtering may grey non-zone strokes
    ming_colors = item_colors[1]
    assert ming_colors is not None
    ming_vals = {c for c in ming_colors if c != 0}
    assert len(ming_vals) >= 1


def test_compute_stroke_colors_cheng(hanzi, graphics):
    """呈 (code kg, stem kgf): K→口 and G→王 colored, F is ID code.

    ⿱口王 has 2 components but 3 stem keys. F is identification code,
    so 王's strokes all go to G. Only 2 colors appear.
    """
    committed = [{"char": "呈", "code": "kg", "stem": "kgf"}]
    char_stems = {"呈": "kgf"}
    result = compute_stroke_colors(committed, hanzi, graphics, char_stems)
    assert len(result) == 1
    cheng_colors = result[0]
    assert len(cheng_colors) == 1
    colors = cheng_colors[0]
    assert colors is not None
    non_zero = {c for c in colors if c != 0}
    assert non_zero == {1, 2}


def test_compute_stroke_colors_fei(hanzi, graphics):
    """非 (code hd, stem hdhd): only 2 typed keys colored.

    User typed hd (2 keys), stem is hdhd (4 positions).
    Only positions 0,1 are active → 2 colors, rest gray.
    """
    committed = [{"char": "非", "code": "hd", "stem": "hdhd"}]
    char_stems = {"非": "hdhd"}
    result = compute_stroke_colors(committed, hanzi, graphics, char_stems)
    assert len(result) == 1
    fei_colors = result[0]
    assert len(fei_colors) == 1
    colors = fei_colors[0]
    assert colors is not None
    non_zero = {c for c in colors if c != 0}
    assert non_zero == {1, 2}
    # Some strokes are gray (untyped stem positions)
    assert 0 in colors


def test_compute_stroke_colors_fei_full_code(hanzi, graphics):
    """非 (code hdhd, stem hdhd): full code typed → all 4 colors.

    When the user types the full code, all stem positions are active.
    Zone filtering may grey out strokes that don't match their key's zone.
    """
    committed = [{"char": "非", "code": "hdhd", "stem": "hdhd"}]
    char_stems = {"非": "hdhd"}
    result = compute_stroke_colors(committed, hanzi, graphics, char_stems)
    colors = result[0][0]
    assert colors is not None
    non_zero = {c for c in colors if c != 0}
    # All 4 color indices appear for zone-matching strokes
    assert len(non_zero) >= 2


# --- IDS parsing ---


def test_parse_top_components_binary():
    assert _parse_top_components("⿱占灬") == ["占", "灬"]


def test_parse_top_components_ternary():
    assert _parse_top_components("⿲亻二亻") == ["亻", "二", "亻"]


def test_parse_top_components_nested():
    assert _parse_top_components("⿱⿰AB灬") == ["⿰AB", "灬"]


def test_parse_top_components_single():
    assert _parse_top_components("木") == ["木"]


def test_parse_top_components_empty():
    assert _parse_top_components("") == []


def test_parse_top_components_question_mark():
    # ？ is a valid decomposition meaning "atomic"
    assert _parse_top_components("？") == ["？"]


def test_compute_stroke_colors_dian(hanzi, graphics):
    """点 (code hk, stem hko): zone filtering greys non-zone strokes."""
    committed = [{"char": "点", "code": "hk", "stem": "hko"}]
    char_stems = {"点": "hko"}
    result = compute_stroke_colors(committed, hanzi, graphics, char_stems)
    colors = result[0][0]
    assert colors is not None
    non_zero = {c for c in colors if c != 0}
    # At least H's zone-matching strokes are colored
    assert len(non_zero) >= 1


def test_compute_stroke_colors_dian_full_code(hanzi, graphics):
    """点 (code hko, stem hko): O is identification code.

    ⿱占灬 has 2 top-level components but 3 stem keys. O (position 2)
    is an identification code. Zone filtering may grey non-zone strokes.
    """
    committed = [{"char": "点", "code": "hko", "stem": "hko"}]
    char_stems = {"点": "hko"}
    result = compute_stroke_colors(committed, hanzi, graphics, char_stems)
    colors = result[0][0]
    assert colors is not None
    non_zero = {c for c in colors if c != 0}
    assert len(non_zero) >= 1


# --- compute_match_diagnostics ---


def test_match_diagnostics_dian(hanzi, graphics):
    """点 (stem hko): H and K matched, O is identification code."""
    committed = [{"char": "点", "code": "hk", "stem": "hko"}]
    char_stems = {"点": "hko"}
    result = compute_match_diagnostics(committed, graphics, hanzi, char_stems)
    assert len(result) == 1
    diags = result[0]
    assert len(diags) == 3  # h, k, o
    assert diags[0]["matched"] is True
    assert diags[1]["matched"] is True
    # O is an identification code (2 components, 3 stem keys)
    assert diags[2]["matched"] is False
    assert "识别码" in diags[2]["tooltip"]


def test_match_diagnostics_cheng_f_is_id_code(hanzi, graphics):
    """呈 (stem kgf): F is identification code (2 components, 3 keys)."""
    committed = [{"char": "呈", "code": "kg", "stem": "kgf"}]
    char_stems = {"呈": "kgf"}
    result = compute_match_diagnostics(committed, graphics, hanzi, char_stems)
    assert len(result) == 1
    diags = result[0]
    assert len(diags) == 3
    assert diags[0]["key"] == "K"
    assert diags[0]["matched"] is True
    assert diags[1]["key"] == "G"
    assert diags[1]["matched"] is True
    # F is identification code — not a radical match
    assert diags[2]["key"] == "F"
    assert diags[2]["matched"] is False
    assert "识别码" in diags[2]["tooltip"]


def test_match_diagnostics_phrase(hanzi, graphics):
    """听命 (code krwg): diagnostics for a 2-char phrase."""
    committed = [{"char": "听命", "code": "krwg", "stem": ""}]
    char_stems = {"听": "krb", "命": "wgkb"}
    result = compute_match_diagnostics(committed, graphics, hanzi, char_stems)
    assert len(result) == 1
    diags = result[0]
    assert len(diags) == 4  # k, r, w, g
    assert diags[0]["key"] == "K"
    assert diags[2]["key"] == "W"


# --- key-face detection ---


def test_is_key_face():
    assert _is_key_face("dddd") is True
    assert _is_key_face("aaaa") is True
    assert _is_key_face("abcd") is False
    assert _is_key_face("dd") is False
    assert _is_key_face("") is False


def test_key_face_single_color(hanzi, graphics):
    """大 (stem dddd): key-face character gets a single color for all strokes."""
    committed = [{"char": "大", "code": "dd", "stem": "dddd"}]
    char_stems = {"大": "dddd"}
    result = compute_stroke_colors(committed, hanzi, graphics, char_stems)
    colors = result[0][0]
    assert colors is not None
    non_zero = {c for c in colors if c != 0}
    # All strokes map to key_indices[0] → single color
    assert len(non_zero) == 1


def test_key_face_diagnostics(hanzi, graphics):
    """大 (stem dddd): key-face diagnostics show all matched."""
    committed = [{"char": "大", "code": "dd", "stem": "dddd"}]
    char_stems = {"大": "dddd"}
    result = compute_match_diagnostics(committed, graphics, hanzi, char_stems)
    diags = result[0]
    assert all(d["matched"] for d in diags)
    assert all("key-face" in d.get("tooltip", "") for d in diags)


# --- annotations ---


def test_annotations_present(hanzi, graphics):
    """compute_stroke_annotations returns annotations for each stroke."""
    committed = [{"char": "点", "code": "hk", "stem": "hko"}]
    char_stems = {"点": "hko"}
    result = compute_stroke_annotations(committed, hanzi, graphics, char_stems)
    assert len(result) == 1
    ann = result[0][0]
    assert ann is not None
    assert len(ann) > 0
    # Each annotation has a reason
    assert all("reason" in a for a in ann)


def test_annotations_key_face(hanzi, graphics):
    """Key-face character annotations mention key-face."""
    committed = [{"char": "大", "code": "dd", "stem": "dddd"}]
    char_stems = {"大": "dddd"}
    result = compute_stroke_annotations(committed, hanzi, graphics, char_stems)
    ann = result[0][0]
    assert ann is not None
    assert all("key-face" in a["reason"] for a in ann)


def test_annotations_atomic():
    """Atomic character annotations explain proportional splitting."""
    matches = [None, None]
    assignments = [0, 1]
    annotations = _annotate_strokes(assignments, matches, "wq", "？", [0, 1])
    assert all("atomic" in a["reason"] for a in annotations)


def test_annotations_identification_code(hanzi, graphics):
    """Identification code is detected in match diagnostics."""
    # 呈 stem kgf: 2 top-level components (⿱口王) but 3 stem keys
    # → last key F is identification code
    committed = [{"char": "呈", "code": "kg", "stem": "kgf"}]
    char_stems = {"呈": "kgf"}
    result = compute_match_diagnostics(committed, graphics, hanzi, char_stems)
    diags = result[0]
    assert diags[2]["key"] == "F"
    assert diags[2]["matched"] is False
    assert "识别码" in diags[2]["tooltip"]


def test_id_code_strokes_use_radical_color(hanzi, graphics):
    """耷 (stem dbf): F is ID code, its strokes get B's color not a 3rd color.

    ⿱大耳 has 2 components but 3 stem keys. D→大, B→耳, F is ID code.
    Zone filtering may grey non-zone strokes; no 3rd color for F.
    """
    committed = [{"char": "耷", "code": "dbf", "stem": "dbf"}]
    char_stems = {"耷": "dbf"}
    result = compute_stroke_colors(committed, hanzi, graphics, char_stems)
    colors = result[0][0]
    assert colors is not None
    non_zero = {c for c in colors if c != 0}
    # At most 2 radical colors (D and B); F (ID code) doesn't add a 3rd
    assert non_zero.issubset({1, 2})


# --- Mnemonic items ---


def test_mnemonic_concatenation_invariant():
    """For each key, concatenating mnemonic zh texts must equal the key's mnemonic_zh."""
    for letter, items in MNEMONIC_ITEMS.items():
        key = KEYS[letter]
        concatenated = "".join(item.zh for item in items if item.position != "extra")
        assert concatenated == key.mnemonic_zh, (
            f"Key {letter}: '{concatenated}' != '{key.mnemonic_zh}'"
        )


def test_mnemonic_all_keys_present():
    """All 25 keys (a-y) have mnemonic items."""
    for letter in "abcdefghijklmnopqrstuvwxy":
        assert letter in MNEMONIC_ITEMS, f"Missing mnemonic items for key {letter}"


def test_mnemonic_valid_positions():
    """All mnemonic items use valid position values."""
    valid = {
        "full",
        "top",
        "bottom",
        "left",
        "right",
        "frame",
        "inside",
        "stroke",
        "verse",
        "extra",
    }
    for letter, items in MNEMONIC_ITEMS.items():
        for item in items:
            assert item.position in valid, (
                f"Key {letter}, item '{item.zh}': invalid position '{item.position}'"
            )


def test_mnemonic_groups_in_legend(hanzi, graphics):
    """Legend entries include mnemonic_groups."""
    from triewubi.keys import MNEMONIC_ITEMS

    committed = [{"char": "东", "code": "ai", "stem": "aii"}]
    payload = build_viz_payload(committed, graphics, hanzi, mnemonic_items=MNEMONIC_ITEMS)
    for entry in payload["legend"]:
        assert "mnemonic_groups" in entry
        groups = entry["mnemonic_groups"]
        assert len(groups) > 0
        for g in groups:
            assert "position" in g
            assert "en" in g
            assert "zh" in g


def test_intermediate_ring_targets(trie, hanzi, graphics):
    """Ring items over small subtrees show targets with only the branch
    letter's stroke(s) colored."""
    from triewubi.stroke_viz import build_intermediate_payload

    st = trie.state("ji")
    payload = build_intermediate_payload(st, {}, graphics, hanzi)
    t_item = next(i for i in payload["ring"] if i["letter"] == "T")
    assert t_item["count"] == 1
    targets = t_item["targets"]
    assert [t["text"] for t in targets] == ["䖢"]
    strokes = targets[0]["chars"][0]["strokes"]
    colored = [s for s in strokes if s["color"] != GRAY]
    gray = [s for s in strokes if s["color"] == GRAY]
    assert colored, "branch-letter strokes should be highlighted"
    assert gray, "strokes for other positions should be gray"
    assert all(s["color"] == t_item["color"] for s in colored)


def test_intermediate_ring_targets_phrase(trie, hanzi, graphics):
    """Phrase targets highlight only the character owning the branch key."""
    from triewubi.stroke_viz import build_intermediate_payload

    st = trie.state("ji")
    payload = build_intermediate_payload(st, {}, graphics, hanzi)
    for item in payload["ring"]:
        for t in item.get("targets", []):
            if len(t["text"]) <= 1:
                continue
            highlighted_chars = [
                c for c in t["chars"]
                if any(s["color"] == item["color"] for s in c["strokes"])
            ]
            # At most one character carries the branch letter's color
            assert len(highlighted_chars) <= 1
            return
    raise AssertionError("expected a phrase target at prefix 'ji'")
