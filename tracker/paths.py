"""설정과 기록을 두는 폴더(데이터 폴더). 이 프로그램이 쓰는 파일의 경로는 모두 여기서 정한다.

데이터 폴더는 프로그램 폴더 밖의 사용자별 폴더 %LOCALAPPDATA%\\poe2-tracker 다. 프로그램 옆에 두면 새 버전으로 바꿀 때
지워질 수 있다(docs/distribution.md). 프로그램 폴더에는 바뀌지 않는 것(config.json, web/, assets/)만 둔다.

개발·시험용으로 환경 변수 POE2_TRACKER_DATA에 다른 폴더를 줄 수 있다. 그때는 옛 data/ 폴더를 옮기지 않는다.
시험은 늘 임시 폴더를 쓴다.
"""
import filecmp
import os
import pathlib
import shutil
import sqlite3
import tempfile
import time

APP = "poe2-tracker"
ENV = "POE2_TRACKER_DATA"

# 데이터 폴더 안의 이름. 새 파일·폴더는 여기에 더한다
NAMES = {
    "settings": "settings.json",        # 이 PC에서 정한 값(config.json을 덮어씀)
    "db": "runs.sqlite",                # 기록
    "captures": "captures",             # 캡처한 보상 칸 이미지
    "stats": "stats",                   # stats가 만드는 통계 화면
    "gamedata": "gamedata",             # 받아 둔 이름표, 시세 항목, 아이콘
    "marks": "marks",                   # 이 PC의 캡처로 만든 글자 기준 모양(marks-<칸>px.json, marks_learn.py)
    "update_block": "update-block.json",    # 4xx로 끝난 아이템 데이터 받기의 기록(datastate.blocked)
    "grid_shot": "grid-shot.png",       # [보상 칸 정하기]가 찍은 게임 화면. 칸 정하기 창이 읽자마자 지운다
    "update": "update",                 # 새 버전을 받는 동안의 임시 자리(update_files.py). 끝나면 지운다
    "update_old": "update-old.json",    # 업데이트가 옆에 남긴 예전 버전 폴더의 목록. 여기 있는 것만 지운다(selfupdate.py)
    "regexes": "regexes.json",          # 게임 검색창에 붙여 넣을 정규식 목록(regexes.py)
    "logs": "logs",                     # 오버레이 [통계]·[설정]이 띄운 명령의 출력
}

OLD_NAME = "data"           # 옛 데이터 폴더: 프로그램 폴더 아래 data/
MOVED_NOTE = "MOVED.txt"    # 옛 폴더를 옮긴 뒤 그 안에 남기는 안내. 있으면 다시 옮기지 않는다
OLD_GUIDE_BROWSER = "guide-browser"     # 지운 가이드 창(2026-12-22)의 Edge 폴더. 예전 버전이 열어 두면 복사하지 못한다
SKIP_SUFFIXES = ("-journal", "-wal", "-shm", ".part")   # 옮기지 않는 임시 파일(SQLite 보조 파일, 쓰다 만 파일)


def make_dir_inherited(prefix):
    """prefix 뒤에 겹치지 않는 번호를 붙인 새 폴더를 만들고 그 경로를 돌려준다. tempfile.mkdtemp를 쓰지 않는다:
    파이썬 3.12.4부터 Windows의 mkdtemp(mode 0o700)는 상속을 끊은 소유자 전용 허용 목록(SYSTEM, Administrators,
    OWNER RIGHTS)을 건다. 옮기는 중의 폴더가 그대로 데이터 폴더가 되므로, 그 안에 관리자 권한 프로세스(예: 관리자
    터미널에서 켠 watch)가 만든 파일은 소유자가 Administrators가 되어 일반 권한 사용자가 열지 못한다(2026-12-10 실측).
    보통 mkdir은 위 폴더의 허용 목록(사용자 본인 포함)을 상속한다."""
    for n in range(1, 10000):
        path = f"{prefix}{os.getpid()}-{n}"
        try:
            os.mkdir(path)
            return path
        except FileExistsError:
            continue
    raise OSError(f"임시 폴더를 만들지 못했습니다: {prefix}")


def overridden(environ=None):
    environ = os.environ if environ is None else environ
    return bool(environ.get(ENV, "").strip())


def data_dir(environ=None):
    """데이터 폴더. POE2_TRACKER_DATA가 있으면 그 폴더, 없으면 %LOCALAPPDATA%\\poe2-tracker."""
    environ = os.environ if environ is None else environ
    override = environ.get(ENV, "").strip()
    if override:
        return os.path.abspath(os.path.expanduser(override))
    base = environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, APP)


def path(name, base=None):
    """데이터 폴더 안의 파일·폴더 경로. name은 NAMES의 열쇠."""
    return os.path.join(base or data_dir(), NAMES[name])


# ---- 옛 data/ 옮기기


class MigrationError(Exception):
    pass


class Conflict(MigrationError):
    """옛 data/와 새 데이터 폴더 양쪽에 기록이 있다. 어느 쪽을 쓸지는 사용자가 정한다(자동으로 합치지 않는다)."""

    def __init__(self, old, new, old_records, new_records):
        self.old, self.new = old, new
        self.old_records, self.new_records = old_records, new_records
        super().__init__(f"옛 폴더({old})와 새 폴더({new}) 양쪽에 기록이 있습니다")


def _empty(folder):
    return not os.path.isdir(folder) or not os.listdir(folder)


def _skipped(name):
    return name.endswith(SKIP_SUFFIXES)


def _files(top):
    """top 아래 옮길 파일의 상대 경로(정렬)."""
    out = []
    for folder, dirs, names in os.walk(top):
        dirs.sort()
        for name in sorted(names):
            if not _skipped(name):
                out.append(os.path.relpath(os.path.join(folder, name), top))
    return out


def _is_db(rel):
    return rel.endswith(".sqlite")


def _open_ro(file):
    # 읽기 전용으로 연다: 옛 기록을 바꾸지 않는다
    return sqlite3.connect(pathlib.Path(os.path.abspath(file)).as_uri() + "?mode=ro", uri=True, timeout=10)


SIDE_FILES = ("-journal", "-wal", "-shm")


def _side_files(file):
    return [file + s for s in SIDE_FILES if os.path.exists(file + s)]


class _Readable:
    """SQLite 파일을 읽기 전용으로 여는 문맥. 쓰다 끊긴 흔적(hot journal, -wal)이 남아 읽기 전용으로는 열 수
    없으면, 파일과 보조 파일을 임시 폴더에 복사해 그 사본에서 되돌린 뒤 사본을 연다. 원본에는 쓰지 않는다."""

    def __init__(self, file):
        self.file = file
        self.tmp = None
        self.db = None

    def __enter__(self):
        try:
            self.db = _open_ro(self.file)
            self.db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            return self.db
        except sqlite3.OperationalError:
            if self.db is not None:
                self.db.close()
                self.db = None
            if not _side_files(self.file):
                raise
        self.tmp = tempfile.mkdtemp(prefix="poe2-tracker-recover-")
        copy = os.path.join(self.tmp, os.path.basename(self.file))
        for src in [self.file] + _side_files(self.file):
            shutil.copyfile(src, copy + src[len(self.file):])
        self.db = sqlite3.connect(copy, timeout=10)     # 사본을 열면 SQLite가 사본에서 되돌린다
        self.db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        return self.db

    def __exit__(self, *exc):
        if self.db is not None:
            self.db.close()
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
        return False


def _copy_db(src, dst):
    """SQLite 백업으로 복사한다(다른 프로그램이 쓰는 중이어도 한 시점의 온전한 사본)."""
    with _Readable(src) as source:
        target = sqlite3.connect(dst)
        try:
            source.backup(target)
        finally:
            target.close()


def _counts_of(db):
    tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {t: db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}


def _table_counts(file, readonly):
    if readonly:
        with _Readable(file) as db:
            return _counts_of(db)
    db = sqlite3.connect(file)
    try:
        return _counts_of(db)
    finally:
        db.close()


def _integrity(file):
    db = sqlite3.connect(file)
    try:
        return db.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        db.close()


# 데이터 폴더에 "기록이 있다"의 기준(docs/distribution.md "데이터 폴더"). 하나라도 있으면 기록이 있는 폴더다.
# 받아 둔 아이템 데이터(gamedata), 통계 화면, logs는 다시 받거나 만들 수 있어 기록으로 보지 않는다.
# 지운 기능이 남긴 파일(액트 스톱워치의 stopwatch.json, 2026-12-15 삭제. 가이드의 guides/, guide-browser/와 빌드 분석의
# analyses/, 2026-12-22 삭제)도 기록으로 보지 않는다. 옮길 때는 다른 파일과 같이 복사된다(_copy_tree는 이름을 가리지 않는다).
RECORD_TABLES = ("runs", "captures", "tablets")


def records(folder):
    """folder에 있는 사용자 기록. {"runs", "captures", "tablets": 수, "settings": bool}.
    runs.sqlite를 읽지 못하면 수는 None(기록이 있는 것으로 본다)."""
    out = {t: 0 for t in RECORD_TABLES}
    out["settings"] = os.path.isfile(path("settings", folder))
    db = path("db", folder)
    if os.path.isfile(db):
        try:
            counts = _table_counts(db, True)
            for t in RECORD_TABLES:
                out[t] = counts.get(t, 0)
        except (OSError, sqlite3.Error):
            for t in RECORD_TABLES:
                out[t] = None
    return out


def has_records(rec):
    return rec["settings"] or any(rec[t] != 0 for t in RECORD_TABLES)


def describe(rec):
    """records()를 사람이 읽는 한 줄로."""
    if rec["runs"] is None:
        parts = ["기록 파일(runs.sqlite)을 읽지 못함"]
    else:
        parts = [f"판 {rec['runs']}개, 캡처 {rec['captures']}개, 서판·경로석 {rec['tablets']}개"]
    parts.append("설정 있음" if rec["settings"] else "설정 없음")
    return ", ".join(parts)


def verify(old, new):
    """new가 old의 온전한 사본인지. 맞으면 {"files", "runs", "captures"}, 아니면 MigrationError.
    파일은 바이트까지 같아야 하고, SQLite 파일은 표마다 줄 수가 같고 무결성 검사가 ok여야 한다."""
    files = _files(old)
    if _files(new) != files:
        missing = sorted(set(files) - set(_files(new)))
        raise MigrationError(f"복사본에 없는 파일이 있습니다: {', '.join(missing[:3]) or '(파일 목록이 다름)'}")
    counts = {}
    for rel in files:
        a, b = os.path.join(old, rel), os.path.join(new, rel)
        if _is_db(rel):
            before, after = _table_counts(a, True), _table_counts(b, False)
            if before != after:
                raise MigrationError(f"{rel}의 기록 수가 다릅니다(옮기는 동안 다른 프로그램이 썼을 수 있습니다)")
            check = _integrity(b)
            if check != "ok":
                raise MigrationError(f"{rel} 복사본의 무결성 검사 실패: {check}")
            if rel == NAMES["db"]:
                counts = after
        elif not filecmp.cmp(a, b, shallow=False):
            raise MigrationError(f"{rel} 복사본이 원본과 다릅니다")
    return {"files": len(files), "runs": counts.get("runs", 0), "captures": counts.get("captures", 0)}


def _locked(err):
    # Windows: 다른 프로세스가 연 파일(ERROR_SHARING_VIOLATION 32, ERROR_LOCK_VIOLATION 33)
    return getattr(err, "winerror", None) in (32, 33) or isinstance(err, PermissionError)


def _copy_tree(old, stage):
    for rel in _files(old):
        src, dst = os.path.join(old, rel), os.path.join(stage, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            if _is_db(rel):
                _copy_db(src, dst)
            else:
                shutil.copy2(src, dst)
        except OSError as err:
            if rel.split(os.sep)[0] == OLD_GUIDE_BROWSER and _locked(err):
                raise MigrationError("가이드 창(Edge)이 열려 있어 그 폴더를 복사하지 못했습니다. "
                                     "예전 버전의 가이드 창과 watch를 끄고 다시 실행하세요") from err
            raise


def _stamp(clock):
    return (clock or (lambda: time.strftime("%Y-%m-%d %H:%M:%S")))()


def _aside_name(new, stamp):
    base = f"{os.path.abspath(new)}.unused-{stamp.replace('-', '').replace(':', '').replace(' ', '-')}"
    name, n = base, 1
    while os.path.exists(name):
        n += 1
        name = f"{base}-{n}"
    return name


def _write_note(old, text):
    try:
        with open(os.path.join(old, MOVED_NOTE), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass        # 안내를 못 남겨도 새 폴더에 기록이 있으므로 다시 옮기지 않는다


def migrate(old, new, clock=None):
    """옛 데이터 폴더 old를 새 데이터 폴더 new로 복사하고 확인한다. old는 지우지 않는다.

    옮기는 때: old에 기록(records())이 있고, old에 옮겼다는 안내(MOVED_NOTE)가 없고, new에 기록이 없을 때.
    new가 있지만 기록이 없으면(다른 곳에서 명령을 한 번 실행해 생긴 빈 폴더 등) new를 옆으로 치우고
    (new.unused-날짜, 지우지 않음) 옮긴다. new에도 기록이 있으면 Conflict(어느 쪽을 쓸지 사용자가 정한다).
    old에 기록이 없으면(받아 둔 아이템 데이터뿐) 옮기지 않는다.

    옮겼으면 verify()의 수(files, runs, captures)와 치운 폴더("aside", 없으면 None)를, 옮길 것이 없으면
    None을 돌려준다. 실패하면 MigrationError. 그때 new는 그대로고(쓰다 만 사본은 지움) old도 그대로다.

    new 옆의 임시 폴더에 복사·확인한 뒤 이름을 바꿔 한 번에 내놓는다. 그래서 두 프로세스가 동시에 옮겨도
    먼저 끝낸 쪽 하나만 남고, 나머지는 자기 사본을 지운다.
    """
    if os.path.normcase(os.path.abspath(old)) == os.path.normcase(os.path.abspath(new)):
        return None
    if _empty(old) or os.path.exists(os.path.join(old, MOVED_NOTE)):
        return None
    old_rec = records(old)
    if not has_records(old_rec):
        return None
    if not _empty(new):
        new_rec = records(new)
        if has_records(new_rec):
            raise Conflict(old, new, old_rec, new_rec)
    parent = os.path.dirname(os.path.abspath(new))
    os.makedirs(parent, exist_ok=True)
    stage = make_dir_inherited(os.path.join(parent, os.path.basename(new) + ".moving-"))
    stamp = _stamp(clock)
    aside = None
    try:
        try:
            _copy_tree(old, stage)
            counts = verify(old, stage)
        except MigrationError:
            raise
        except (OSError, sqlite3.Error) as err:
            raise MigrationError(f"복사하지 못했습니다: {err}") from err
        if os.path.exists(os.path.join(old, MOVED_NOTE)):
            return None     # 다른 프로세스가 먼저 옮겼다
        if not _empty(new):
            now = records(new)
            if has_records(now):
                if now == records(stage):
                    return None     # 다른 프로세스가 같은 기록을 먼저 옮겼다(안내 파일은 곧 그쪽이 남긴다)
                raise Conflict(old, new, old_rec, now)
            aside = _aside_name(new, stamp)
            try:
                os.rename(new, aside)
            except OSError as err:
                raise MigrationError(f"기록이 없는 새 폴더({new})를 옆으로 치우지 못했습니다"
                                     f"(그 폴더를 쓰는 다른 창이 있으면 끄고 다시 실행하세요): {err}") from err
        elif os.path.isdir(new):
            os.rmdir(new)       # 빈 폴더만 지워진다
        try:
            os.rename(stage, new)
        except OSError as err:
            if aside:
                try:
                    os.rename(aside, new)
                except OSError:
                    pass
                aside = None
            if not _empty(new) and has_records(records(new)):
                return None     # 다른 프로세스가 먼저 옮겼다
            raise MigrationError(f"새 폴더를 만들지 못했습니다: {err}") from err
    finally:
        if os.path.isdir(stage):
            shutil.rmtree(stage, ignore_errors=True)
    _write_note(old, f"{stamp}에 이 폴더의 내용을 아래 폴더로 복사했습니다. 프로그램은 이제 그 폴더를 씁니다.\n"
                     f"{new}\n"
                     f"판 {counts['runs']}개, 캡처 {counts['captures']}개, 파일 {counts['files']}개를 확인했습니다.\n"
                     "새 폴더에서 기록이 잘 보이면 이 폴더는 지워도 됩니다. 이 파일이 있으면 다시 옮기지 않습니다.\n")
    return dict(counts, aside=aside)


def keep_new(old, new, clock=None):
    """양쪽에 기록이 있을 때 사용자가 새 폴더를 쓰기로 했다: old에 안내 파일만 남겨 다시 묻지 않는다.
    old의 기록은 옮기지도 지우지도 않는다."""
    rec = records(old)
    with open(os.path.join(old, MOVED_NOTE), "w", encoding="utf-8") as f:
        f.write(f"{_stamp(clock)}에 사용자가 이 폴더 대신 아래 폴더를 쓰기로 했습니다. 이 폴더의 기록은 옮기지 않았습니다.\n"
                f"{new}\n"
                f"이 폴더에 남은 것: {describe(rec)}.\n"
                "이 기록을 다시 쓰려면 이 파일을 지우고, 위 폴더의 이름을 바꾼 뒤 프로그램을 다시 실행하세요.\n")


def use_old(old, new, clock=None):
    """양쪽에 기록이 있을 때 사용자가 옛 폴더를 쓰기로 했다: new를 옆으로 치우고(지우지 않음) old를 옮긴다."""
    aside = _aside_name(new, _stamp(clock))
    try:
        os.rename(new, aside)
    except OSError as err:
        raise MigrationError(f"새 폴더({new})를 옆으로 치우지 못했습니다"
                             f"(그 폴더를 쓰는 다른 창이 있으면 끄고 다시 실행하세요): {err}") from err
    try:
        counts = migrate(old, new, clock)
    except BaseException:
        try:
            if not os.path.exists(new):
                os.rename(aside, new)
        except OSError:
            pass
        raise
    return dict(counts or {}, aside=aside)


def conflict_lines(err):
    """Conflict를 사용자에게 보일 줄들."""
    return [
        "설정과 기록이 두 곳에 있어 멈춥니다. 어느 쪽을 쓸지 정해 주세요(자동으로 합치지 않습니다).",
        f"  옛 폴더: {err.old}",
        f"    {describe(err.old_records)}",
        f"  새 폴더: {err.new}",
        f"    {describe(err.new_records)}",
        "  옛 기록을 쓰기: 새 폴더는 이름을 바꿔 옆에 두고(지우지 않음) 옛 폴더를 복사해 씁니다.",
        "  새 폴더를 쓰기: 옛 폴더는 그대로 두고 그 안에 MOVED.txt를 남겨 다시 묻지 않습니다.",
    ]


def dev_copy_problem(program_dir, environ=None, frozen=False):
    """저장소 본체가 아닌 곳(git worktree, 시험용 사본)에서 소스로 실행하는데 POE2_TRACKER_DATA가 없으면 그 이유를,
    아니면 None. 그런 곳에서 실행하면 사용자의 실제 데이터 폴더를 만들거나 바꾸게 되므로 멈춘다.
    저장소 본체는 .git이 폴더다(worktree는 .git이 파일, 사본은 없음). 실행 파일로 묶였으면 따지지 않는다."""
    if frozen or overridden(environ):
        return None
    if os.path.isdir(os.path.join(program_dir, ".git")):
        return None
    return (f"이 프로그램 폴더({program_dir})는 저장소 본체가 아닙니다(git worktree나 사본). "
            f"사용자의 데이터 폴더({data_dir(environ)})를 건드리지 않게 멈춥니다. "
            f"개발·시험에는 환경 변수 {ENV}에 임시 폴더를 주세요.")


def migrate_old(program_dir, log=print, environ=None):
    """프로그램 폴더의 옛 data/를 데이터 폴더로 옮긴다(명령마다 처음에 한 번). POE2_TRACKER_DATA를 주면 하지 않는다.
    옮기지 못하면 MigrationError, 양쪽에 기록이 있으면 Conflict(그대로 멈춰야 기록이 두 곳으로 나뉘지 않는다)."""
    if overridden(environ):
        return None
    old, new = os.path.join(program_dir, OLD_NAME), data_dir(environ)
    counts = migrate(old, new)
    if counts:
        report(counts, old, new, log)
    return counts


def report(counts, old, new, log=print):
    log(f"설정과 기록을 새 폴더로 옮겼습니다: {new}")
    log(f"  판 {counts['runs']}개, 캡처 {counts['captures']}개, 파일 {counts['files']}개를 확인했습니다. "
        f"옛 폴더 {old}는 그대로 두었습니다(확인 뒤 지워도 됩니다).")
    if counts.get("aside"):
        log(f"  그 전에 있던 기록 없는 새 폴더는 {counts['aside']}로 이름을 바꿔 두었습니다(지워도 됩니다).")
