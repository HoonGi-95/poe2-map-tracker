"""게임 검색창에 붙여 넣을 정규식 목록(사용자 결정 2026-12-25). 데이터 폴더의 regexes.json 하나이고 리그와 상관없다.

통계 화면([정규식], editserver.py)이 고치고, 오버레이는 [더 보기]의 [정규식]을 펼칠 때 한 번 읽는다(overlay_regex.py).
목록은 비어서 시작한다: 게임의 옵션 문구나 남이 만든 정규식을 프로그램에 넣지 않는다. 정규식이 맞는지는 검사하지 않는다
(게임이 받는 문법을 확인한 문서가 없다). watch가 읽으므로 가벼운 표준 모듈만 쓴다.
"""
import contextlib
import json
import os
import re
import time
import unicodedata

KINDS = {"tablet": "서판", "waystone": "경로석"}
MAX_NAME = 40
MAX_TEXT = 2000     # 게임의 한도가 아니다(확인된 수치가 없다). 잘못 붙여 넣은 글을 막는 넉넉한 값
MAX_ITEMS = 300
MAX_BODY = 4 * 1024 * 1024     # 한 번에 받을 요청의 크기: 한도(300개, 2,000자)를 꽉 채운 글이 들어가는 만큼(UTF-8, 또는 \\uXXXX로 적은 JSON)
TRIES, WAIT = 3, 0.05          # 다른 쪽이 파일을 읽는 순간이면 바꿔치기가 막힌다(Windows). 읽기는 몇 ms라 잠깐 기다려 다시 한다


class RegexError(Exception):
    pass


def read(path):
    """[{id, kind, name, text}]. 파일이 없으면 빈 목록, 읽지 못하면 RegexError(고치면 덮어쓰게 되므로 비었다고 하지 않는다)."""
    return _load(path)[0]


def _load(path):
    """(아는 종류의 줄들, 모르는 종류의 줄들). 모르는 것(나중 버전이 더한 종류 등)은 보이지 않지만 저장할 때 그대로 돌려놓는다.
    손으로 고친 파일일 수 있으므로 길이와 줄바꿈도 본다(오버레이가 이 글을 그대로 클립보드에 쓴다)."""
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)["items"]
        items = [{"id": int(i["id"]), "kind": i["kind"], "name": _line(i["name"], "이름", MAX_NAME), "text": _text(i["text"])}
                 for i in rows if i["kind"] in KINDS]
        return items, [i for i in rows if i["kind"] not in KINDS]
    except FileNotFoundError:
        return [], []
    except (OSError, ValueError, KeyError, TypeError, RegexError) as err:
        raise RegexError(f"정규식 목록 파일을 읽지 못했습니다({os.path.basename(path)}: {err}).")


def _line(value, what, limit):
    if not isinstance(value, str):
        raise RegexError(f"{what}은(는) 글자로 넣으세요.")
    value = value.strip()
    if any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in value):
        raise RegexError(f"{what}에 줄바꿈, 탭이나 보이지 않는 글자가 들어 있습니다.")
    if len(value) > limit:
        raise RegexError(f"{what}은(는) {limit}자까지입니다(지금 {len(value)}자).")
    return value


def _text(value):
    text = _line(value, "정규식", MAX_TEXT)
    if not text:
        raise RegexError("정규식을 넣으세요.")
    return text


def _kind(value):
    if not isinstance(value, str) or value not in KINDS:
        raise RegexError("종류는 서판이나 경로석입니다.")
    return value


def _auto_name(items, kind):
    """이름을 적지 않은 것: '서판 3'처럼 그 종류에서 쓰지 않는 가장 작은 번호."""
    used = {i["name"] for i in items if i["kind"] == kind}
    n = 1
    while f"{KINDS[kind]} {n}" in used:
        n += 1
    return f"{KINDS[kind]} {n}"


def parse_lines(text, kind):
    """여러 줄 붙여 넣기 -> [(종류, 이름, 정규식)]. 이름을 적지 않았으면 ''. 나누는 글자는 탭뿐이다.
      정규식 / 이름<탭>정규식 / 종류<탭>이름<탭>정규식. 종류를 적지 않은 줄은 kind. 빈 줄은 건너뛴다.
    읽지 못한 줄이 하나라도 있으면 줄 번호와 함께 RegexError(반만 넣지 않는다)."""
    kinds = {label: key for key, label in KINDS.items()}
    out, bad = [], []
    for n, line in enumerate(re.split(r"\r\n|\r|\n", text.lstrip("\ufeff")), 1):
        if not line.strip():
            continue
        cells = [c.strip() for c in line.strip(" ").split("\t")]
        try:
            if len(cells) > 3:
                raise RegexError("탭이 세 개 이상 있습니다.")
            if len(cells) == 3 and cells[0] not in kinds:
                raise RegexError("첫 칸은 서판이나 경로석이어야 합니다.")
            out.append((kinds[cells[0]] if len(cells) == 3 else kind, _line(cells[-2], "이름", MAX_NAME) if len(cells) > 1 else "",
                        _text(cells[-1])))
        except RegexError as err:
            bad.append(f"{n}번째 줄: {err}")
    if bad:
        raise RegexError("아무것도 넣지 않았습니다. " + " ".join(bad[:5]) + (f" (외 {len(bad) - 5}줄)" if len(bad) > 5 else ""))
    return out


class Book:
    """목록 고치기. 고칠 때마다 파일을 새로 읽고 통째로 바꿔 쓴다(임시 파일 뒤 바꿔치기)."""

    def __init__(self, path):
        self.path = path

    def items(self):
        return read(self.path)

    def _save(self, items):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        rest, part = _load(self.path)[1], self.path + ".part"
        try:
            with open(part, "w", encoding="utf-8") as f:
                json.dump({"items": items + rest}, f, ensure_ascii=False, indent=1)
            for left in reversed(range(TRIES)):
                try:
                    return os.replace(part, self.path)
                except PermissionError:
                    if not left:
                        raise RegexError("다른 프로그램이 정규식 목록 파일을 쓰고 있어 저장하지 못했습니다. 잠시 뒤 다시 하세요.") from None
                    time.sleep(WAIT)
        finally:        # 바꿔치기가 됐으면 이미 없다
            with contextlib.suppress(OSError):
                os.remove(part)

    @staticmethod
    def _find(items, rid):
        for k, item in enumerate(items):
            if type(rid) is int and item["id"] == rid:
                return k
        raise RegexError("고칠 정규식이 목록에 없습니다. 화면을 새로 고치세요.")

    def _append(self, items, kind, name, text):
        if len(items) >= MAX_ITEMS:
            raise RegexError(f"정규식은 {MAX_ITEMS}개까지 넣을 수 있습니다.")
        taken = [i["id"] for i in items + _load(self.path)[1] if type(i.get("id")) is int]     # 모르는 종류의 번호도 피한다
        item = {"id": max(taken, default=0) + 1, "kind": kind, "name": name or _auto_name(items, kind), "text": text}
        items.append(item)
        return item

    def add(self, kind, name, text):
        items = self.items()
        item = self._append(items, _kind(kind), _line(name or "", "이름", MAX_NAME), _text(text))
        self._save(items)
        return f"'{item['name']}'을(를) 추가했습니다."

    def add_lines(self, lines, kind):
        if not isinstance(lines, str):
            raise RegexError("붙여 넣은 글을 읽지 못했습니다.")
        rows = parse_lines(lines, _kind(kind))
        if not rows:
            raise RegexError("넣을 줄이 없습니다.")
        items, added = self.items(), 0
        there = {(i["kind"], i["text"]) for i in items}
        for kind, name, text in rows:
            if (kind, text) not in there:       # 같은 파일을 다시 붙여 넣어도 둘씩 생기지 않게
                there.add((kind, text))
                self._append(items, kind, name, text)
                added += 1
        if added:
            self._save(items)
        same = len(rows) - added
        return f"{added}개를 추가했습니다." + (f" 이미 있는 정규식 {same}개는 건너뛰었습니다." if same else "")

    def update(self, rid, kind, name, text):
        items = self.items()
        k = self._find(items, rid)
        kind, name, text = _kind(kind), _line(name or "", "이름", MAX_NAME), _text(text)
        others = items[:k] + items[k + 1:]
        items[k] = {"id": rid, "kind": kind, "name": name or _auto_name(others, kind), "text": text}
        self._save(items)
        return f"'{items[k]['name']}'을(를) 고쳤습니다."

    def delete(self, rid):
        items = self.items()
        gone = items.pop(self._find(items, rid))
        self._save(items)
        return f"'{gone['name']}'을(를) 지웠습니다."

    def move(self, rid, step):
        """같은 종류 안에서 한 칸 위(-1)나 아래(1)로. 끝이면 그대로."""
        if step not in (-1, 1) or type(step) is not int:
            raise RegexError("옮길 방향을 읽지 못했습니다.")
        items = self.items()
        k = self._find(items, rid)
        same = [n for n, i in enumerate(items) if i["kind"] == items[k]["kind"]]
        at = same.index(k) + step
        if 0 <= at < len(same):
            items[k], items[same[at]] = items[same[at]], items[k]
            self._save(items)
        return "순서를 바꿨습니다."


OPS = {     # 화면이 보내는 op -> (Book 메서드, 받는 값)
    "add": ("add", ("kind", "name", "text")),
    "lines": ("add_lines", ("lines", "kind")),
    "update": ("update", ("id", "kind", "name", "text")),
    "delete": ("delete", ("id",)),
    "move": ("move", ("id", "step")),
}


def run(book, body):
    """화면의 요청 하나 {op, ...}. {items, message}."""
    if not isinstance(body, dict) or body.get("op") not in OPS:
        raise RegexError("모르는 고치기입니다.")
    method, names = OPS[body["op"]]
    message = getattr(book, method)(*(body.get(n) for n in names))
    return {"message": message, "items": book.items()}
