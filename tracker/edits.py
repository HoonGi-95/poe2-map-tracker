"""통계 화면에서 잘못 들어간 기록을 손으로 고친다(사용자 요청 2026-12-10, docs/web-api.md "편집").

묶음, 판, 보상을 더하고 지울 수도 있다.

규칙(주 세션이 정한 기본값, decisions.md 2026-12-10 "통계 화면에서 고치기"):
- 진행 중인(열린) 묶음과 그 판은 고치지 않는다. watch가 같은 DB에 쓰고 있을 수 있어서다. 기록을 끈(Ctrl+F3) 뒤 고친다.
  묶음 이름만 예외다(batch_name): watch는 이름 칸을 쓰지 않으므로 겹치지 않는다.
- 편집 하나는 트랜잭션 하나다(짧게). DB는 busy timeout(store.Store의 10초)으로 watch와 함께 쓴다.
- 모든 편집은 edits 표에 남긴다(언제, 무엇을, 전·후 값). 되돌리기(undo)는 그 기록으로 한다.
- 지우기는 행을 trash 표로 옮긴다(원래 행 전체를 JSON으로). 되돌리면 같은 id로 돌려놓는다. 그래서 통계를 읽는 다른 곳
  (report, webdata, watch)은 지운 행을 따로 거를 필요가 없다. 지운 판은 로그를 다시 읽어도(--replay) 되살리지 않는다
  (store.insert가 trash의 판 정체를 본다).
- 손으로 추가하거나 고친 행은 source 칸에 'manual'·'edited'를 남겨 화면에 '손으로 추가'·'수정됨'으로 보인다.
  손 편집이 우선한다: 다시 분석해도(store.save_rewards) 손으로 고친 보상 줄과 손으로 지운 칸은 덮어쓰지 않고,
  로그를 다시 읽어도(store.update) 손으로 고친 판의 시간은 바꾸지 않는다.
- 계산 규칙은 그대로다: 가격은 저장하지 않고 아이템과 개수만(요구사항 6), 보상은 시세 항목에 있는 아이템만(요구사항 5),
  죽어서 끝난 판도 보통 판과 같고 사망 표시(runs.died)만 다르다(요구사항 2), 분석 전 캡처가 있는 판은 합계에서 뺀다.
- 손으로 추가한 판은 캡처 이미지가 없다. 그 판의 보상을 담을 자리로 이미지 없는 캡처 행(source='manual', 분석한 것으로
  둠)을 하나 붙인다. 그래야 기존 계산(캡처가 있고 모두 분석한 완료 판만 센다)을 그대로 쓴다.
- 모름 칸 몰아 정리(2026-12-11, 통계 화면의 [정리할 것]): 고른 여러 줄을 편집 하나로 고친다(rewards.item, rewards.count,
  rewards.delete). '보상 아님'은 보상 줄 지우기와 같다(휴지통, 다시 분석해도 그 칸을 채우지 않음, 되돌리기).
"""
import json
import re
import unicodedata
from datetime import datetime, timedelta

from .runs import ACTIVE, COMPLETED
from .masters import name_of
from .store import AREA_NAME, SKIPPED, count_unknown, rates_deaths, run_ident

MANUAL, EDITED = "manual", "edited"
TIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})(:\d{2})?$")
MAX_SECONDS = 24 * 3600
MAX_COUNT = 100000
MAX_TEXT = 4000
MAX_NAME = 40       # 묶음 이름의 글자 수
BLANKS = frozenset("\u115f\u1160\u3164\uffa0\u2800")     # 글자로 치지만 빈칸으로 보이는 것(한글 채움 문자, 빈 점자)
# 편집 기록의 글(edits.summary)에 적힌 판 번호(DB). 보일 때 화면에서 쓰는 말로 바꾼다(Editor.readable)
RUN_IN_SUMMARY = re.compile(r"^판 (\d+)(?:\((.*)\)(?=을 묶음 | 맵 안 시간 | 대가 | 사망 표시 )|(?=의 |에 ))")
MAX_BULK = 2000     # 모름 칸 몰아 정리(rewards.*) 한 번에 고치는 줄 수. 요청 본문(64KB) 안에 들어가는 만큼


class EditError(Exception):
    """고칠 수 없다. 메시지는 사용자에게 그대로 보인다."""


def parse_time(value, what):
    """'YYYY-MM-DD HH:MM[:SS]' -> 'YYYY-MM-DD HH:MM:SS'. 아니면 EditError."""
    m = TIME_RE.match(str(value or "").strip())
    if not m:
        raise EditError(f"{what}을(를) 'YYYY-MM-DD HH:MM' 모양으로 넣으세요.")
    text = f"{m.group(1)} {m.group(2)}{m.group(3) or ':00'}"
    try:
        datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise EditError(f"{what}이(가) 없는 날짜·시각입니다.")
    return text


def parse_int(value, what, low, high):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise EditError(f"{what}은(는) 정수로 넣으세요.")
    if isinstance(value, bool) or not low <= n <= high:
        raise EditError(f"{what}은(는) {low}부터 {high}까지입니다.")
    return n


def parse_name(value):
    """묶음 이름: 앞뒤 공백을 뗀 글. 비어 있으면 None(이름 없음). 줄바꿈이나 보이지 않는 글자(제어, 서식)가
    있거나, 보이는 글자가 하나도 없거나, 길면 EditError. 서식 글자(Cf)는 모두 거절하므로 U+200D로 이은 이모지(가족 등)도 넣을 수
    없다. 보통 이모지와 변형 선택자(U+FE0F)는 된다."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise EditError("묶음 이름은 글자로 넣으세요.")
    name = value.strip()
    kinds = [unicodedata.category(c) for c in name]
    if any(k in ("Cc", "Cf", "Cs", "Zl", "Zp") for k in kinds):
        raise EditError("묶음 이름에 줄바꿈이나 보이지 않는 글자가 들어 있습니다. 여러 그림을 이어 만든 이모지도 넣을 수 없습니다.")
    if name and all(k[0] in "MZ" or c in BLANKS for c, k in zip(name, kinds)):
        raise EditError("묶음 이름에 보이는 글자가 없습니다. 이름을 지우려면 칸을 비우세요.")
    if len(name) > MAX_NAME:
        raise EditError(f"묶음 이름은 {MAX_NAME}자까지입니다(지금 {len(name)}자).")
    return name or None


def named(b):
    """편집 기록과 알림에 적을 묶음: 묶음 3 또는 묶음 3('이름')."""
    return f"묶음 {b['id']}" + (f"('{b['name']}')" if b["name"] else "")


def parse_id(value, what):
    return parse_int(value, what, 1, 2 ** 62)


class Editor:
    """db: sqlite3 연결(Store.db). items(): 시세 항목 목록 [{id, category, ko, ...}](gamedata items.json, 늦게 읽음).
    parse_tablet(원문) -> (해석 dict, same_key). slots: 묶음당 서판 수(설정 tablet_slots). now() -> 시각 글."""

    def __init__(self, db, now, items=None, parse_tablet=None, slots=3, masters=()):
        self.db = db
        self.now = now
        self._items = items
        self._item_index = None
        self.parse_tablet = parse_tablet
        self.slots = slots
        self.masters = list(masters)        # 고를 수 있는 아틀라스 대가 [{id, name}](masters.choices)
        self._columns = {}

    # ---- 읽기 도우미

    def _cols(self, table):
        if table not in self._columns:
            self._columns[table] = [r[1] for r in self.db.execute(f"PRAGMA table_info({table})")]
        return self._columns[table]

    def _row(self, table, row_id):
        cols = self._cols(table)
        row = self.db.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE id=?", (row_id,)).fetchone()
        return dict(zip(cols, row)) if row else None

    def _rows(self, table, where, args):
        cols = self._cols(table)
        return [dict(zip(cols, r)) for r in self.db.execute(
            f"SELECT {', '.join(cols)} FROM {table} WHERE {where} ORDER BY id", args)]

    def _batch(self, bid, what="묶음"):
        b = self._row("batches", parse_id(bid, f"{what} 번호"))
        if b is None:
            raise EditError(f"{what} {bid}이(가) 없습니다(이미 지웠을 수 있습니다).")
        return b

    def _closed_batch(self, bid, what="묶음"):
        b = self._batch(bid, what)
        # 기록 중인 묶음: 그 리그에서 닫히지 않은 가장 나중 묶음(store.open_batch와 같은 판정). 그보다 앞의 닫히지 않은
        # 묶음은 closed_at이 생기기 전의 옛 기록이라 고칠 수 있다
        last_open = self.db.execute("SELECT MAX(id) FROM batches WHERE closed_at IS NULL AND league IS ?",
                                    (b["league"],)).fetchone()[0]
        if b["id"] == last_open:
            raise EditError(f"묶음 {b['id']}은(는) 진행 중입니다. 기록을 끈(Ctrl+F3) 뒤 고치세요.")
        return b

    def _map(self, r):
        """편집 기록에 적을 맵 이름. 모르거나 손으로 추가한 판이면 area 그대로."""
        name = self.db.execute(f"SELECT {AREA_NAME} FROM runs WHERE id=?", (r["id"],)).fetchone()
        return (name and name[0]) or r["area"]

    def _run(self, run_id):
        r = self._row("runs", parse_id(run_id, "판 번호"))
        if r is None:
            raise EditError("그 판이 없습니다(이미 지웠을 수 있습니다).")
        if r["status"] == ACTIVE:
            raise EditError("맵 안에 있는 판은 고칠 수 없습니다.")
        self._closed_batch(r["batch_id"])
        return r

    def _reward(self, reward_id):
        w = self._row("rewards", parse_id(reward_id, "보상 줄 번호"))
        if w is None:
            raise EditError("그 보상 줄이 없습니다(이미 지웠을 수 있습니다).")
        cap = self._row("captures", w["capture_id"])
        if cap is None:
            raise EditError("이 보상 줄의 캡처가 없습니다.")
        return w, self._run(cap["run_id"])

    def _index(self):
        """시세 항목 목록을 처음 쓸 때 한 번 읽는다. {(분류, id): 아이템}."""
        if self._item_index is None:
            if self._items is None:
                raise EditError("아이템 목록이 없습니다. 게임 위 오버레이를 켜 두면 맵 밖에서 저절로 받습니다. 받은 뒤 다시 하세요.")
            try:
                items = self._items()
            except (OSError, ValueError):
                raise EditError("아이템 목록을 읽지 못했습니다. 게임 위 오버레이를 켜 두면 맵 밖에서 저절로 받습니다. 받은 뒤 다시 하세요.")
            self._item_index = {(i["category"], i["id"]): i for i in items}
        return self._item_index

    def item(self, category, item_id):
        """시세 항목에 있는 아이템(요구사항 5). 없으면 EditError."""
        it = self._index().get((str(category), str(item_id)))
        if it is None:
            raise EditError("시세 항목에 없는 아이템입니다. 목록에서 고르세요.")
        return it

    def search_items(self, q, limit=30):
        """시세 항목에서 이름(한국어·영어)에 q가 든 것. [{id, category, name, en}]."""
        q = str(q or "").strip().lower()
        if not q:
            return []
        out = []
        for it in self._index().values():
            if q in (it.get("ko") or "").lower() or q in (it.get("en") or "").lower():
                out.append({"id": it["id"], "category": it["category"], "name": it.get("ko") or it.get("en"),
                            "en": it.get("en")})
                if len(out) >= limit:
                    break
        return out

    # ---- 기록

    def _log(self, op, league, target, summary, before=None, after=None):
        return self.db.execute(
            "INSERT INTO edits (at, op, league, target, summary, before, after) VALUES (?,?,?,?,?,?,?)",
            (self.now(), op, league, target, summary,
             None if before is None else json.dumps(before, ensure_ascii=False),
             None if after is None else json.dumps(after, ensure_ascii=False))).lastrowid

    def _trash(self, edit_id, table, rows, ident=None):
        for r in rows:
            self.db.execute("INSERT INTO trash (edit_id, kind, row_id, ident, data) VALUES (?,?,?,?,?)",
                            (edit_id, table, r["id"], ident(r) if ident else None, json.dumps(r, ensure_ascii=False)))
            self.db.execute(f"DELETE FROM {table} WHERE id=?", (r["id"],))

    def _recount(self, capture_ids):
        for cid in set(capture_ids):
            self.db.execute("UPDATE captures SET unknown=? WHERE id=? AND analyzed_at IS NOT NULL",
                            (count_unknown(self.db, cid), cid))

    def _do(self, fn):
        """편집 하나를 트랜잭션 하나로(실패하면 통째로 되돌린다). 결과 {edit, message, batches(다시 계산할 묶음 id)}."""
        with self.db:
            return fn()

    # ---- 묶음

    def _overlap(self, league, start, end, skip=None):
        """league의 묶음 중 [start, end)와 시간이 겹치는 것의 id. 기록 중인 묶음은 끝이 없고, closed_at이 없는 옛 묶음은
        마지막 판의 끝까지로 본다(store._recording_batch와 같은 구간)."""
        last_open = self.db.execute("SELECT MAX(id) FROM batches WHERE closed_at IS NULL AND league IS ?",
                                    (league,)).fetchone()[0]
        for bid, s, c, last in self.db.execute(
                "SELECT b.id, b.started_at, b.closed_at, CASE WHEN b.closed_at IS NULL THEN (SELECT MAX(COALESCE("
                "r.ended_at, r.started_at)) FROM runs r WHERE r.batch_id = b.id) END FROM batches b WHERE b.league IS ?",
                (league,)):     # 판을 훑는 것은 closed_at이 없는 묶음만(runs에는 batch_id 색인이 없다)
            if bid == skip:
                continue
            c = c or ("9999" if bid == last_open else last or s)
            if start < c and s < end:
                return bid
        return None

    def batch_add(self, league, started_at, closed_at):
        """빈 묶음을 추가한다(닫힌 묶음). 판은 '판 추가'나 '판 옮기기'로 넣는다."""
        start, end = parse_time(started_at, "시작 시각"), parse_time(closed_at, "끝 시각")
        if not start < end:
            raise EditError("끝 시각은 시작 시각보다 뒤여야 합니다.")
        league = str(league or "").strip()[:100] or None
        other = self._overlap(league, start, end)
        if other is not None:
            raise EditError(f"묶음 {other}의 기록 구간과 겹칩니다. 묶음은 시간이 겹치지 않아야 합니다"
                            "(로그를 다시 읽을 때 판이 들어갈 곳이 갈리지 않게).")

        def go():
            bid = self.db.execute("INSERT INTO batches (started_at, league, closed_at, source) VALUES (?,?,?,?)",
                                  (start, league, end, MANUAL)).lastrowid
            eid = self._log("batch.add", league, f"batch:{bid}", f"묶음 {bid} 추가({start} ~ {end})",
                            after=self._row("batches", bid))
            return {"edit": eid, "message": f"묶음 {bid}을(를) 추가했습니다.", "batches": [bid], "batch": bid}
        return self._do(go)

    def batch_name(self, bid, name):
        """묶음 이름을 붙이거나 바꾸거나(None이나 빈 글이면) 지운다. 같은 이름이 여럿이어도 된다. 기록 중인 묶음도 된다.
        source는 바꾸지 않는다('수정됨'은 수치에 드는 것을 고쳤을 때만)."""
        b = self._batch(bid)
        name = parse_name(name)
        if b["name"] == name:
            raise EditError("바뀐 것이 없습니다.")
        quoted = lambda n: f"'{n}'" if n else "없음"

        def go():
            self.db.execute("UPDATE batches SET name=? WHERE id=?", (name, b["id"]))
            eid = self._log("batch.name", b["league"], f"batch:{b['id']}",
                            f"묶음 {b['id']} 이름 {quoted(b['name'])} → {quoted(name)}",
                            before={"name": b["name"]}, after={"name": name})
            return {"edit": eid, "batches": [b["id"]],
                    "message": f"묶음 {b['id']}의 이름을 바꿨습니다: {name}" if name else f"묶음 {b['id']}의 이름을 지웠습니다."}
        return self._do(go)

    def _undo_batch_name(self, bid, before, after, mark):
        b = self._row("batches", bid)
        if b is None:
            raise EditError("고친 대상이 지금은 없습니다(그 뒤에 지웠을 수 있습니다).")
        if b["name"] != after["name"]:
            raise EditError("그 뒤에 다시 고친 값이 있습니다. 나중 편집부터 되돌리세요.")

        def go():
            self.db.execute("UPDATE batches SET name=? WHERE id=?", (before["name"], bid))
            return mark([bid])
        return self._do(go)

    def batch_delete(self, bid):
        b = self._closed_batch(bid)

        def go():
            runs = self._rows("runs", "batch_id=?", (b["id"],))
            run_ids = [r["id"] for r in runs]
            caps = [c for rid in run_ids for c in self._rows("captures", "run_id=?", (rid,))]
            rewards = [w for c in caps for w in self._rows("rewards", "capture_id=?", (c["id"],))]
            tablets = self._rows("tablets", "batch_id=?", (b["id"],))
            eid = self._log("batch.delete", b["league"], f"batch:{b['id']}",
                            f"{named(b)} 삭제(판 {len(runs)}개, 서판 {len(tablets)}장)", before={"id": b["id"]})
            self._trash(eid, "rewards", rewards, _reward_ident)
            self._trash(eid, "captures", caps)
            self._trash(eid, "runs", runs, _run_ident)
            self._trash(eid, "tablets", tablets)
            self._trash(eid, "batches", [b])
            return {"edit": eid, "message": f"{named(b)}을(를) 지웠습니다. [되돌리기]로 돌려놓을 수 있습니다.",
                    "batches": [b["id"]]}
        return self._do(go)

    def tablet_detach(self, tablet_id):
        t = self._row("tablets", parse_id(tablet_id, "서판 번호"))
        if t is None or t["batch_id"] is None:
            raise EditError("떼어 낼 서판이 없습니다.")
        b = self._closed_batch(t["batch_id"])

        def go():
            eid = self._log("tablet.detach", b["league"], f"tablet:{t['id']}",
                            f"묶음 {b['id']}에서 서판 떼기", before={"id": t["id"], "batch_id": b["id"]})
            self._trash(eid, "tablets", [t])
            return {"edit": eid, "message": "서판을 뗐습니다.", "batches": [b["id"]]}
        return self._do(go)

    def tablet_attach(self, bid, tablet_id=None, text=None):
        """묶음에 서판을 붙인다: 이미 등록한 서판(tablet_id)의 원문을 복사하거나, 새 원문(text)을 붙여 넣는다."""
        b = self._closed_batch(bid)
        have = self.db.execute("SELECT COUNT(*) FROM tablets WHERE batch_id=?", (b["id"],)).fetchone()[0]
        if have >= self.slots:
            raise EditError(f"묶음 {b['id']}에 서판이 이미 {have}장 있습니다(최대 {self.slots}장).")
        if tablet_id is not None:
            src = self._row("tablets", parse_id(tablet_id, "서판 번호"))
            if src is None:
                raise EditError("고른 서판이 없습니다.")
            row = (src["text"], src["same_key"], src["info"])
        else:
            text = str(text or "").replace("\r\n", "\n").strip()
            if not text or len(text) > MAX_TEXT:
                raise EditError("서판 원문을 붙여 넣으세요(게임에서 서판에 Ctrl+C).")
            if self.parse_tablet is None:
                raise EditError("서판 원문을 해석하지 못했습니다.")
            info, key = self.parse_tablet(text)
            if info.get("kind") != "tablet":
                raise EditError("서판 원문이 아닙니다(게임에서 서판에 마우스를 올리고 Ctrl+C).")
            row = (text, key, json.dumps(info, ensure_ascii=False))

        def go():
            tid = self.db.execute(
                "INSERT INTO tablets (league, batch_id, registered_at, text, same_key, info) VALUES (?,?,?,?,?,?)",
                (b["league"], b["id"], self.now(), *row)).lastrowid
            eid = self._log("tablet.attach", b["league"], f"tablet:{tid}", f"묶음 {b['id']}에 서판 붙이기",
                            after={"id": tid, "batch_id": b["id"]})
            return {"edit": eid, "message": "서판을 붙였습니다.", "batches": [b["id"]]}
        return self._do(go)

    # ---- 판

    def run_add(self, bid, area, started_at, seconds, died=False):
        """손으로 판을 추가한다(완료 판, 캡처 이미지 없음). 보상은 '보상 추가'로 넣는다."""
        b = self._closed_batch(bid)
        died = self._died(died or False)
        area = str(area or "").strip()
        if not area or len(area) > 80:
            raise EditError("맵 이름을 넣으세요(80자까지).")
        start = parse_time(started_at, "시작 시각")
        secs = parse_int(seconds, "맵 안 시간(초)", 1, MAX_SECONDS)
        end = (datetime.strptime(start, "%Y-%m-%d %H:%M:%S") + timedelta(seconds=secs)).strftime("%Y-%m-%d %H:%M:%S")

        def go():
            rid = self.db.execute(
                "INSERT INTO runs (batch_id, area, seed, level, started_at, ended_at, seconds, deaths, status, source, died, death_rated)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (b["id"], area, 0, 0, start, end, secs, 0, COMPLETED, MANUAL, died, rates_deaths(self.db, start))).lastrowid
            now = self.now()
            self.db.execute(
                "INSERT INTO captures (run_id, run_ended_at, taken_at, image, grid, occupied, analyzed_at, unknown, source)"
                " VALUES (?,?,?,?,?,?,?,?,?)", (rid, end, now, "", "{}", 0, now, 0, MANUAL))
            eid = self._log("run.add", b["league"], f"run:{rid}", f"묶음 {b['id']}에 판 추가({area}, {secs}초)",
                            after={"id": rid, "batch_id": b["id"]})
            return {"edit": eid, "message": "판을 추가했습니다. 보상은 판 화면에서 넣으세요.", "batches": [b["id"]],
                    "run": rid}
        return self._do(go)

    def run_delete(self, run_id):
        r = self._run(run_id)

        def go():
            caps = self._rows("captures", "run_id=?", (r["id"],))
            rewards = [w for c in caps for w in self._rows("rewards", "capture_id=?", (c["id"],))]
            league = self._row("batches", r["batch_id"])["league"]
            eid = self._log("run.delete", league, f"run:{r['id']}", f"묶음 {r['batch_id']}의 판 삭제({self._map(r)})",
                            before={"id": r["id"], "batch_id": r["batch_id"]})
            self._trash(eid, "rewards", rewards, _reward_ident)
            self._trash(eid, "captures", caps)
            self._trash(eid, "runs", [r], _run_ident)
            return {"edit": eid, "message": "판을 지웠습니다. [되돌리기]로 돌려놓을 수 있습니다.",
                    "batches": [r["batch_id"]]}
        return self._do(go)

    def _update(self, table, row, values, op, league, summary, batches):
        before = {k: row[k] for k in values}
        before["source"] = row["source"]
        after = dict(values, source=row["source"] or EDITED)
        if all(before[k] == after[k] for k in values):
            raise EditError("바뀐 것이 없습니다.")

        def go():
            sets = ", ".join(f"{k}=?" for k in after)
            self.db.execute(f"UPDATE {table} SET {sets} WHERE id=?", (*after.values(), row["id"]))
            if table == "rewards":
                self._recount([row["capture_id"]])
            eid = self._log(op, league, f"{table[:-1]}:{row['id']}", summary, before=before, after=after)
            return {"edit": eid, "message": "고쳤습니다.", "batches": batches}
        return self._do(go)

    def run_move(self, run_id, bid):
        r = self._run(run_id)
        src = self._row("batches", r["batch_id"])
        dst = self._closed_batch(bid, "옮길 묶음")
        if dst["id"] == src["id"]:
            raise EditError("같은 묶음입니다.")
        if (dst["league"] or "") != (src["league"] or ""):
            raise EditError("다른 리그의 묶음으로는 옮기지 않습니다(기록은 리그별로 나뉩니다).")
        return self._update("runs", r, {"batch_id": dst["id"]}, "run.move", src["league"],
                            f"판 {r['id']}({self._map(r)})을 묶음 {src['id']} → {dst['id']}로 옮김", [src["id"], dst["id"]])

    def run_seconds(self, run_id, seconds):
        r = self._run(run_id)
        secs = parse_int(seconds, "맵 안 시간(초)", 1, MAX_SECONDS)
        league = self._row("batches", r["batch_id"])["league"]
        return self._update("runs", r, {"seconds": float(secs)}, "run.seconds", league,
                            f"판 {r['id']}({self._map(r)}) 맵 안 시간 {r['seconds']:.0f}초 → {secs}초", [r["batch_id"]])

    @staticmethod
    def _died(value):
        if not isinstance(value, bool):
            raise EditError("사망 표시는 켜거나 끄는 것만 됩니다.")
        return int(value)

    def run_died(self, run_id, died):
        """사망 표시를 켜거나 끈다(판정이 틀렸을 때, 사용자 결정 2026-12-25). 손으로 고친 판이 되어 --replay가 다시 바꾸지 않는다.
        마지막 죽음 하나가 생기거나 없던 것이 되므로 죽은 횟수도 하나 바꾼다(지운 판이 '죽었다 살아 나온 판'으로 세어지지 않게)."""
        r = self._run(run_id)
        value = self._died(died)
        if bool(r["died"]) == died:
            raise EditError("이미 사망한 판입니다." if died else "사망 표시가 없는 판입니다.")
        league = self._row("batches", r["batch_id"])["league"]
        return self._update("runs", r, {"died": value, "deaths": max(0, r["deaths"] + (1 if died else -1))}, "run.died", league,
                            f"판 {r['id']}({self._map(r)}) 사망 표시 {'켬' if died else '끔'}", [r["batch_id"]])

    # 아틀라스 대가(사용자 결정 2026-12-22: 판에 붙는다). source는 바꾸지 않는다: 사용자가 붙이는 구분이라
    # '수정됨'으로 보이지 않고, --replay가 그 판의 시간을 다시 계산하는 것도 막지 않는다(replay는 대가를 쓰지 않는다)

    def _master(self, master):
        if master is not None and master not in [m["id"] for m in self.masters]:
            raise EditError("고를 수 없는 대가입니다(설정 atlas_masters에 있는 것이나 모름).")
        return name_of(self.masters, master)

    def run_master(self, run_id, master):
        """판 하나의 대가를 고친다. None이면 모름."""
        r = self._run(run_id)
        name = self._master(master)
        if r["master"] == master:
            raise EditError(f"이미 {name}입니다.")
        league = self._row("batches", r["batch_id"])["league"]

        def go():
            self.db.execute("UPDATE runs SET master=? WHERE id=?", (master, r["id"]))
            eid = self._log("run.master", league, f"run:{r['id']}",
                            f"판 {r['id']}({self._map(r)}) 대가 {name_of(self.masters, r['master'])} → {name}",
                            before={"master": r["master"]}, after={"master": master})
            return {"edit": eid, "message": f"대가를 바꿨습니다: {name}", "batches": [r["batch_id"]]}
        return self._do(go)

    def runs_master(self, bid, master):
        """묶음의 판(완료, 캡처가 없어 뺀 판) 모두의 대가를 한 번에. 편집 하나, 되돌리기 하나(판마다 앞 값으로)."""
        b = self._closed_batch(bid)
        name = self._master(master)
        rows = [r for r in self._rows("runs", "batch_id=? AND status IN (?, ?)", (b["id"], COMPLETED, SKIPPED))
                if r["master"] != master]
        if not rows:
            raise EditError(f"바꿀 판이 없습니다(판이 없거나 모두 {name}입니다).")

        def go():
            self.db.executemany("UPDATE runs SET master=? WHERE id=?", [(master, r["id"]) for r in rows])
            eid = self._log("runs.master", b["league"], f"batch:{b['id']}", f"묶음 {b['id']}의 판 {len(rows)}개 대가 → {name}",
                            before={"rows": [[r["id"], r["master"]] for r in rows]}, after={"master": master})
            return {"edit": eid, "message": f"판 {len(rows)}개의 대가를 바꿨습니다: {name}", "batches": [b["id"]]}
        return self._do(go)

    def _undo_runs_master(self, bid, before, after, mark):
        """runs.master 되돌리기: 그 판들이 모두 이 묶음에 있고 그 편집 뒤의 값일 때만."""
        self._closed_batch(bid)
        now = {r["id"]: r["master"] for r in self._rows("runs", "batch_id=?", (bid,))}
        if any(rid not in now or now[rid] != after["master"] for rid, _ in before["rows"]):
            raise EditError("그 뒤에 다시 고치거나 옮기거나 지운 판이 있습니다. 나중 편집부터 되돌리세요.")

        def go():
            self.db.executemany("UPDATE runs SET master=? WHERE id=?", [(old, rid) for rid, old in before["rows"]])
            return mark([bid])
        return self._do(go)

    # ---- 보상

    def reward_add(self, run_id, category, item_id, count):
        r = self._run(run_id)
        if r["status"] != COMPLETED:
            raise EditError("캡처가 있는 완료 판(또는 손으로 추가한 판)에만 보상을 넣습니다.")
        caps = self._rows("captures", "run_id=?", (r["id"],))
        if not caps:
            raise EditError("캡처가 없는 판입니다. 캡처를 깜빡한 판은 통계에서 뺍니다(요구사항 4).")
        it = self.item(category, item_id)
        n = parse_int(count, "개수", 1, MAX_COUNT)
        cap = next((c for c in caps if c["source"] == MANUAL), caps[-1])
        league = self._row("batches", r["batch_id"])["league"]

        def go():
            wid = self.db.execute(
                "INSERT INTO rewards (capture_id, row, col, item_id, category, name, count, source)"
                " VALUES (?,?,?,?,?,?,?,?)", (cap["id"], -1, -1, it["id"], it["category"], it["ko"], n, MANUAL)).lastrowid
            self._recount([cap["id"]])
            eid = self._log("reward.add", league, f"reward:{wid}", f"판 {r['id']}에 {it['ko']} {n}개 추가",
                            after={"id": wid})
            return {"edit": eid, "message": f"{it['ko']} {n}개를 넣었습니다.", "batches": [r["batch_id"]]}
        return self._do(go)

    def reward_count(self, reward_id, count):
        w, r = self._reward(reward_id)
        n = parse_int(count, "개수", 1, MAX_COUNT)
        league = self._row("batches", r["batch_id"])["league"]
        return self._update("rewards", w, {"count": n}, "reward.count", league,
                            f"판 {r['id']}의 {w['name'] or '알아보지 못한 칸'} 개수 {w['count'] if w['count'] is not None else '모름'} → {n}",
                            [r["batch_id"]])

    def reward_item(self, reward_id, category, item_id, count=None):
        """보상 줄의 아이템을 정한다(모름 칸을 아이템으로 정하기, 잘못 읽은 아이템 바꾸기). count를 주면 개수도."""
        w, r = self._reward(reward_id)
        it = self.item(category, item_id)
        values = {"item_id": it["id"], "category": it["category"], "name": it["ko"]}
        if count not in (None, ""):
            values["count"] = parse_int(count, "개수", 1, MAX_COUNT)
        league = self._row("batches", r["batch_id"])["league"]
        return self._update("rewards", w, values, "reward.item", league,
                            f"판 {r['id']}의 {w['name'] or '알아보지 못한 칸'} → {it['ko']}", [r["batch_id"]])

    def reward_delete(self, reward_id):
        w, r = self._reward(reward_id)
        league = self._row("batches", r["batch_id"])["league"]

        def go():
            eid = self._log("reward.delete", league, f"reward:{w['id']}",
                            f"판 {r['id']}의 {w['name'] or '알아보지 못한 칸'} {w['count'] or ''}개 삭제".replace(" 개", ""),
                            before={"id": w["id"]})
            self._trash(eid, "rewards", [w], _reward_ident)
            self._recount([w["capture_id"]])
            return {"edit": eid, "message": "보상 줄을 지웠습니다.", "batches": [r["batch_id"]]}
        return self._do(go)

    # ---- 모름 칸 몰아 정리(통계 화면의 [정리할 것], unknown_cells.py)
    # 여러 보상 줄을 편집 하나(트랜잭션 하나, 되돌리기 하나)로 고친다. 규칙은 한 줄씩 고칠 때와 같다: 시세 항목의
    # 아이템만, 아이템과 개수만, 기록 중인 묶음과 맵 안의 판은 고치지 않는다. 사용자가 고른 줄에만 사용자가 고른 것을 넣는다.

    def _fetch(self, table, ids):
        cols = self._cols(table)
        out = {}
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            for row in self.db.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE id IN ({', '.join('?' * len(chunk))})",
                                       chunk):
                out[row[0]] = dict(zip(cols, row))
        return out

    def _where_rewards(self, cap_ids):
        """{캡처 id: (판 상태, 묶음 id, 리그)}."""
        ids = sorted(cap_ids)
        out = {}
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            for cid, status, bid, league in self.db.execute(
                    "SELECT c.id, r.status, r.batch_id, b.league FROM captures c JOIN runs r ON r.id = c.run_id"
                    f" JOIN batches b ON b.id = r.batch_id WHERE c.id IN ({', '.join('?' * len(chunk))})", chunk):
                out[cid] = (status, bid, league)
        return out

    def _bulk_rewards(self, ids):
        """고를 보상 줄들. (줄들(준 순서, 겹친 것은 하나), 리그, 묶음 id들). 고칠 수 없는 줄이 하나라도 있으면 EditError."""
        if not isinstance(ids, (list, tuple)) or not ids:
            raise EditError("정리할 칸을 고르세요.")
        if len(ids) > MAX_BULK:
            raise EditError(f"한 번에 {MAX_BULK:,}칸까지 고칩니다. 나머지는 다음에 고르세요.")
        wanted = list(dict.fromkeys(parse_id(v, "보상 줄 번호") for v in ids))
        rows = self._fetch("rewards", wanted)
        gone = [n for n in wanted if n not in rows]
        if gone:
            raise EditError(f"고른 칸 중 {len(gone)}개가 지금은 없습니다(이미 고쳤거나 지웠을 수 있습니다). 화면을 다시 불러오세요.")
        where = self._where_rewards({w["capture_id"] for w in rows.values()})
        if any(w["capture_id"] not in where for w in rows.values()):
            raise EditError("판이나 캡처가 없는 줄이 있습니다. 화면을 다시 불러오세요.")
        leagues = {(lg or "") for _, _, lg in where.values()}
        if len(leagues) > 1:
            raise EditError("다른 리그의 칸이 섞여 있습니다(기록은 리그별로 나뉩니다).")
        if any(status == ACTIVE for status, _, _ in where.values()):
            raise EditError("맵 안에 있는 판의 칸은 고칠 수 없습니다.")
        batches = sorted({bid for _, bid, _ in where.values()})
        for bid in batches:
            self._closed_batch(bid)
        league = next(iter(where.values()))[2]
        return [rows[n] for n in wanted], league, batches

    def _bulk_update(self, op, league, rows, values_of, summary, message, batches):
        """rows의 줄마다 values_of(줄) -> 바꿀 값(dict). 바뀌는 줄만 고치고 편집 하나로 남긴다."""
        before, after = {}, {}
        for w in rows:
            values = values_of(w)
            b = dict({k: w[k] for k in values}, source=w["source"])
            a = dict(values, source=w["source"] or EDITED)
            if any(b[k] != a[k] for k in values):
                before[str(w["id"])], after[str(w["id"])] = b, a
        if not after:
            raise EditError("바뀐 것이 없습니다.")
        caps = {w["capture_id"] for w in rows if str(w["id"]) in after}

        def go():
            for rid, vals in after.items():
                self.db.execute(f"UPDATE rewards SET {', '.join(f'{k}=?' for k in vals)} WHERE id=?",
                                (*vals.values(), int(rid)))
            self._recount(caps)
            eid = self._log(op, league, f"rewards:{len(after)}", summary(len(after)),
                            before={"rows": before}, after={"rows": after})
            return {"edit": eid, "message": message(len(after)), "batches": batches, "changed": len(after)}
        return self._do(go)

    def rewards_item(self, rewards, category, item_id, count=None):
        """고른 칸들의 아이템을 정한다(같아 보이는 모름 칸 묶음). count를 주면 모두 그 개수, 안 주면 칸마다 읽은 개수."""
        rows, league, batches = self._bulk_rewards(rewards)
        it = self.item(category, item_id)
        n = None if count in (None, "") else parse_int(count, "개수", 1, MAX_COUNT)
        if n is None:
            blind = sum(1 for w in rows if w["count"] is None)
            if blind:
                raise EditError(f"개수를 읽지 못한 칸이 {blind}개 있습니다. 개수를 넣거나 그 칸을 빼세요.")
        values = {"item_id": it["id"], "category": it["category"], "name": it["ko"]}
        if n is not None:
            values["count"] = n
        each = f" {n}개씩" if n is not None else ""
        return self._bulk_update(
            "rewards.item", league, rows, lambda w: values,
            lambda k: f"알아보지 못한 칸 {k}개 → {it['ko']}{each} (묶음 {len(batches)}개)",
            lambda k: f"{k}칸을 {it['ko']}(으)로 정했습니다.", batches)

    def rewards_count(self, counts):
        """칸마다 개수를 정한다(아이템은 알고 개수를 모르는 칸). counts: [[보상 줄 번호, 개수], ...]."""
        if not isinstance(counts, (list, tuple)) or not counts:
            raise EditError("개수를 넣은 칸이 없습니다.")
        want = {}
        for pair in counts:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise EditError("개수를 읽지 못했습니다.")
            want[parse_id(pair[0], "보상 줄 번호")] = parse_int(pair[1], "개수", 1, MAX_COUNT)
        rows, league, batches = self._bulk_rewards(list(want))
        return self._bulk_update(
            "rewards.count", league, rows, lambda w: {"count": want[w["id"]]},
            lambda k: f"알아보지 못한 칸 {k}개의 개수 정함 (묶음 {len(batches)}개)",
            lambda k: f"{k}칸의 개수를 정했습니다.", batches)

    def rewards_delete(self, rewards):
        """고른 칸들을 '보상 아님'으로 치운다(보상 줄 지우기와 같다: 휴지통으로, 다시 분석해도 채우지 않는다)."""
        rows, league, batches = self._bulk_rewards(rewards)

        def go():
            eid = self._log("rewards.delete", league, f"rewards:{len(rows)}",
                            f"알아보지 못한 칸 {len(rows)}개를 보상 아님으로 치움 (묶음 {len(batches)}개)",
                            before={"ids": [w["id"] for w in rows]})
            self._trash(eid, "rewards", rows, _reward_ident)
            self._recount({w["capture_id"] for w in rows})
            return {"edit": eid, "message": f"{len(rows)}칸을 보상 아님으로 치웠습니다. [되돌리기]로 돌려놓을 수 있습니다.",
                    "batches": batches, "changed": len(rows)}
        return self._do(go)

    def _undo_bulk(self, before, after, mark):
        """rewards.item·rewards.count 되돌리기. 고친 칸이 모두 그 편집 뒤의 값일 때만(하나라도 그 뒤에 다시 고쳤거나
        지웠으면 거절하고 나중 편집부터 되돌리게 한다)."""
        rows = self._fetch("rewards", [int(k) for k in after])
        if len(rows) != len(after):
            raise EditError("고친 칸 중 지금은 없는 것이 있습니다(그 뒤에 지웠을 수 있습니다). 그것부터 되돌리세요.")
        if any(rows[int(k)][c] != v for k, vals in after.items() for c, v in vals.items()):
            raise EditError("그 뒤에 다시 고친 칸이 있습니다. 나중 편집부터 되돌리세요.")
        caps = {w["capture_id"] for w in rows.values()}
        batches = sorted({bid for _, bid, _ in self._where_rewards(caps).values()})
        for bid in batches:
            self._closed_batch(bid)

        def go():
            for rid, vals in before.items():
                self.db.execute(f"UPDATE rewards SET {', '.join(f'{k}=?' for k in vals)} WHERE id=?",
                                (*vals.values(), int(rid)))
            self._recount(caps)
            return mark(batches)
        return self._do(go)

    # ---- 기록 보기와 되돌리기

    def list_edits(self, limit=200):
        cols = ("id", "at", "op", "league", "target", "summary", "undone_at")
        out = [dict(zip(cols, r)) for r in self.db.execute(
            f"SELECT {', '.join(cols)} FROM edits ORDER BY id DESC LIMIT ?", (int(limit),))]
        numbers = {}
        for e in out:
            e["summary"] = self.readable(e["summary"], numbers)
        return out

    def readable(self, summary, numbers=None):
        """편집 기록의 글에서 판의 DB 번호를 '묶음 N의 n번째 판(맵 이름)'으로 바꾼다. 순번은 판을 지우거나 옮기면 바뀌므로 저장하지
        않고 볼 때 정한다(예전에 남긴 기록도 같게 보인다). 지운 판은 맵 이름과 시작 시각으로. numbers: 묶음마다 센 순번을 다시 쓰는 곳."""
        m = RUN_IN_SUMMARY.match(summary)
        if not m:
            return summary
        numbers = {} if numbers is None else numbers
        rid = int(m.group(1))
        r = self._row("runs", rid)
        if r is not None:
            if r["batch_id"] not in numbers:        # 화면의 판 순번과 같은 판들, 같은 차례(webdata.SHOWN)
                numbers[r["batch_id"]] = {i: n for n, (i,) in enumerate(self.db.execute(
                    "SELECT id FROM runs WHERE batch_id=? AND status IN (?, ?, ?) ORDER BY started_at, id",
                    (r["batch_id"], COMPLETED, SKIPPED, ACTIVE)), 1)}
            n = numbers[r["batch_id"]].get(rid)
            label = f"묶음 {r['batch_id']}의 " + (f"{n}번째 " if n else "") + f"판({self._map(r)})"
        else:
            gone = self.db.execute("SELECT data FROM trash WHERE kind='runs' AND row_id=? ORDER BY id DESC LIMIT 1",
                                   (rid,)).fetchone()
            if gone:
                r = json.loads(gone[0])
                name = None if r.get("source") == MANUAL else self.db.execute(
                    "SELECT name FROM area_names WHERE area=?", (r["area"],)).fetchone()
                label = f"지운 판({name[0] if name else r['area']}, {r['started_at'][5:16]} 시작)"
            else:       # 손으로 추가한 것을 되돌려 휴지통에도 없다
                label = "지운 판" + (f"({m.group(2)})" if m.group(2) else "")
        return label + summary[m.end():]

    def undo(self, edit_id):
        e = self._row("edits", parse_id(edit_id, "편집 번호"))
        if e is None:
            raise EditError("그 편집 기록이 없습니다.")
        if e["undone_at"]:
            raise EditError("이미 되돌린 편집입니다.")
        before = json.loads(e["before"]) if e["before"] else None
        after = json.loads(e["after"]) if e["after"] else None
        kind, _, tid = e["target"].partition(":")
        op = e["op"]
        summary = self.readable(e["summary"])

        def mark(batches):
            self.db.execute("UPDATE edits SET undone_at=? WHERE id=?", (self.now(), e["id"]))
            return {"edit": e["id"], "message": f"되돌렸습니다: {summary}", "batches": batches}

        if op.endswith(".delete") or op == "tablet.detach":
            return self._do(lambda: mark(self._restore(e["id"])))
        if op in ("batch.add", "run.add", "reward.add", "tablet.attach"):
            return self._do(lambda: mark(self._remove_added(op, int(tid))))
        if op in ("rewards.item", "rewards.count"):         # 여러 칸을 한 번에 고친 것(rewards.delete는 위의 지우기)
            return self._undo_bulk(before["rows"], after["rows"], mark)
        # 값 바꾸기: 지금 값이 그 편집 뒤의 값일 때만(뒤에 다시 고쳤으면 나중 편집부터 되돌린다)
        if op == "batch.phase":
            # 2026-12-23에 뺀 단계(초반·후반)를 고친 옛 기록. 이제 읽지도 쓰지도 않는 칸이라 건드리지 않고 알리기만 한다
            raise EditError("묶음의 단계(초반·후반)는 이제 쓰지 않아 되돌리지 않습니다. 통계에는 영향이 없습니다.")
        if op == "batch.name":
            return self._undo_batch_name(int(tid), before, after, mark)
        if op == "runs.master":
            return self._undo_runs_master(int(tid), before, after, mark)
        table = {"run": "runs", "reward": "rewards"}[kind]
        row = self._row(table, int(tid))
        if row is None:
            raise EditError("고친 대상이 지금은 없습니다(그 뒤에 지웠을 수 있습니다).")
        if any(row[k] != v for k, v in after.items()):
            raise EditError("그 뒤에 다시 고친 값이 있습니다. 나중 편집부터 되돌리세요.")
        batches = [row["batch_id"]] if table == "runs" else [self._batch_of_capture(row["capture_id"])]
        if op == "run.move":
            batches = [before["batch_id"], after["batch_id"]]
            self._closed_batch(before["batch_id"])
        self._closed_batch(batches[-1])

        def go():
            sets = ", ".join(f"{k}=?" for k in before)
            self.db.execute(f"UPDATE {table} SET {sets} WHERE id=?", (*before.values(), row["id"]))
            if table == "rewards":
                self._recount([row["capture_id"]])
            return mark(batches)
        return self._do(go)

    def _batch_of_capture(self, cid):
        row = self.db.execute("SELECT r.batch_id FROM captures c JOIN runs r ON r.id=c.run_id WHERE c.id=?",
                              (cid,)).fetchone()
        return row[0] if row else None

    def _remove_added(self, op, tid):
        if op == "batch.add":
            b = self._closed_batch(tid)
            n = self.db.execute("SELECT (SELECT COUNT(*) FROM runs WHERE batch_id=?) +"
                                " (SELECT COUNT(*) FROM tablets WHERE batch_id=?)", (tid, tid)).fetchone()[0]
            if n:
                raise EditError("이 묶음에 판이나 서판이 있습니다. 먼저 옮기거나 지우세요.")
            self.db.execute("DELETE FROM batches WHERE id=?", (tid,))
            return [b["id"]]
        if op == "run.add":
            r = self._run(tid)
            caps = [c["id"] for c in self._rows("captures", "run_id=?", (tid,))]
            for cid in caps:
                self.db.execute("DELETE FROM rewards WHERE capture_id=?", (cid,))
            self.db.execute("DELETE FROM captures WHERE run_id=?", (tid,))
            self.db.execute("DELETE FROM runs WHERE id=?", (tid,))
            return [r["batch_id"]]
        if op == "tablet.attach":
            t = self._row("tablets", tid)
            if t is None:
                raise EditError("붙인 서판이 지금은 없습니다.")
            self._closed_batch(t["batch_id"])
            self.db.execute("DELETE FROM tablets WHERE id=?", (tid,))
            return [t["batch_id"]]
        w, r = self._reward(tid)        # reward.add
        self.db.execute("DELETE FROM rewards WHERE id=?", (tid,))
        self._recount([w["capture_id"]])
        return [r["batch_id"]]

    def _restore(self, edit_id):
        """지운 행을 원래 표로 돌려놓는다(같은 id). 부모(묶음, 판, 캡처)가 없으면 EditError."""
        order = ("batches", "tablets", "runs", "captures", "rewards")
        rows = {k: [] for k in order}
        for kind, data in self.db.execute("SELECT kind, data FROM trash WHERE edit_id=? ORDER BY id", (edit_id,)):
            rows[kind].append(json.loads(data))
        batches = set()
        for kind in order:
            for r in rows[kind]:
                parent = {"tablets": ("batches", "batch_id"), "runs": ("batches", "batch_id"),
                          "captures": ("runs", "run_id"), "rewards": ("captures", "capture_id")}.get(kind)
                if parent and r[parent[1]] is not None and self._row(parent[0], r[parent[1]]) is None:
                    raise EditError("돌려놓을 곳(묶음이나 판)이 지금은 없습니다. 그것부터 되돌리세요.")
                if kind == "batches" and r["closed_at"]:
                    other = self._overlap(r["league"], r["started_at"], r["closed_at"])
                    if other is not None:
                        raise EditError(f"그 뒤에 만든 묶음 {other}과(와) 시간이 겹쳐 돌려놓지 못합니다.")
                if kind in ("runs", "tablets") or kind == "batches":
                    bid = r["id"] if kind == "batches" else r["batch_id"]
                    if bid is not None:
                        batches.add(bid)
                cols = [c for c in self._cols(kind) if c in r]
                self.db.execute(f"INSERT INTO {kind} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                [r[c] for c in cols])
                if kind == "rewards":
                    self._recount([r["capture_id"]])
                    batches.add(self._batch_of_capture(r["capture_id"]))
        for bid in batches:
            self._closed_batch(bid)
        self.db.execute("DELETE FROM trash WHERE edit_id=?", (edit_id,))
        return sorted(b for b in batches if b is not None)


def _run_ident(r):
    return run_ident(r["area"], r["seed"], r["started_at"])


def _reward_ident(w):
    return f"{w['capture_id']}|{w['row']}|{w['col']}" if w["row"] >= 0 else None
