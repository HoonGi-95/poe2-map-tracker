"""게임에서 Ctrl+C로 복사한 아이템 텍스트를 읽는다. 순수 함수, 표준 라이브러리만 쓴다.

화면 문구(아이템 종류, 희귀도, 부활 횟수, 잔여 사용 횟수, 고정 속성 부여, 타락 같은 한국어 클라이언트의 라벨)는
코드에 두지 않고 config.json의 item_text에서 받는다. 옵션 문구 목록은 어디에도 두지 않는다.
모르는 줄은 버리지 않고 옵션이나 속성으로 그대로 남긴다.

텍스트의 모양(2026-12-09 사용자 견본. 카카오 클라이언트에서 Ctrl+C로 복사한 것이고 Ctrl+Alt+C도 같다고 사용자가 확인):
- 구역은 '--------' 줄로 나뉜다.
- 첫 구역: '아이템 종류: 경로석', '아이템 희귀도: 희귀', 이름 줄(희귀·고유는 이름과 기반 두 줄, 마법은 접두·접미가 붙은 한 줄).
- '라벨: 값' 줄만 있는 구역은 속성이다(경로석 요약 수치, 아이템 레벨). 값 뒤 '(augmented)'는 뗀다.
- 옵션 앞에는 '{ 접두어 속성 부여 "정확한" (등급: 1) }' 같은 머리줄이 있고(등급이 없는 머리줄도 있다), 그 아래 줄들
  (한 줄 이상)이 옵션 하나다. 수치에는 '39(30-40)' 같은 범위가 붙는다(거꾸로 '32(35-30)'인 것도 있다).
- 머리줄이 없는 구역 중 마지막 것은 쓰는 법 안내문이다.
- '타락' 한 줄 구역이 있으면 타락한 아이템이다.
- 방어: 게임 설정이나 클라이언트에 따라 머리줄이나 범위가 없을 수도 있어 깨지지 않게 둔다(그런 텍스트는 본 적 없다).
  머리줄이 하나도 없으면 안내문이 아닌 구역의 줄 하나를 옵션 하나로 보고(접두/접미는 모름), 잔여 사용 횟수 문구가
  있는 구역을 고정 속성으로 본다.

옵션 하나 = 문구 틀(숫자를 #로, 범위 괄호는 뺌) + 값 + 범위 + (있으면) 접두/접미/고정, 속성 이름, 등급.
문구 틀은 같은 옵션을 묶어 비교할 때 키로 쓴다.
"""
import re

SEPARATOR = "--------"
WAYSTONE, TABLET = "waystone", "tablet"

NUMBER = re.compile(r"(\d+(?:\.\d+)?)(?:\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\))?")
HEADER = re.compile(r"^\{\s*(.*?)\s*\}$")
QUOTED = re.compile(r'"([^"]*)"')


def _num(s):
    v = float(s)
    return int(v) if v.is_integer() else v


def normalize(text):
    """줄바꿈을 \\n으로, 줄 끝 공백을 없앤다. 저장하는 원문은 이것이다."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip("\n")


def mod_line(line):
    """옵션 한 줄 -> (문구 틀, 범위를 뺀 문구, 값들, 범위들)."""
    values, ranges = [], []

    def repl(m):
        values.append(_num(m.group(1)))
        ranges.append([_num(m.group(2)), _num(m.group(3))] if m.group(2) is not None else None)
        return "#"

    template = NUMBER.sub(repl, line)
    shown = NUMBER.sub(lambda m: m.group(1), line)
    return template, shown, values, ranges


def make_mod(lines, kind=None, affix=None, tier=None):
    templates, shown, values, ranges = [], [], [], []
    for line in lines:
        t, s, v, r = mod_line(line)
        templates.append(t)
        shown.append(s)
        values += v
        ranges += r
    return {"template": "\n".join(templates), "text": "\n".join(shown), "values": values, "ranges": ranges,
            "kind": kind, "affix": affix, "tier": tier}


def _label_value(line):
    if ":" not in line or line.startswith("{"):
        return None
    label, _, value = line.partition(":")
    label, value = label.strip(), value.strip()
    return (label, value) if label and value else None


def _header(line, labels):
    """'{ 접두어 속성 부여 "정확한" (등급: 1) }' -> (kind, 속성 이름, 등급). 머리줄이 아니면 None."""
    m = HEADER.match(line)
    if not m:
        return None
    inner = m.group(1)
    kind = None
    for key, label in labels["mod_headers"].items():
        if inner.startswith(label):
            kind = key
            break
    name = QUOTED.search(inner)
    tier = re.search(r"\(\s*" + re.escape(labels["mod_tier"]) + r"\s*:\s*(\d+)\s*\)", inner)
    return kind, (name.group(1) if name else None), (int(tier.group(1)) if tier else None)


def _sections(text):
    out, cur = [], []
    for line in text.split("\n"):
        line = line.strip()
        if line == SEPARATOR:
            out.append(cur)
            cur = []
        elif line:
            cur.append(line)
    out.append(cur)
    return [s for s in out if s]


def parse(text, labels):
    """아이템 텍스트 -> dict. 게임 아이템 텍스트가 아니면(아이템 종류 줄이 없음) None.
    경로석·서판이 아니어도 dict를 돌려주고 kind가 None이다."""
    text = normalize(text or "")
    sections = _sections(text)
    if not sections:
        return None
    head = sections[0]
    first = _label_value(head[0])
    if not first or first[0] != labels["class_label"]:
        return None
    item_class = first[1]
    kind = next((k for k, v in labels["classes"].items() if v == item_class), None)
    rarity_text, names = None, []
    for line in head[1:]:
        lv = _label_value(line)
        if lv and lv[0] == labels["rarity_label"] and rarity_text is None:
            rarity_text = lv[1]
        else:
            names.append(line)
    rarity = labels["rarities"].get(rarity_text, rarity_text)

    augmented = labels["augmented"]
    properties, implicits, mods = {}, [], []
    corrupted, advanced = False, False
    plain = []                  # 머리줄도 속성도 아닌 구역(안내문, 방어용으로 머리줄 없는 옵션)
    for sec in sections[1:]:
        if sec == [labels["corrupted"]]:
            corrupted = True
            continue
        if any(HEADER.match(line) for line in sec):
            advanced = True
            current = None
            for line in sec:
                h = _header(line, labels)
                if h:
                    current = {"head": h, "lines": []}
                    (implicits if h[0] == "implicit" else mods).append(current)
                elif current is not None:
                    current["lines"].append(line)
                else:
                    mods.append({"head": (None, None, None), "lines": [line]})
            continue
        pairs = [_label_value(line) for line in sec]
        if all(pairs):
            for label, value in pairs:
                if value.endswith(augmented):
                    value = value[:-len(augmented)].strip()
                properties[label] = value
            continue
        plain.append(sec)

    if advanced:
        implicits = [make_mod(m["lines"], *m["head"]) for m in implicits]
        mods = [make_mod(m["lines"], *m["head"]) for m in mods]
    elif plain:
        # 방어(머리줄 없는 텍스트): 마지막 구역은 안내문. 나머지는 줄마다 옵션 하나
        uses = re.compile(labels["tablet_uses"])
        for sec in plain[:-1]:
            implicit = any(uses.search(line) for line in sec)
            for line in sec:
                (implicits if implicit else mods).append(make_mod([line], "implicit" if implicit else None))

    name = names[0] if names else None
    base = names[1] if len(names) > 1 else None
    if base is None and name is not None:
        base = name
        if rarity == "magic":       # 마법: 이름에서 접두·접미 이름(머리줄에 있음)을 떼면 기반이다
            for m in mods:
                if m["affix"] and m["kind"] == "prefix" and base.startswith(m["affix"] + " "):
                    base = base[len(m["affix"]) + 1:]
                elif m["affix"] and m["kind"] == "suffix" and base.endswith(" " + m["affix"]):
                    base = base[:-len(m["affix"]) - 1]
    level = properties.get(labels["item_level_label"])
    item = {
        "kind": kind, "class": item_class, "rarity": rarity, "rarity_text": rarity_text, "name": name, "base": base,
        "item_level": _num(level) if level and re.fullmatch(r"\d+", level) else None,
        "corrupted": corrupted, "advanced": advanced, "properties": properties,
        "implicits": implicits, "mods": mods,
    }
    if kind == WAYSTONE:
        tier = re.search(labels["waystone_tier"], " ".join(names))
        item["tier"] = int(tier.group(1)) if tier else None
        item["summary"] = waystone_summary(properties, labels)
    elif kind == TABLET:
        item.update(tablet_type(implicits, labels))
    return item


def waystone_summary(properties, labels):
    """[[짧은 이름, 값(숫자), 원래 값 글자]]. 설정의 waystone_summary 순서대로, 텍스트에 있는 것만."""
    out = []
    for label, short in labels["waystone_summary"]:
        value = properties.get(label)
        m = re.search(r"[+-]?\d+(?:\.\d+)?", value or "")
        if m:
            out.append([short, _num(m.group(0)), value])
    return out


def tablet_type(implicits, labels):
    """서판 종류(고정 속성 문구에서 잔여 사용 횟수를 뺀 것)와 그 문구 틀, 잔여 사용 횟수."""
    uses_re = re.compile(r"[,\s]*" + labels["tablet_uses"])
    uses, parts = None, []
    for mod in implicits:
        for line in mod["text"].split("\n"):
            m = uses_re.search(line)
            if m:
                uses = int(m.group(1))
                line = (line[:m.start()] + line[m.end():]).strip(" ,")
            if line:
                parts.append(line)
    shown = " / ".join(parts)
    return {"tablet_type": shown or None, "tablet_key": mod_line(shown)[0] if shown else None, "uses": uses}


def same_key(text, labels):
    """같은 서판인지 가리는 키: 원문에서 잔여 사용 횟수의 수를 지운 것(한 판 쓰면 줄어들므로)."""
    uses = re.compile(labels["tablet_uses"])
    return uses.sub(lambda m: m.group(0).replace(m.group(1), "#"), normalize(text))


def mods_text(mods):
    """옵션들을 한 줄로(범위 없이). 통계 표시용."""
    return "; ".join(m["text"].replace("\n", " / ") for m in mods)


def waystone_label(item):
    """'15등급 희귀 · 부활 2 희귀도 +13% ...' 같은 짧은 설명."""
    parts = []
    if item.get("tier") is not None:
        parts.append(f"{item['tier']}등급")
    if item.get("rarity_text"):
        parts.append(item["rarity_text"])
    summary = " ".join(f"{short} {text}" for short, _, text in item.get("summary") or [])
    return " ".join(parts) + (f" · {summary}" if summary else "")


def tablet_label(item):
    """서판의 짧은 이름: 기반 이름(머리줄이 없는 마법 서판은 이름 그대로)."""
    return item.get("base") or item.get("name") or item.get("tablet_type") or "?"
