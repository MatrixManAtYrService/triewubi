# Wubi 06 (新世纪五笔) — Domain Knowledge

## What Wubi is

Wubi (五笔字型) is a shape-based Chinese input method. You type characters
by describing their structural components (radicals), not by their
pronunciation. Each character maps to a 1-4 key code on a QWERTY keyboard
(keys A-Y; Z is reserved for pinyin fallback).

"Wubi 06" (新世纪版, New Century) is the 2006 revision by Wang Yongmin.
It uses 226 radicals across 25 keys. This project focuses exclusively on
Wubi 06.

## The five zones

The 25 keys are divided into 5 zones by stroke type. Each zone has 5 keys.

| Zone | Stroke    | Chinese | Keys         |
|------|-----------|---------|--------------|
| 1    | Horizontal| 横      | G F D S A    |
| 2    | Vertical  | 竖      | H J K L M    |
| 3    | Left-fall | 撇      | T R E W Q    |
| 4    | Dot/press | 点      | Y U I O P    |
| 5    | Turn/hook | 折      | N B V C X    |

Each key maps to several radicals. For example, key A (zone 1, position 5)
maps to: 工 戈 七 艹 匚. The official mnemonic is "工戈草头右框七".

The full radical table is in `keys.py` as the `KEYS` dict, sourced from
the official 字根助记歌 in the CNMan/UnicodeCJK-WuBi06 README.

## How a 4-key code is built

For a single character with 3+ radicals:
- Key 1: first radical
- Key 2: second radical
- Key 3: third radical (or last radical if only 3)
- Key 4: last radical

For a character with fewer than 3 radicals, the remaining positions are
filled with an **identification code** (识别码) based on:
- The character's structure type (left-right ⿰, top-bottom ⿱, or enclosed ⿴)
- The last stroke's zone

For multi-character phrases, the encoding rules are:
- 2-char: first+second stroke of char 1, first+second stroke of char 2
- 3-char: first stroke of chars 1-2, first+second stroke of char 3
- 4+ char: first stroke of chars 1, 2, 3, and last char

These rules are formally defined in `wubi.dict.yaml`'s `encoder.rules` header.

## Shortcodes

Characters can be entered with fewer than 4 keys. The dictionary contains
entries at every code length where a character is reachable:
- 工 → `a` (1-key shortcode, weight 20)
- 工 → `aaa` (3-key, weight 10)
- 工 → `aaaa` (full code, weight 60)

Weight determines ordering when multiple characters share a code.

## Differences from Wubi 86

Wubi 06 reorganized ~45 radicals to better follow national stroke-order
standards. Key differences:
- 226 radicals (vs 234 in Wubi 86)
- Four "supplement-code radicals" require two keystrokes: 犭(QT) 礻(PY) 衤(PU) 飠(WY)
- End-stroke identification codes follow GB/T 25741-2010
- Some characters have different codes (e.g., 不 is `dhi` in 06, `gii` in 86)

## Character sets

- **GB2312**: ~6,700 common characters. These are what a learner should focus on.
- **GBK**: ~21,000 characters including rare/classical ones.
- The `wb_spelling.dict.yaml` charset field distinguishes these.

## Useful external resources

- Radical keyboard layout image: CNMan/UnicodeCJK-WuBi06 `imgs/zgjwt_jf_871x468.jpg`
- Full Unicode code table (103K chars): CNMan/UnicodeCJK-WuBi06 `CJK.txt`
- Cross-version comparison: eromoe/fix_article `wubi.json`
- Stroke animation data: makemeahanzi `graphics.txt` (medians field)
