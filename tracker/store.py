"""판 기록, 보상 캡처, 분석 결과를 SQLite에 저장한다. 가격은 저장하지 않는다(통계를 볼 때 계산한다).

기록 켜기·끄기 = 묶음 열기·닫기(사용자 결정 2026-12-09, 주 세션 해석)
- 묶음은 사용자가 기록 키(Ctrl+F3)로 연다(start_recording). 연 시각이 batches.started_at이다.
  다시 누르면 닫는다(close_batch, 닫은 시각이 closed_at). 판 수로 자동으로 넘기지 않고, 판이 시작될 때 저절로 열지도 않는다.
- 묶음이 열려 있는 동안이 '기록 중'이다. 묶음은 리그(league)별로 따로 연다.
- 판은 시작 시각이 어떤 묶음의 기록 구간(started_at ~ closed_at, 열려 있으면 끝 없음) 안에 있을 때만 기록한다.
  기록이 꺼져 있을 때 시작한 판, 기록을 켜기 전에 이미 맵 안이던 판은 기록하지 않는다(insert가 None).
  옛 묶음(이 규칙 전, 첫 판이 시작될 때 열린 묶음)은 started_at이 첫 판 시작이고, closed_at이 없으면 마지막 판의 끝을
  구간 끝으로 본다.

같은 판(지역+시드+시작 시각)은 한 번만 저장한다. 로그를 다시 읽어도(--replay) 기록이 늘지 않는다.
--replay로 읽는 판 중 기록에 없는 것은 기록 구간 안에 시작한 판만 그 묶음에 넣고, 새 묶음을 열거나 다른 판을
건드리지 않는다. 죽어서 지운 판을 다시 읽어도 기존 기록이 그대로이게 하려는 것이다.

보상
- 캡처는 가장 최근에 끝난 판에 붙는다.
- 같은 귀환에서 다시 찍으면 그 캡처를 덮어쓴다(잘못 찍은 것 고치기).
  캡처한 뒤 그 판이 다시 열렸다가(같은 맵 재입장) 끝났으면 캡처를 하나 더 붙인다. 판의 보상은 캡처들의 합이다.
- 다음 판이 시작되거나 묶음을 닫을 때까지 캡처가 없던 완료 판은 SKIPPED가 되어 통계에서 빠진다.
  사용자는 판이 끝나면 보상을 보관함에 넣으므로, 캡처 없이 지나간 판의 보상은 알 수 없다.
- 캡처할 때는 화면 이미지만 저장한다. 아이템 인식(분석)은 따로 띄운 프로세스가 한다(캡처 직후 analyze-capture, 나머지는 stats).

- 캡처에 찍힌 경로석·서판(들고 다니는 것)과 주얼은 보상에도 모름 칸에도 넣지 않는다(사용자 결정 2026-12-22, 23). 뺀 칸은
  captures.excluded에 자리와 종류만 남긴다. 붉은 바탕의 모르는 칸(미확인이거나 쓸 수 없는 장비)도 같다(2026-12-25). 여러 칸짜리 아이템(장비)도 직사각형 하나로 같은 곳에 남긴다.
- 어느 종류까지 가려 봤는지(와 글자를 읽은 방법, inventory.READ·large.PLAIN·vet.DOUBT)는 captures.judged에 남긴다(아이콘을 받기 전에 분석한 캡처, 나중에 생긴 종류). 가려 보지 않은
  종류가 있으면 stats가 모름 칸만 한 번 다시 본다(analysis.recheck, recheck_large).

서판·경로석 (사용자가 Ctrl+C로 복사한 텍스트를 등록 키로 등록)
- 원문을 그대로 저장하는 것이 기준이다. 해석 결과(info, JSON)는 원문에서 다시 만들 수 있는 파생값이다.
- 서판은 묶음에 붙는다(tablets 표). 기록이 꺼져 있으면(열린 묶음이 없으면) 다음에 여는 묶음을 기다리고
  (batch_id NULL), 기록을 켤 때 그 묶음에 붙는다.
  묶음마다 tablet_slots개까지(0장도 된다). 같은 서판(잔여 사용 횟수만 다른 원문)은 사용자가 맞다고 할 때만 더한다.
- 경로석은 판에 붙는다(runs.waystone). 기록되는 판 중 다음에 시작하는 판을 기다린다(state 표의 pending_waystone:리그,
  다시 등록하면 바뀜). 경로석은 맵에 들어가면 소모되므로 이미 시작한 판에는 붙이지 않는다. 등록 시각 이후에 시작한
  판에만 붙는다(지난 로그를 다시 읽을 때 옛 판에 붙지 않게).

아틀라스 대가(사용자 결정 2026-12-22, masters.py)
- 대가는 판에 붙는다. 사용자가 고른 지금 대가를 리그별로 state 표의 master:리그에 두고(없으면 정하지 않음), 판이 시작될 때
  그 값을 runs.master에 적는다. 판이 진행 중일 때 바꾸면 그 판의 값도 고친다(set_run_master). NULL은 모름이다(옛 판, 정하지 않은 동안의 판, 손으로 추가한 판).
- 적은 값은 같은 맵에 다시 들어가도, 로그를 다시 읽어도(--replay) 바꾸지 않는다(update가 쓰지 않는다). --replay가 새로
  넣는 판은 그때의 대가를 알 수 없으므로 NULL이다. 지난 판은 통계 화면에서 고친다(edits.run_master, runs_master).

맵 이름(사용자 결정 2026-12-22, mapnames.py)
- 로그에서 읽은 지역 ID → 이름을 area_names 표에 한 번씩만 둔다. 판에는 지역 ID만 있고 이름은 읽을 때 붙인다. 그래서
  이름을 알기 전에 기록한 판에도 보인다. 손으로 추가한 판의 area는 사용자가 적은 글이므로 이 표를 보지 않는다.
"""
import json
import os
import sqlite3
from datetime import datetime

from .runs import ACTIVE, COMPLETED

SKIPPED = "skipped"     # 캡처 없이 지나간 완료 판

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    tablets TEXT            -- 쓰지 않음(서판은 여러 개라 tablets 표에 둔다)
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    area TEXT NOT NULL,
    seed INTEGER NOT NULL,
    level INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    seconds REAL NOT NULL DEFAULT 0,
    deaths INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_identity ON runs (area, seed, started_at);
CREATE INDEX IF NOT EXISTS runs_left_died ON runs (id) WHERE status = 'died';   -- 옛 버전이 쓴 줄을 열 때마다 찾는다(보통 비어 있음)
CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL     -- watch가 읽은 로그 위치와 진행 중인 판(JSON)
);
CREATE TABLE IF NOT EXISTS captures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    run_ended_at TEXT,              -- 캡처할 때 그 판이 끝난 시각. 같은 귀환인지 가리는 데 쓴다
    taken_at TEXT NOT NULL,
    image TEXT NOT NULL,            -- 캡처 이미지 파일 이름(captures_path 아래)
    grid TEXT NOT NULL,             -- 이미지 안에서 읽을 칸의 위치(JSON: x, y, pitch, cols, rows, left, top)
    occupied INTEGER,               -- 캡처 직후 밝기로 센 아이템이 있는 칸 수(대략)
    analyzed_at TEXT,               -- 분석한 시각. NULL이면 아직 분석하지 않았다
    unknown INTEGER                 -- 분석에서 모름인 칸 수
);
CREATE INDEX IF NOT EXISTS captures_run ON captures (run_id);
CREATE TABLE IF NOT EXISTS rewards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id INTEGER NOT NULL REFERENCES captures(id),
    row INTEGER NOT NULL,           -- 읽을 영역의 첫 칸부터 센 행과 열(0부터)
    col INTEGER NOT NULL,
    dx INTEGER NOT NULL DEFAULT 0,  -- 아이콘을 비교한 자리를 칸 위치에서 옮긴 양(px)
    dy INTEGER NOT NULL DEFAULT 0,
    item_id TEXT,                   -- 시세 항목 id(poe.ninja). 모르면 NULL
    category TEXT,
    name TEXT,                      -- 한국어 이름. 모르면 NULL
    count INTEGER,                  -- 개수. 모르면 NULL
    guess TEXT                      -- 모름일 때 1순위 후보(한국어 이름)
);
CREATE INDEX IF NOT EXISTS rewards_capture ON rewards (capture_id);
CREATE TABLE IF NOT EXISTS tablets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    league TEXT,
    batch_id INTEGER REFERENCES batches(id),    -- NULL이면 다음에 열리는 묶음을 기다린다
    registered_at TEXT NOT NULL,
    text TEXT NOT NULL,             -- 복사한 원문(줄바꿈만 LF로 맞춤)
    same_key TEXT NOT NULL,         -- 원문에서 잔여 사용 횟수의 수를 지운 것(같은 서판인지)
    info TEXT                       -- 해석 결과(JSON). 원문에서 다시 만들 수 있다
);
CREATE INDEX IF NOT EXISTS tablets_batch ON tablets (batch_id);
CREATE TABLE IF NOT EXISTS edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,               -- 고친 시각
    op TEXT NOT NULL,               -- 무엇을(edits.OPS)
    league TEXT,
    target TEXT NOT NULL,           -- 대상("batch:3", "run:12", "reward:55", "tablet:4")
    summary TEXT NOT NULL,          -- 사람이 읽는 한 줄
    before TEXT,                    -- 바꾸기 전 값(JSON). 추가면 NULL
    after TEXT,                     -- 바꾼 뒤 값(JSON). 삭제면 NULL(지운 행은 trash에)
    undone_at TEXT                  -- 되돌린 시각. NULL이면 살아 있는 편집
);
CREATE TABLE IF NOT EXISTS trash (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edit_id INTEGER NOT NULL,       -- 지운 편집(edits.id). 되돌리면 원래 표로 돌려놓고 이 행을 지운다
    kind TEXT NOT NULL,             -- 원래 표(batches, runs, captures, rewards, tablets)
    row_id INTEGER NOT NULL,
    ident TEXT,                     -- runs: 지역|시드|시작 시각(로그를 다시 읽어도 되살리지 않게), rewards: 캡처|행|열
    data TEXT NOT NULL              -- 원래 행(JSON, 모든 칸)
);
CREATE INDEX IF NOT EXISTS trash_ident ON trash (kind, ident);
CREATE TABLE IF NOT EXISTS answers (    -- 사용자가 답한 칸의 그림(remember.py). 편집 기록에서 뽑으므로 지워도 다시 만들어진다. 리그와 무관
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reward_id INTEGER NOT NULL UNIQUE,      -- 답한 보상 줄(rewards나 trash)
    edit_id INTEGER NOT NULL,
    capture_id INTEGER NOT NULL,
    row INTEGER NOT NULL,
    col INTEGER NOT NULL,
    cell INTEGER NOT NULL,          -- 칸 크기(px)
    kind TEXT NOT NULL,             -- 'item'(아이템을 정함), 'out'(보상 아님)
    item_id TEXT,
    category TEXT,
    name TEXT,
    picture BLOB,                   -- 칸의 픽셀(RGB, zlib). NULL이면 같은 그림이 same_as에 있거나 기억할 그림이 없다(거의 빈 칸)
    same_as INTEGER,                -- 같은 그림, 같은 답인 answers.id
    clash INTEGER,                  -- 같은 그림인데 답이 다른 answers.id(화면에 알리는 데만 쓴다)
    learned_at TEXT NOT NULL,
    forgotten_at TEXT               -- 사용자가 지운 때. 쓰지 않고, 같은 편집에서 다시 만들지도 않는다
);
CREATE TABLE IF NOT EXISTS area_names (
    area TEXT PRIMARY KEY,          -- 지역 ID(runs.area)
    name TEXT NOT NULL              -- 게임이 로그에 적은 이름(게임 언어)
);
"""

# runs를 읽는 SELECT에 넣는 맵 이름 칸. 모르면 NULL. 손으로 추가한 판은 area가 사용자가 적은 글이라 찾지 않는다
AREA_NAME = ("(SELECT n.name FROM area_names n WHERE n.area = runs.area AND runs.source IS NOT 'manual')")

# 기존 표에 더한 칸. 오래된 DB를 열면 없는 칸만 더한다.
COLUMNS = {
    "batches": [
        ("league", "TEXT"),
        ("closed_at", "TEXT"),      # 사용자가 묶음을 닫은 시각. NULL이면 열려 있다
        ("source", "TEXT"),         # 손으로 고친 것: NULL(기록 그대로), 'manual'(손으로 추가), 'edited'(손으로 고침)
        ("name", "TEXT"),           # 사용자가 통계 화면에서 붙인 이름(edits.batch_name). NULL이면 번호로만 보인다
        ("phase", "TEXT"),          # 쓰지 않는다(2026-12-23에 뺀 단계). 옛 기록의 값을 지우지 않으려고 칸만 둔다
    ],
    "runs": [
        ("waystone", "TEXT"),       # 경로석 원문
        ("waystone_info", "TEXT"),  # 경로석 해석 결과(JSON). 원문에서 다시 만들 수 있다
        ("master", "TEXT"),         # 판이 시작될 때의 아틀라스 대가(설정 atlas_masters의 id). NULL이면 모름
        ("source", "TEXT"),         # 위와 같다. 손으로 고친 판은 로그를 다시 읽어도 바꾸지 않는다
        ("died", "INTEGER"),        # 죽어서 끝난 판이면 1, 아니면 0. NULL은 이 칸이 생기기 전의 판(그때는 죽은 판을 지웠다)
        ("death_rated", "INTEGER"),     # 1이면 사망률에 넣는 판(죽은 판을 기록하기 시작한 뒤에 시작한 판, rates_deaths). 그 밖은 NULL
    ],
    "captures": [
        ("run_ended_at", "TEXT"),
        ("excluded", "TEXT"),       # 보상에서 뺀 칸(JSON [[행, 열, 종류], ...], 여러 칸짜리는 뒤에 행 수, 열 수). NULL이면 없음
        ("judged", "TEXT"),         # 가려 본 종류(쉼표로 이음). NULL이면 judged_kinds가 excluded로 짐작한다
        ("source", "TEXT"),         # 'manual': 손으로 추가한 판의 보상을 담는 자리(이미지 없음, 분석하지 않음)
    ],
    "rewards": [
        ("source", "TEXT"),         # 'manual'(손으로 추가), 'edited'(손으로 고침). 다시 분석해도 덮어쓰지 않는다
        ("rows", "INTEGER"),        # 여러 칸짜리 시세 아이템이 차지한 행 수와 열 수((row, col)이 첫 칸). NULL이면 한 칸
        ("cols", "INTEGER"),
        ("remembered", "INTEGER"),  # 사용자가 전에 답한 그림이라 그 답으로 정한 줄이면 answers.id
    ],
}

CAPTURE_COLUMNS = "id, run_id, run_ended_at, taken_at, image, grid, occupied, analyzed_at, unknown"


def run_ident(area, seed, started_at):
    """판의 정체(같은 판인지 가리는 값). 손으로 지운 판을 로그를 다시 읽어도 되살리지 않는 데 쓴다."""
    return f"{area}|{seed}|{started_at}"


DEATHS_SINCE = "deaths_since"       # state 표의 키: 이 기록에서 죽은 판을 남기기 시작한 시각


def rates_deaths(db, started_at):
    """그때 시작한 판을 사망률에 넣는지(runs.death_rated에 넣을 값): 넣으면 1, 이 기능 전의 판이면 None.
    그때의 판은 산 판과 죽은 판이 고르게 남아 있지 않아 로그를 다시 읽거나 손으로 고쳐도 넣지 않는다."""
    row = db.execute("SELECT value FROM state WHERE key=?", (DEATHS_SINCE,)).fetchone()
    return 1 if row and started_at >= row[0] else None


def count_unknown(db, capture_id):
    """그 캡처의 모름 칸 수(아이템이나 개수를 모르는 줄)."""
    return db.execute("SELECT COUNT(*) FROM rewards WHERE capture_id=? AND (item_id IS NULL OR count IS NULL)",
                      (capture_id,)).fetchone()[0]


ICON_KINDS = ("waystone", "tablet")     # judged 칸이 없던 때(2026-12-22) 가려 보던 종류


def excluded_list(value):
    """captures.excluded를 읽는다: [[행, 열, 종류, 행 수, 열 수]]. 한 칸짜리는 1, 1. NULL이거나 읽지 못하면 빈 목록."""
    try:
        out = json.loads(value) if value else []
    except ValueError:
        return []
    return [[*e, 1, 1][:5] if len(e) < 5 else e[:5] for e in out] if isinstance(out, list) else []


def excluded_kinds(values):
    """captures.excluded 값들에서 종류마다 센 것 {종류: 개수}. 여러 칸짜리는 직사각형 하나를 하나로 센다."""
    out = {}
    for value in values:
        for e in excluded_list(value):
            out[e[2]] = out.get(e[2], 0) + 1
    return out


def excluded_area(entry):
    """excluded의 한 줄이 차지한 칸들 {(행, 열)}."""
    row, col, _, rows, cols = [*entry, 1, 1][:5] if len(entry) < 5 else entry[:5]
    return {(r, c) for r in range(row, row + rows) for c in range(col, col + cols)}


def reward_area(row, col, rows=None, cols=None):
    """보상 한 줄이 차지한 칸들 {(행, 열)}."""
    return {(r, c) for r in range(row, row + (rows or 1)) for c in range(col, col + (cols or 1))}


def judged_kinds(judged, excluded):
    """그 캡처에서 가려 본 종류들. judged가 NULL이고 excluded가 있으면 경로석·서판만 가려 본 캡처다."""
    return set(judged.split(",")) - {""} if judged is not None else set(ICON_KINDS if excluded is not None else ())


class NoTarget(Exception):
    """캡처나 묶음 닫기를 할 대상이 없다. 메시지는 사용자에게 그대로 보여 준다."""


class Busy(NoTarget):
    """맵 안에 있는 판이 있어 지금은 할 수 없다."""


class SameTablet(NoTarget):
    """같은 서판이 이미 등록돼 있다. 사용자가 한 장 더 쓰는 것이 맞다고 하면 allow_same=True로 다시 부른다."""


class Store:
    def __init__(self, path, league=None):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10)
        self.db.executescript(SCHEMA)
        self._migrate()
        self.league = league

    def _migrate(self):
        for table, columns in COLUMNS.items():
            have = {row[1] for row in self.db.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns:
                if name not in have:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        # 이 기능의 첫 판(PR #12 첫 커밋)은 판마다 캡처를 하나만 두었다(run_id UNIQUE). 그 제약을 푼다.
        sql = self.db.execute("SELECT sql FROM sqlite_master WHERE name='captures'").fetchone()[0]
        if "UNIQUE" in sql:
            create = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS captures"):]
            create = create[:create.index(");") + 2].replace("IF NOT EXISTS captures", "captures_new")
            self.db.executescript(
                f"{create}"
                f"INSERT INTO captures_new ({CAPTURE_COLUMNS}) SELECT {CAPTURE_COLUMNS} FROM captures;"
                "DROP TABLE captures; ALTER TABLE captures_new RENAME TO captures;"
                "CREATE INDEX IF NOT EXISTS captures_run ON captures (run_id);")
        # 옛 버전은 죽어서 돌아온 판을 status='died'로 두었다가 지웠다. 남아 있는 것은 사망 표시로 옮긴다. 옛 버전을 다시 켜면
        # 또 생기므로 열 때마다 본다(runs_left_died 색인이라 없으면 바로 끝나고, 없으면 쓰지 않는다)
        if self.db.execute("SELECT 1 FROM runs WHERE status = 'died' LIMIT 1").fetchone():
            self.db.execute(
                "UPDATE runs SET died=1, status=CASE WHEN id IN (SELECT run_id FROM captures) THEN ? ELSE ? END"
                " WHERE status = 'died'", (COMPLETED, SKIPPED))
        if not self.db.execute("SELECT 1 FROM state WHERE key=?", (DEATHS_SINCE,)).fetchone():
            # 죽은 판을 기록하기 시작한 때. 판이 없는 새 기록이면 빈 글(모든 판이 그 뒤다)
            old = self.db.execute("SELECT 1 FROM runs LIMIT 1").fetchone()
            self.db.execute("INSERT OR IGNORE INTO state (key, value) VALUES (?, ?)",
                            (DEATHS_SINCE, datetime.now().isoformat(sep=" ", timespec="seconds") if old else ""))
        self.db.commit()

    # ---- 묶음

    def open_batch(self):
        """이 리그의 열린 묶음 id(= 기록 중). 없으면 None(기록 꺼짐)."""
        return self.db.execute(
            "SELECT MAX(id) FROM batches WHERE closed_at IS NULL AND league IS ?", (self.league,)
        ).fetchone()[0]

    def batch_name(self, bid):
        """사용자가 붙인 묶음 이름. 없으면 None."""
        row = self.db.execute("SELECT name FROM batches WHERE id=?", (bid,)).fetchone()
        return row[0] if row else None

    def _skip_uncaptured(self, batch_id):
        """캡처 없이 지나간 완료 판을 통계에서 뺀다. 뺀 판 수."""
        cur = self.db.execute(
            "UPDATE runs SET status=? WHERE batch_id=? AND status=?"
            " AND id NOT IN (SELECT run_id FROM captures)", (SKIPPED, batch_id, COMPLETED))
        return cur.rowcount

    def start_recording(self, now):
        """기록을 켠다: 새 묶음을 now에 열고, 다음 묶음을 기다리던 서판을 붙인다. (묶음 id, 붙은 서판 수).
        이미 열려 있으면 NoTarget."""
        if self.open_batch() is not None:
            raise NoTarget("이미 기록 중입니다.")
        bid = self.db.execute("INSERT INTO batches (started_at, league) VALUES (?, ?)",
                              (now, self.league)).lastrowid
        tablets = self.db.execute("UPDATE tablets SET batch_id=? WHERE batch_id IS NULL AND league IS ?",
                                  (bid, self.league)).rowcount
        self.db.commit()
        return bid, tablets

    # ---- 아틀라스 대가

    def _master_key(self):
        return f"master:{self.league}"

    def master(self):
        """이 리그의 지금 대가 id(다음에 시작하는 판에 적힌다). 정하지 않았으면 None."""
        row = self.db.execute("SELECT value FROM state WHERE key=?", (self._master_key(),)).fetchone()
        return row[0] if row else None

    def set_master(self, value):
        """이 리그의 지금 대가를 바꾼다(None이면 정하지 않음). 진행 중인 판의 값은 set_run_master로 고친다."""
        if value is None:
            self.db.execute("DELETE FROM state WHERE key=?", (self._master_key(),))
        else:
            self.db.execute("INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)", (self._master_key(), value))
        self.db.commit()

    def run_master(self, run_id):
        """그 판에 적힌 대가 id. 모르면 None."""
        row = self.db.execute("SELECT master FROM runs WHERE id=?", (run_id,)).fetchone()
        return row[0] if row else None

    def active_run(self):
        """열린 묶음에서 지금 진행 중인(맵 안, 재입장 포함) 판의 id. 없으면 None."""
        row = self.db.execute("SELECT id, status FROM runs WHERE batch_id=? ORDER BY started_at DESC, id DESC LIMIT 1",
                              (self.open_batch(),)).fetchone()
        return row[0] if row and row[1] == ACTIVE else None

    def set_run_master(self, run_id, value):
        self.db.execute("UPDATE runs SET master=? WHERE id=?", (value, run_id))
        self.db.commit()

    def _recording_batch(self, ts):
        """ts에 기록 중이던 이 리그의 묶음 id. 없으면 None. 구간은 started_at 이상 closed_at 미만(열려 있으면 끝 없음).
        끝을 빼는 것은 끈 그 초에 시작한 판 때문이다: 맵 안에서는 끌 수 없으므로 그 판은 끈 뒤에 시작한 것이다.
        옛 묶음(closed_at 없이 지난 묶음)은 마지막 판의 끝을 구간 끝으로 본다."""
        row = self.db.execute(
            "SELECT b.id FROM batches b WHERE b.league IS ? AND b.started_at <= ?"
            " AND (b.closed_at > ? OR (b.closed_at IS NULL AND (b.id = ? OR"
            "  (SELECT MAX(COALESCE(r.ended_at, r.started_at)) FROM runs r WHERE r.batch_id = b.id) >= ?)))"
            " ORDER BY b.started_at DESC, b.id DESC LIMIT 1",
            (self.league, ts, ts, self.open_batch() or -1, ts)).fetchone()
        return row[0] if row else None

    def close_batch(self, now):
        """열린 묶음을 닫는다(기록을 끈다). (닫은 묶음 id, 판 수, 캡처가 없어 뺀 판 수). 닫을 수 없으면 NoTarget."""
        bid = self.open_batch()
        if bid is None:
            raise NoTarget("기록 중인 묶음이 없습니다.")
        active = self.db.execute(
            "SELECT COUNT(*) FROM runs WHERE batch_id=? AND status=?", (bid, ACTIVE)).fetchone()[0]
        if active:
            raise Busy("맵 안에 있는 판이 있습니다. 은신처에서 누르세요.")
        skipped = self._skip_uncaptured(bid)
        self.db.execute("UPDATE batches SET closed_at=? WHERE id=?", (now, bid))
        self.db.commit()
        runs = self.db.execute(
            "SELECT COUNT(DISTINCT r.id) FROM runs r JOIN captures c ON c.run_id = r.id"
            " WHERE r.batch_id=? AND r.status=?", (bid, COMPLETED)).fetchone()[0]
        return bid, runs, skipped

    # ---- 맵 이름

    def area_name(self, area):
        """지역 ID의 이름. 모르면 None."""
        row = self.db.execute("SELECT name FROM area_names WHERE area=?", (area,)).fetchone()
        return row[0] if row else None

    def learn_area_name(self, area, name):
        """로그에서 읽은 이름을 남긴다. 이미 같은 이름이면 쓰지 않는다. 다르면(패치로 바뀜) 나중 것으로. 바뀌었으면 True."""
        if self.area_name(area) == name:
            return False
        self.db.execute("INSERT OR REPLACE INTO area_names (area, name) VALUES (?, ?)", (area, name))
        self.db.commit()
        return True

    # ---- 판

    def insert(self, run, master=None):
        """판을 기록한다. 기록 구간 밖에서 시작한 판이면 기록하지 않고 run.id, run.batch_id를 None으로 둔다.
        master: 새로 넣는 판에 적을 대가 id(지금 시작한 판일 때만 준다. 이미 있는 판의 값은 바꾸지 않는다).
        기다리던 경로석을 이 판에 붙였으면 그 해석 결과(dict)를 돌려준다."""
        ts = run.started_at.isoformat(sep=" ")
        row = self.db.execute(
            "SELECT id, batch_id FROM runs WHERE area=? AND seed=? AND started_at=?",
            (run.area, run.seed, ts),
        ).fetchone()
        if row:  # 이미 기록된 판(로그를 다시 읽는 중): 그 행을 이어서 쓴다
            run.id, run.batch_id = row
            return None
        run.id = run.batch_id = None
        if self.db.execute("SELECT 1 FROM trash WHERE kind='runs' AND ident=? LIMIT 1",
                           (run_ident(run.area, run.seed, ts),)).fetchone():
            return None     # 손으로 지운 판: 로그를 다시 읽어도 되살리지 않는다(edits.py)
        bid = self._recording_batch(ts)
        if bid is None:     # 기록이 꺼져 있을 때 시작한 판
            return None
        run.batch_id = bid
        waystone = None
        if bid == self.open_batch() and not self._has_later_run(ts):
            # 지금 기록 중인 새 판: 앞 판에 캡처가 없었으면 빼고, 기다리던 경로석을 붙인다
            self._skip_uncaptured(bid)
            waystone = self._take_pending_waystone(ts)
        # 그 밖(--replay로 다시 읽는 지난 판)은 그 묶음에 넣기만 하고 다른 판은 건드리지 않는다
        cur = self.db.execute(
            "INSERT INTO runs (batch_id, area, seed, level, started_at, status, waystone, waystone_info, master, died, death_rated)"
            " VALUES (?,?,?,?,?,?,?,?,?,0,?)",
            (run.batch_id, run.area, run.seed, run.level, ts, run.status,
             waystone and waystone["text"], waystone and waystone["info"], master, rates_deaths(self.db, ts)),
        )
        run.id = cur.lastrowid
        self.db.commit()
        return json.loads(waystone["info"]) if waystone else None

    def _has_later_run(self, ts):
        return self.db.execute("SELECT 1 FROM runs WHERE started_at > ? LIMIT 1", (ts,)).fetchone() is not None

    def _still_recording(self, run):
        """run을 바꾼 로그 이벤트가 그 판의 묶음이 기록 중일 때(닫히기 전) 일어났는지. 아니면 이 판을 기록하지 않는 판으로
        떼어 낸다(run.id = None). 기록을 끈 뒤 같은 맵에 다시 들어가도 닫힌 묶음의 판을 다시 열거나 시간을 더하지 않게
        하려는 것이다(리뷰 #15). 판이 끝나는 그 초에 끈 것은 구간 안으로 본다(맵 안에서는 끌 수 없으므로 끝이 먼저다)."""
        if run.id is None:
            return False
        at = run.changed_at.isoformat(sep=" ") if run.changed_at else None
        row = self.db.execute("SELECT closed_at FROM batches WHERE id=?", (run.batch_id,)).fetchone()
        if at and row and row[0] is not None and at > row[0]:
            run.id = run.batch_id = None
            return False
        return True

    def update(self, run):
        if not self._still_recording(run):      # 기록하지 않는 판, 또는 묶음을 닫은 뒤의 이벤트
            return
        # 캡처가 없어 뺀 판은 로그를 다시 읽어도(--replay) 그대로 둔다. 뒤에 다른 판이 시작된 판이라
        # 실제 플레이에서는 다시 열릴 일이 없다. 손으로 고친 판(source)도 그대로 둔다(손 편집이 우선).
        self.db.execute(
            "UPDATE runs SET ended_at=?, seconds=?, deaths=?, died=?,"
            " status=CASE WHEN status=? THEN status ELSE ? END WHERE id=? AND source IS NULL",
            (
                run.ended_at.isoformat(sep=" ") if run.ended_at else None,
                run.seconds, run.deaths, int(run.died), SKIPPED, run.status, run.id,
            ),
        )
        if run.status == COMPLETED:
            # 로그를 다시 읽어 끼워 넣은 지난 판(묶음이 닫혔거나 뒤에 판이 있음)은 캡처할 길이 없다: 캡처 없이 지나간 판으로 둔다.
            # 지금 막 끝난 판은 열린 묶음의 마지막 판이라 여기에 걸리지 않는다
            self.db.execute(
                "UPDATE runs SET status=? WHERE id=? AND status=? AND source IS NULL"
                " AND NOT EXISTS (SELECT 1 FROM captures c WHERE c.run_id = runs.id)"
                " AND (EXISTS (SELECT 1 FROM batches b WHERE b.id = runs.batch_id AND b.closed_at IS NOT NULL)"
                "  OR EXISTS (SELECT 1 FROM runs r WHERE r.batch_id = runs.batch_id AND r.started_at > runs.started_at))",
                (SKIPPED, run.id, COMPLETED))
        self.db.commit()

    # ---- 캡처

    def abandon_unfinished(self):
        """맵 안이던 판(ACTIVE)을 중단(abandoned)으로 바꾼다. 프로그램을 다시 켤 때 쓴다: 꺼져 있던 동안의
        로그는 읽지 않으므로 그 판이 어떻게 끝났는지 모른다. 바꾼 판 수.
        캡처가 있는 판(끝내고 캡처한 뒤 같은 맵에 다시 들어간 채 꺼진 판)은 버리지 않고, 마지막 캡처 때의 끝으로 되돌린다
        (completed, ended_at = 그 캡처의 판 종료 시각). 다시 들어간 동안의 시간은 아직 더해지지 않았다."""
        where = " AND batch_id IN (SELECT id FROM batches WHERE league IS ?)"
        self.db.execute(
            "UPDATE runs SET status=?, ended_at=(SELECT MAX(run_ended_at) FROM captures WHERE run_id = runs.id)"
            " WHERE status=? AND id IN (SELECT run_id FROM captures)" + where, (COMPLETED, ACTIVE, self.league))
        cur = self.db.execute("UPDATE runs SET status='abandoned' WHERE status=?" + where, (ACTIVE, self.league))
        self.db.commit()
        return cur.rowcount

    def batch_runs(self, bid):
        """묶음의 기록된 판들(시작 순): [{id, area, area_name, started_at, ended_at, status, captures, occupied, captured_end, died}].
        occupied는 마지막 캡처의 아이템 칸 수, captured_end는 마지막 캡처를 찍은 귀환의 판 종료 시각(캡처가 없으면 None).
        captured_end가 ended_at과 다르면 캡처한 뒤 같은 맵에 다시 들어갔다 와서 아직 캡처하지 않은 것이다."""
        rows = self.db.execute(
            f"SELECT runs.id, runs.area, {AREA_NAME}, runs.started_at, runs.ended_at, runs.status, COUNT(c.id),"
            " (SELECT occupied FROM captures WHERE run_id = runs.id ORDER BY id DESC LIMIT 1),"
            " (SELECT run_ended_at FROM captures WHERE run_id = runs.id ORDER BY id DESC LIMIT 1), COALESCE(runs.died, 0)"
            " FROM runs LEFT JOIN captures c ON c.run_id = runs.id WHERE runs.batch_id=?"
            " GROUP BY runs.id ORDER BY runs.started_at, runs.id", (bid,)).fetchall()
        keys = ("id", "area", "area_name", "started_at", "ended_at", "status", "captures", "occupied", "captured_end", "died")
        return [dict(zip(keys, row)) for row in rows]

    def batch_summary(self, bid):
        """(서판 수, 캡처가 있는 완료 판 수)."""
        tablets = self.db.execute("SELECT COUNT(*) FROM tablets WHERE batch_id=?", (bid,)).fetchone()[0]
        runs = self.db.execute(
            "SELECT COUNT(DISTINCT r.id) FROM runs r JOIN captures c ON c.run_id = r.id"
            " WHERE r.batch_id=? AND r.status=?", (bid, COMPLETED)).fetchone()[0]
        return tablets, runs

    def capture_target(self, since=None):
        """이번 캡처를 붙일 곳 (판 id, 판이 끝난 시각, 덮어쓸 캡처 (id, 이미지) 또는 None).

        열린 묶음의 가장 최근 판이 끝난 판이어야 한다. 그 판의 마지막 캡처가 같은 귀환(판이 끝난 시각이 같음)
        에서 찍은 것이면 덮어쓰고, 아니면(캡처가 없거나, 캡처 뒤 다시 들어갔다 옴) 새 캡처를 붙인다.
        since(이번에 watch를 켠 시각)가 있으면 그보다 먼저 끝난 판에는 붙이지 않는다: 프로그램이 꺼져 있던 동안
        기록되지 않은 판을 돌았을 수 있어서, 그 보상이 앞 판에 붙거나 앞 판의 캡처를 덮어쓸 수 있다.
        그 밖은 NoTarget(맵 안이면 Busy)."""
        bid = self.open_batch()
        latest = None
        if bid is not None:
            latest = self.db.execute(
                "SELECT id, status, ended_at FROM runs WHERE batch_id=? ORDER BY started_at DESC, id DESC LIMIT 1",
                (bid,)).fetchone()
        if latest is None:
            raise NoTarget("보상을 붙일 판이 없습니다(이 묶음에서 끝난 판이 없음).")
        run_id, status, ended_at = latest
        if status == ACTIVE:
            raise Busy("맵 안에 있습니다. 은신처로 돌아온 뒤 누르세요.")
        if status != COMPLETED:
            raise NoTarget("보상을 붙일 판이 없습니다(가장 최근 판이 중단된 판).")
        if since and (ended_at or "") < since:
            raise NoTarget("프로그램을 켜기 전에 끝난 판입니다. 꺼져 있던 동안 다른 판을 돌았을 수 있어 붙이지 않습니다. "
                           "다음 판부터 캡처하세요.")
        last = self.db.execute(
            "SELECT id, image, run_ended_at FROM captures WHERE run_id=? ORDER BY id DESC LIMIT 1",
            (run_id,)).fetchone()
        replace = (last[0], last[1]) if last and last[2] == ended_at else None
        return run_id, ended_at, replace

    def capture_count(self, run_id):
        return self.db.execute("SELECT COUNT(*) FROM captures WHERE run_id=?", (run_id,)).fetchone()[0]

    def save_capture(self, run_id, run_ended_at, replace, taken_at, image, grid, occupied):
        """판에 캡처를 붙이거나(replace=None) 그 캡처를 덮어쓰고 분석 결과를 지운다. 캡처 id."""
        grid_json = json.dumps(grid)
        if replace:
            cid = replace
            self.db.execute("DELETE FROM rewards WHERE capture_id=?", (cid,))
            self.db.execute(
                "UPDATE captures SET taken_at=?, image=?, grid=?, occupied=?, analyzed_at=NULL, unknown=NULL,"
                " excluded=NULL, judged=NULL"
                " WHERE id=?", (taken_at, image, grid_json, occupied, cid))
        else:
            cid = self.db.execute(
                "INSERT INTO captures (run_id, run_ended_at, taken_at, image, grid, occupied)"
                " VALUES (?,?,?,?,?,?)", (run_id, run_ended_at, taken_at, image, grid_json, occupied)).lastrowid
        self.db.commit()
        return cid

    def capture_snapshot(self, cid):
        """캡처와 그 보상 줄을 그대로 뜬 것(덮어쓰기를 [버리기]로 되돌리려고). 없으면 None."""
        def rows(sql):
            cur = self.db.execute(sql, (cid,))
            names = [c[0] for c in cur.description]
            return [dict(zip(names, row)) for row in cur]
        capture = rows("SELECT * FROM captures WHERE id=?")
        return {"captures": capture, "rewards": rows("SELECT * FROM rewards WHERE capture_id=?")} if capture else None

    def restore_capture(self, snapshot):
        """덮어쓴 캡처를 capture_snapshot으로 뜬 때로 되돌린다."""
        cid = snapshot["captures"][0]["id"]
        with self.db:
            self.db.execute("DELETE FROM rewards WHERE capture_id=?", (cid,))
            self.db.execute("DELETE FROM captures WHERE id=?", (cid,))
            for table in ("captures", "rewards"):
                for row in snapshot[table]:
                    self.db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                                    tuple(row.values()))

    def discard_capture(self, cid):
        """방금 찍은 캡처를 없던 것으로 한다("저장할까요?"의 [버리기]). 지운 이미지 파일 이름, 없으면 None."""
        row = self.db.execute("SELECT image FROM captures WHERE id=?", (cid,)).fetchone()
        if row is None:
            return None
        self.db.execute("DELETE FROM rewards WHERE capture_id=?", (cid,))
        self.db.execute("DELETE FROM captures WHERE id=?", (cid,))
        self.db.commit()
        return row[0]

    def capture_run(self, cid):
        """그 캡처가 붙은 (판 id, 묶음 id, 리그). 캡처가 없으면(버림) None."""
        return self.db.execute("SELECT r.id, b.id, b.league FROM captures c JOIN runs r ON r.id = c.run_id"
                               " JOIN batches b ON b.id = r.batch_id WHERE c.id=?", (cid,)).fetchone()

    def captures(self, only_new=True, batch=None, run=None):
        """분석할 캡처 [(캡처 id, 이미지, grid dict)]. only_new: 아직 분석하지 않은 것만. batch, run: 그 묶음, 그 판의 것만."""
        sql = ("SELECT c.id, c.image, c.grid FROM captures c JOIN runs r ON r.id = c.run_id"
               " WHERE r.status=? AND c.source IS NULL")       # 손으로 추가한 판의 자리(이미지 없음)는 빼고
        if only_new:
            sql += " AND c.analyzed_at IS NULL"
        sql += " AND (? IS NULL OR r.batch_id=?) AND (? IS NULL OR r.id=?)"
        return [(cid, image, json.loads(grid)) for cid, image, grid in
                self.db.execute(sql + " ORDER BY c.id", (COMPLETED, batch, batch, run, run))]

    def capture_source(self, cid):
        """그 캡처의 지금 (taken_at, 이미지, grid dict). 없으면(버림) None."""
        row = self.db.execute("SELECT taken_at, image, grid FROM captures WHERE id=?", (cid,)).fetchone()
        return row and (row[0], row[1], json.loads(row[2]))

    def _edited_rewards(self, live=False):
        """사용자가 고친 적이 있는 보상 줄 id들(되돌린 편집도). 되돌려 놓은 모름 칸을 경로석·서판이라고 다시 빼지 않으려고.
        live: 되돌리지 않은 편집의 것만(모름 칸을 다시 읽을 때, analysis.reread)."""
        ids = set()
        for target, before in self.db.execute("SELECT target, before FROM edits WHERE op LIKE 'reward%'"
                                              + (" AND undone_at IS NULL" if live else "")):
            kind, _, n = target.partition(":")
            if kind == "reward":
                ids.add(int(n))
            else:                   # 여러 칸을 한 번에: rewards.item·count는 rows, rewards.delete는 ids
                b = json.loads(before) if before else {}
                ids.update(int(i) for i in (*b.get("rows", ()), *b.get("ids", ())))
        return ids

    def named_cells(self, capture_id):
        """그 캡처에서 사용자가 아이템을 정한 칸들 {(행, 열)}. 여러 칸짜리(장비)에 넣지 않는다(large.find의 named)."""
        return set(self.db.execute("SELECT row, col FROM rewards WHERE capture_id=? AND source IS NOT NULL"
                                   " AND item_id IS NOT NULL", (capture_id,)))

    def unjudged(self, kinds=ICON_KINDS):
        """분석했지만 뺄 종류 kinds 중 가려 보지 않은 것이 있는 캡처(완료 판)
        [dict(id, taken_at, image, grid, cells, counts, sure, shifts, known, named, gone, excluded)].
        cells: 다시 볼 모름 칸 {(행, 열): 보상 줄 id}. 아이템을 모르고, 분석에서 온 그대로이고, 사용자가 고친 적이 없는 칸만.
        shifts: 알아본 칸들이 옮겨 간 양(vision.scan의 shifts). known: 한 칸짜리로 아는 칸들(아이템을 아는 칸, 이미 뺀 칸).
        counts: 그 모름 칸들의 개수. sure: 분석이 알아본 그대로인 한 칸짜리 {(행, 열): (보상 줄 id, 아이템 id, (dx, dy))}.
        named: 그중 사용자가 아이템을 정한 칸들. gone: 이미 뺀 칸들. excluded: 뺀 것(excluded_list)."""
        out = {}
        for cid, taken, image, grid, excluded, judged in self.db.execute(
                "SELECT c.id, c.taken_at, c.image, c.grid, c.excluded, c.judged FROM captures c JOIN runs r ON r.id = c.run_id"
                " WHERE r.status=? AND c.source IS NULL AND c.analyzed_at IS NOT NULL"
                " ORDER BY c.id", (COMPLETED,)):
            if set(kinds) <= judged_kinds(judged, excluded):
                continue
            gone = {at for e in excluded_list(excluded) for at in excluded_area(e)}
            out[cid] = {"id": cid, "taken_at": taken, "image": image, "grid": json.loads(grid), "cells": {}, "counts": {}, "sure": {}, "shifts": [],
                        "named": self.named_cells(cid), "known": set(gone), "gone": gone, "excluded": excluded_list(excluded)}
        if not out:
            return []
        edited = self._edited_rewards()
        for wid, cid, row, col, dx, dy, item, source, rows, cols, count, remembered in self.db.execute(
                "SELECT id, capture_id, row, col, dx, dy, item_id, source, rows, cols, count, remembered FROM rewards WHERE row >= 0"):
            if cid not in out:
                continue
            if item is not None:
                out[cid]["known"] |= reward_area(row, col, rows, cols)
                if source is None and not rows:
                    out[cid]["shifts"].append((dx, dy))
                    if wid not in edited and not remembered:      # 사용자의 답으로 정한 칸은 의심하지 않는다
                        out[cid]["sure"][row, col] = (wid, item, (dx or 0, dy or 0))
            elif source is None and wid not in edited:
                out[cid]["cells"][row, col] = wid
                out[cid]["counts"][row, col] = count
        return list(out.values())

    def save_excluded(self, capture_id, taken_at, found, kinds=ICON_KINDS, boxes=()):
        """다시 본 캡처에서 뺄 것으로 알아본 모름 칸을 뺀다. 뺀 줄 수. kinds: 이번에 가려 본 종류들.
        found: {보상 줄 id: [행, 열, 종류]}. 여러 칸짜리의 칸이면 값이 None이고, 직사각형은 boxes에
        [행, 열, "large", 행 수, 열 수]로 따로 준다(줄이 없는 칸도 있어서).
        그 사이 캡처를 다시 찍었으면(taken_at이 다름) 아무것도 하지 않고, 그 사이 고친 줄은 두고 뺀 칸으로 세지 않는다."""
        with self.db:
            now = self.db.execute("SELECT excluded, judged FROM captures WHERE id=? AND taken_at=? AND analyzed_at IS NOT NULL",
                                  (capture_id, taken_at)).fetchone()
            if now is None or set(kinds) <= judged_kinds(now[1], now[0]):
                return 0
            gone = [cell for wid, cell in found.items() if self.db.execute(
                "DELETE FROM rewards WHERE id=? AND capture_id=? AND source IS NULL AND item_id IS NULL",
                (wid, capture_id)).rowcount]
            entries = [*(json.loads(now[0]) if now[0] else ()), *(cell for cell in gone if cell), *map(list, boxes)]
            self.db.execute("UPDATE captures SET excluded=?, judged=?, unknown=? WHERE id=?", (
                json.dumps(entries), ",".join(sorted(judged_kinds(now[1], now[0]) | set(kinds))),
                count_unknown(self.db, capture_id), capture_id))
        return len(gone)

    def save_doubt(self, capture_id, taken_at, ids, kind, again):
        """분석이 알아본 줄 가운데 믿지 못할 ids를 모름으로 되돌린다(이름은 후보로 남긴다). 되돌린 수. kind: judged에 남길 것.
        again: 되돌린 것이 있을 때 judged에서 뺄 것(그 방법으로 다시 보게)."""
        with self.db:
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            now = self.db.execute("SELECT excluded, judged FROM captures WHERE id=? AND taken_at=? AND analyzed_at IS NOT NULL",
                                  (capture_id, taken_at)).fetchone()
            if now is None or kind in judged_kinds(now[1], now[0]):
                return 0
            touched = self._edited_rewards()
            undone = sum(self.db.execute(
                "UPDATE rewards SET item_id=NULL, category=NULL, guess=name, name=NULL WHERE id=? AND capture_id=? AND source IS NULL"
                " AND item_id IS NOT NULL", (wid, capture_id)).rowcount for wid in ids if wid not in touched)
            judged = judged_kinds(now[1], now[0]) - ({again} if undone else set()) | {kind}
            self.db.execute("UPDATE captures SET judged=?, unknown=? WHERE id=?",
                            (",".join(sorted(judged)), count_unknown(self.db, capture_id), capture_id))
        return undone

    def _touched(self, capture_id):
        """그 캡처에서 사용자가 손댄 칸들: 추가하거나 고친 줄의 칸과 지운 줄의 칸(여러 칸짜리면 차지한 칸 모두)."""
        out = set()
        for row, col, rows, cols in self.db.execute(
                "SELECT row, col, rows, cols FROM rewards WHERE capture_id=? AND source IS NOT NULL", (capture_id,)):
            out |= reward_area(row, col, rows, cols)
        for ident, data in self.db.execute("SELECT ident, data FROM trash WHERE kind='rewards' AND ident LIKE ?", (f"{capture_id}|%",)):
            row, col = (int(x) for x in ident.split("|")[1:])
            gone = json.loads(data)
            out |= reward_area(row, col, gone.get("rows"), gone.get("cols"))
        return out

    def _added_by_hand(self, capture_id):
        """그 캡처의 판에 사용자가 손으로 추가한 아이템들 {(분류, id)}. 여러 칸짜리는 프로그램이 알아보기 전에 이렇게 적었을 수 있다."""
        return set(self.db.execute(
            "SELECT w.category, w.item_id FROM rewards w JOIN captures c ON c.id = w.capture_id"
            " WHERE c.run_id=(SELECT run_id FROM captures WHERE id=?) AND w.source='manual' AND w.item_id IS NOT NULL", (capture_id,)))

    def save_multi(self, capture_id, taken_at, items, kind, full=()):
        """지난 캡처에서 장비로 뺐던 덩어리 가운데 여러 칸짜리 시세 아이템으로 알아본 것을 보상 줄로 옮긴다. 옮긴 수.
        items: [dict(row, col, rows, cols, item_id, category, name, count)]. kind: captures.judged에 남길 것.
        사용자가 손댄 칸이나 아는 아이템의 칸이 들었으면 두고, 사용자가 같은 아이템을 그 캡처의 판에 손으로 추가해 두었으면
        두 번 세지 않게 두지 않는다. 옮긴 아이템과 겹치는 덩어리는 없앤다. full: 뺀 칸 가운데 비어 있지 않은 칸들. 없앤 덩어리의 남은
        칸이 여기 들면 모름 줄로 둔다(새로 분석한 것과 같게)."""
        with self.db:
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            now = self.db.execute("SELECT excluded, judged FROM captures WHERE id=? AND taken_at=? AND analyzed_at IS NOT NULL",
                                  (capture_id, taken_at)).fetchone()
            if now is None or kind in judged_kinds(now[1], now[0]):
                return 0
            entries, moved = json.loads(now[0]) if now[0] else [], 0
            keep = self._touched(capture_id)
            for row, col, rows, cols in self.db.execute(
                    "SELECT row, col, rows, cols FROM rewards WHERE capture_id=? AND item_id IS NOT NULL AND row >= 0", (capture_id,)):
                keep |= reward_area(row, col, rows, cols)
            by_hand, taken = self._added_by_hand(capture_id), set()
            for it in items:
                area = reward_area(it["row"], it["col"], it["rows"], it["cols"])
                if area & keep or (it["category"], it["item_id"]) in by_hand:
                    continue
                taken |= area
                self.db.executemany("DELETE FROM rewards WHERE capture_id=? AND row=? AND col=? AND source IS NULL AND item_id IS NULL",
                                    [(capture_id, *at) for at in area])
                self.db.execute("INSERT INTO rewards (capture_id, row, col, item_id, category, name, count, rows, cols)"
                                " VALUES (?,?,?,?,?,?,?,?,?)",
                                (capture_id, *(it[k] for k in ("row", "col", "item_id", "category", "name", "count", "rows", "cols"))))
                moved += 1
            left = {at for e in entries if excluded_area(e) & taken for at in excluded_area(e)} - taken - keep
            entries = [e for e in entries if not excluded_area(e) & taken]
            left -= {at for e in entries for at in excluded_area(e)}
            for row, col in sorted(left & set(full)):
                if not self.db.execute("SELECT 1 FROM rewards WHERE capture_id=? AND row=? AND col=?", (capture_id, row, col)).fetchone():
                    self.db.execute("INSERT INTO rewards (capture_id, row, col) VALUES (?,?,?)", (capture_id, row, col))
            self.db.execute("UPDATE captures SET excluded=?, judged=?, unknown=? WHERE id=?", (
                None if now[0] is None else json.dumps(entries), ",".join(sorted(judged_kinds(now[1], now[0]) | {kind})),
                count_unknown(self.db, capture_id), capture_id))
        return moved

    def save_rewards(self, capture_id, cells, analyzed_at, excluded=None, judged=None, taken_at=None):
        """분석 결과로 그 캡처의 보상을 바꾼다. cells: [dict(row, col, dx, dy, item_id, category, name, count, guess)].
        모름 칸 수를 돌려준다.
        손 편집이 우선한다(edits.py): 손으로 추가하거나 고친 줄(source)은 남기고, 그 칸(행, 열)과 손으로 지운 칸은
        분석 결과로 다시 채우지 않는다. 분석에서 온 나머지 줄만 새 결과로 바꾼다.
        excluded: 보상에서 뺀 칸 [[행, 열, 종류]](여러 칸짜리는 뒤에 행 수, 열 수). 가려 보지 않았으면 None. 사용자가 고친 칸은
        뺀 칸으로 세지 않고, 고쳤다가 되돌려 놓은 모름 칸도 빼지 않고 그 줄을 그대로 둔다(여러 칸짜리는 지웠거나
        되돌려 놓은 칸이 섞여 있어도 직사각형을 남긴다. 사용자가 아이템을 정한 칸이 든 것은 분석이 만들지 않는다: named_cells).
        judged: 가려 본 종류들. None이면 excluded가 있을 때 경로석·서판.
        taken_at: 분석한 그림의 captures.taken_at. 그 사이 캡처를 다시 찍었거나(값이 다름) 버렸으면 아무것도 쓰지 않고 None을
        돌려준다(다시 찍은 캡처는 분석하지 않은 채로 남는다). 대조와 쓰기 사이에 watch가 끼어들지 못하게 쓰기 잠금을 먼저 잡는다."""
        with self.db:
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            if taken_at is not None and self.db.execute("SELECT 1 FROM captures WHERE id=? AND taken_at=?",
                                                        (capture_id, taken_at)).fetchone() is None:
                return None
            return self._write_rewards(capture_id, cells, analyzed_at, excluded, judged)

    def _write_rewards(self, capture_id, cells, analyzed_at, excluded, judged):
        """save_rewards의 쓰기(그 트랜잭션 안에서)."""
        if judged is None:
            judged = ICON_KINDS if excluded is not None else ()
        kept = self._touched(capture_id)
        by_hand = self._added_by_hand(capture_id)
        twice = [c for c in cells if (c.get("rows") or 1) * (c.get("cols") or 1) > 1 and (c["category"], c["item_id"]) in by_hand]
        if twice:       # 손으로 추가해 둔 여러 칸짜리는 두 번 세지 않는다. 전처럼 뺀 것으로 남긴다(save_multi와 같게)
            cells = [c for c in cells if c not in twice]
            excluded = [*(excluded or ()), *([c["row"], c["col"], "large", c["rows"], c["cols"]] for c in twice)]
        hold = []
        if excluded:
            out = {at for e in excluded for at in excluded_area(e)}
            edited = self._edited_rewards()
            for wid, r, c in self.db.execute(
                    "SELECT id, row, col FROM rewards WHERE capture_id=? AND source IS NULL AND item_id IS NULL",
                    (capture_id,)):
                if (r, c) in out and wid in edited:
                    hold.append(wid)
                    kept.add((r, c))
            excluded = [e for e in excluded if not excluded_area(e) <= kept]
        cells = [c for c in cells if not reward_area(c["row"], c["col"], c.get("rows"), c.get("cols")) & kept]
        self.db.execute("DELETE FROM rewards WHERE capture_id=? AND source IS NULL"
                        f" AND id NOT IN ({', '.join('?' * len(hold))})", (capture_id, *hold))
        self.db.executemany(
            "INSERT INTO rewards (capture_id, row, col, dx, dy, item_id, category, name, count, guess, rows, cols, remembered)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(capture_id, c["row"], c["col"], c["dx"], c["dy"], c["item_id"], c["category"], c["name"],
              c["count"], c["guess"], c.get("rows"), c.get("cols"), c.get("remembered")) for c in cells])
        unknown = count_unknown(self.db, capture_id)
        self.db.execute("UPDATE captures SET analyzed_at=?, unknown=?, excluded=?, judged=? WHERE id=?",
                        (analyzed_at, unknown, None if excluded is None else json.dumps(excluded),
                         ",".join(sorted(judged)), capture_id))
        return unknown

    def reward_categories(self):
        """{리그: [분류]}. 기록된 보상에 있는 시세 항목 분류(통계를 볼 때 시세를 받을 대상)."""
        out = {}
        for league, category in self.db.execute(
                "SELECT DISTINCT b.league, w.category FROM rewards w JOIN captures c ON c.id = w.capture_id"
                " JOIN runs r ON r.id = c.run_id JOIN batches b ON b.id = r.batch_id"
                " WHERE w.item_id IS NOT NULL AND r.status=? ORDER BY 1, 2", (COMPLETED,)):
            out.setdefault(league, []).append(category)
        return out

    # ---- 서판·경로석

    def _pending_key(self):
        return f"pending_waystone:{self.league}"

    def _take_pending_waystone(self, started_at):
        """기다리던 경로석을 꺼낸다. 판이 등록보다 먼저 시작했으면(지난 로그를 다시 읽는 중) 꺼내지 않는다."""
        row = self.db.execute("SELECT value FROM state WHERE key=?", (self._pending_key(),)).fetchone()
        if row is None or json.loads(row[0])["registered_at"] > started_at:
            return None
        self.db.execute("DELETE FROM state WHERE key=?", (self._pending_key(),))
        return json.loads(row[0])

    def pending_waystone(self):
        row = self.db.execute("SELECT value FROM state WHERE key=?", (self._pending_key(),)).fetchone()
        return json.loads(row[0]) if row else None

    def register_waystone(self, text, info, now):
        """경로석이 다음에 시작하는 판을 기다리게 한다(맵 안에서 등록해도 그 다음 판). 경로석은 맵에 들어가면
        소모되므로 이미 시작한 판에는 붙이지 않는다(사용자 결정 2026-12-09). 기다리던 것이 있었으면 바꾼다.
        바꿨는지를 돌려준다."""
        info_json = json.dumps(info, ensure_ascii=False)
        replaced = self.pending_waystone() is not None
        self.db.execute("INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)", (
            self._pending_key(),
            json.dumps({"text": text, "info": info_json, "registered_at": now}, ensure_ascii=False)))
        self.db.commit()
        return replaced

    def _tablet_target(self):
        """서판을 붙일 곳: 열린 묶음 id, 없으면 None(다음 묶음을 기다림)과 그곳의 조건 SQL."""
        bid = self.open_batch()
        if bid is None:
            return None, "batch_id IS NULL AND league IS ?", (self.league,)
        return bid, "batch_id=?", (bid,)

    def register_tablet(self, text, same_key, info, now, slots, allow_same=False):
        """서판을 열린 묶음(없으면 다음 묶음)에 붙인다. (묶음 id 또는 None, 붙은 뒤의 서판 수, 서판 id).
        칸이 다 찼으면 NoTarget. 같은 서판이 이미 있으면 allow_same이 아닐 때 SameTablet(사용자에게 물을 것)."""
        bid, where, args = self._tablet_target()
        have = [k for (k,) in self.db.execute(f"SELECT same_key FROM tablets WHERE {where}", args)]
        place = f"묶음 {bid}" if bid else "다음 묶음"
        if len(have) >= slots:
            raise NoTarget(f"{place}에 서판이 이미 {len(have)}장 있어 더하지 않았습니다(최대 {slots}장). "
                           "잘못 등록한 서판은 기록을 끝낸 뒤 통계 화면의 [묶음 고치기]에서 떼거나, 새 묶음을 시작해 다시 등록하세요.")
        if same_key in have and not allow_same:
            raise SameTablet(f"같은 서판이 이미 {place}에 {have.count(same_key)}장 등록돼 있습니다.")
        tid = self.db.execute(
            "INSERT INTO tablets (league, batch_id, registered_at, text, same_key, info) VALUES (?,?,?,?,?,?)",
            (self.league, bid, now, text, same_key, json.dumps(info, ensure_ascii=False))).lastrowid
        self.db.commit()
        return bid, len(have) + 1, tid

    def remove_tablet(self, tid):
        """등록을 되돌린다(오버레이의 취소). 열린 묶음이나 기다리는 중인 서판만 지운다. 지웠는지."""
        bid = self.open_batch()
        cur = self.db.execute("DELETE FROM tablets WHERE id=? AND league IS ? AND (batch_id IS ? OR batch_id IS NULL)",
                              (tid, self.league, bid))
        self.db.commit()
        return cur.rowcount == 1

    def undo_waystone(self, registered, previous):
        """경로석 등록을 되돌린다(오버레이의 취소). 기다리는 것이 그때 등록한 것(registered, pending_waystone 값)일
        때만, 그 전에 기다리던 것(previous, 없으면 None)으로 돌린다. 이미 판에 붙었으면 False."""
        if self.pending_waystone() != registered:
            return False
        if previous is None:
            self.db.execute("DELETE FROM state WHERE key=?", (self._pending_key(),))
        else:
            self.db.execute("INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)",
                            (self._pending_key(), json.dumps(previous, ensure_ascii=False)))
        self.db.commit()
        return True

    def current_tablets(self):
        """(묶음 id 또는 None, [해석 결과]): 열린 묶음(없으면 다음 묶음을 기다리는 것)의 서판."""
        bid, where, args = self._tablet_target()
        return bid, [json.loads(i) for (i,) in self.db.execute(
            f"SELECT info FROM tablets WHERE {where} ORDER BY id", args)]

    def waiting_tablets(self):
        """다음 묶음을 기다리는 서판의 해석 결과(열린 묶음이 있어도 기다리는 것이 있을 수 있다:
        빈 DB에서 --replay로 연 지난 묶음 뒤, 아직 판이 시작되지 않았을 때)."""
        return [json.loads(i) for (i,) in self.db.execute(
            "SELECT info FROM tablets WHERE batch_id IS NULL AND league IS ? ORDER BY id", (self.league,))]

    def clear_tablets(self):
        """열린 묶음과 다음 묶음을 기다리는 서판을 지운다. 지운 수."""
        bid = self.open_batch()
        cur = self.db.execute("DELETE FROM tablets WHERE (batch_id IS NULL AND league IS ?) OR batch_id IS ?",
                              (self.league, bid if bid is not None else -1))
        self.db.commit()
        return cur.rowcount

    def reparse_items(self, parse):
        """원문에서 해석 결과를 다시 만들어, 달라진 것만 고친다(해석 방식을 고친 뒤 기록에 반영). 고친 수.
        parse(원문) -> dict."""
        changed = 0
        for table, text_col, info_col in (("tablets", "text", "info"), ("runs", "waystone", "waystone_info")):
            for row_id, text, info in self.db.execute(
                    f"SELECT id, {text_col}, {info_col} FROM {table} WHERE {text_col} IS NOT NULL").fetchall():
                new = json.dumps(parse(text), ensure_ascii=False)
                if new != info:
                    self.db.execute(f"UPDATE {table} SET {info_col}=? WHERE id=?", (new, row_id))
                    changed += 1
        if changed:
            self.db.commit()
        return changed

    # ---- watch 상태

    def load_state(self):
        row = self.db.execute("SELECT value FROM state WHERE key='watch'").fetchone()
        return json.loads(row[0]) if row else None

    def save_state(self, state):
        self.db.execute(
            "INSERT OR REPLACE INTO state (key, value) VALUES ('watch', ?)",
            (json.dumps(state, ensure_ascii=False),),
        )
        self.db.commit()
