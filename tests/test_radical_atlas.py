import pytest

from triewubi.keys import KEYS
from triewubi.parsers.radical_atlas import (
    RadicalAtlasEntry,
    RadicalForm,
    bbox_from_medians,
    build_atlas,
    _top_level_components,
)


@pytest.fixture(scope="session")
def atlas(hanzi, graphics) -> list[RadicalAtlasEntry]:
    return build_atlas(hanzi, graphics)


# --- bbox_from_medians ---


def test_bbox_simple():
    medians = [[[100, 200], [300, 400]], [[50, 150], [250, 350]]]
    assert bbox_from_medians(medians) == [50, 150, 300, 400]


def test_bbox_empty():
    assert bbox_from_medians([]) == [0, 0, 0, 0]
    assert bbox_from_medians([[]]) == [0, 0, 0, 0]


def test_bbox_single_point():
    assert bbox_from_medians([[[500, 600]]]) == [500, 600, 500, 600]


# --- _top_level_components ---


def test_components_binary():
    assert _top_level_components("⿰亻也") == ["亻", "也"]


def test_components_ternary():
    assert _top_level_components("⿲氵日攵") == ["氵", "日", "攵"]


def test_components_with_unknown():
    assert _top_level_components("⿷匚？") == ["匚"]


def test_components_empty():
    assert _top_level_components("") == []
    assert _top_level_components("？") == []


# --- atlas with real data ---


def test_all_radicals_present(atlas):
    """Every radical from keys.py should have an atlas entry."""
    all_radicals = set()
    for key_info in KEYS.values():
        all_radicals.update(key_info.radicals)
    atlas_radicals = {e.radical for e in atlas}
    assert all_radicals == atlas_radicals


def test_all_radicals_have_standalone(atlas):
    """Every radical should have a standalone form (all 101 are in graphics.txt)."""
    for entry in atlas:
        standalone = [f for f in entry.forms if f.source == "standalone"]
        assert len(standalone) == 1, f"{entry.radical} missing standalone form"


def test_standalone_has_strokes(atlas):
    """Standalone forms should have at least one stroke."""
    for entry in atlas:
        for form in entry.forms:
            if form.source == "standalone":
                assert len(form.strokes) > 0, (
                    f"{entry.radical} standalone has no strokes"
                )


def test_extracted_forms_exist(atlas):
    """Most radicals should have extracted forms (they appear as components)."""
    extracted_count = sum(
        1 for e in atlas if any(f.source == "extracted" for f in e.forms)
    )
    # At least 90 of 101 should have extracted forms
    assert extracted_count >= 90, (
        f"Only {extracted_count} radicals have extracted forms"
    )


def test_extracted_form_has_fewer_strokes(atlas, graphics):
    """Extracted strokes should be a subset of the donor's strokes."""
    for entry in atlas:
        for form in entry.forms:
            if form.source == "extracted" and form.donor:
                donor_ge = graphics.get(form.donor)
                if donor_ge:
                    assert len(form.strokes) < len(donor_ge.strokes), (
                        f"{entry.radical} extracted from {form.donor}: "
                        f"{len(form.strokes)} strokes >= donor's {len(donor_ge.strokes)}"
                    )


def test_bbox_within_coordinate_space(atlas):
    """All bbox values should be within makemeahanzi's 0-1024 space (with margin)."""
    for entry in atlas:
        for form in entry.forms:
            if form.bbox and form.bbox != [0, 0, 0, 0]:
                x_min, y_min, x_max, y_max = form.bbox
                assert -100 <= x_min <= 1124, f"{entry.radical} bbox x_min={x_min}"
                assert -100 <= y_min <= 1124, f"{entry.radical} bbox y_min={y_min}"
                assert -100 <= x_max <= 1124, f"{entry.radical} bbox x_max={x_max}"
                assert -100 <= y_max <= 1124, f"{entry.radical} bbox y_max={y_max}"


def test_key_assignment(atlas):
    """Each atlas entry's key should match where the radical lives in keys.py."""
    for entry in atlas:
        key_info = KEYS[entry.key]
        assert entry.radical in key_info.radicals, (
            f"{entry.radical} assigned to key {entry.key} but not in its radicals"
        )


def test_shoutibian_extracted_has_three_strokes(atlas):
    """扌 (hand radical) should have exactly 3 strokes when extracted."""
    entries = [e for e in atlas if e.radical == "扌"]
    assert len(entries) == 1
    extracted = [f for f in entries[0].forms if f.source == "extracted"]
    assert len(extracted) == 1, "扌 should have an extracted form"
    assert len(extracted[0].strokes) == 3


def test_shui_extracted_has_three_strokes(atlas):
    """氵 (water radical) should have exactly 3 strokes when extracted."""
    shui_entries = [e for e in atlas if e.radical == "氵"]
    assert len(shui_entries) == 1
    extracted = [f for f in shui_entries[0].forms if f.source == "extracted"]
    if extracted:
        assert len(extracted[0].strokes) == 3
