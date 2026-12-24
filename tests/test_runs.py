import os
import tempfile
import unittest

from tracker.__main__ import follow, start_offset
from tracker.parser import LogParser
from tracker.runs import RunTracker, COMPLETED, ACTIVE, ABANDONED
from tracker.store import Store

P = "2026/12/04 {} 1 abc [{} Client 1] {}"


def area(t, name, seed):
    return P.format(t, "DEBUG", f'Generating level 80 area "{name}" with seed {seed}')


def death(t):
    return P.format(t, "INFO", ": 테스트캐릭님이 사망했습니다.")


def session(store, lines, snap=None):
    """watch를 한 번 켠 것과 같다. 새 RunTracker로 줄을 처리하고 끝난 시점의 상태를 돌려준다."""
    parser = LogParser(["^: .*사망"])
    tracker = RunTracker(["Map"], ["Hideout"], 120, store.update, store.insert)
    if snap:
        tracker.restore(snap)
    for line in lines:
        ev = parser.parse(line)
        if ev:
            tracker.feed(ev)
    return tracker.snapshot()


def recording(league="Standard", since="2026-12-04 00:00:00"):
    """기록을 켜 둔(묶음 1이 열린) 빈 기록."""
    store = Store(":memory:", league)
    store.start_recording(since)
    return store


def rows(store):
    return store.db.execute(
        "SELECT batch_id, area, seed, started_at, seconds, deaths, status FROM runs ORDER BY id"
    ).fetchall()


def play(lines, excluded=()):
    store = recording()
    runs = []

    def on_new(run):
        store.insert(run)
        runs.append(run)

    parser = LogParser(["^: .*사망", "^: .*has been slain"])
    tracker = RunTracker(["Map"], ["Hideout"], 120, store.update, on_new, excluded)
    for line in lines:
        ev = parser.parse(line)
        if ev:
            tracker.feed(ev)
    return runs, store


class RunRules(unittest.TestCase):
    def test_hideout_return_completes(self):
        runs, _ = play([
            area("20:00:00", "MapCrypt", 111),
            area("20:05:30", "HideoutTwisted", 1),
        ])
        self.assertEqual(runs[0].status, COMPLETED)
        self.assertEqual(runs[0].seconds, 330)

    def test_death_return_is_not_completion(self):
        runs, store = play([
            area("20:00:00", "MapCrypt", 111),
            death("20:02:00"),
            area("20:02:05", "HideoutTwisted", 1),
        ])
        self.assertEqual([(r.status, r.died) for r in runs], [(COMPLETED, True)])
        self.assertEqual(store.db.execute("SELECT status, died FROM runs").fetchall(), [(COMPLETED, 1)])

    def test_lost_map_after_death_stays_marked(self):
        runs, store = play([
            area("20:00:00", "MapCrypt", 111),
            death("20:02:00"),
            area("20:02:05", "HideoutTwisted", 1),
            area("20:03:00", "MapAugury", 222),
            area("20:06:00", "HideoutTwisted", 1),
        ])
        self.assertEqual([(r.status, r.died) for r in runs], [(COMPLETED, True), (COMPLETED, False)])
        self.assertEqual(store.db.execute("SELECT area, status, died, seconds FROM runs ORDER BY id").fetchall(),
                         [("MapCrypt", "skipped", 1, 125.0), ("MapAugury", COMPLETED, 0, 180.0)])    # 캡처하지 않은 앞 판은 뺀 판

    def test_death_then_reenter_same_map_continues(self):
        runs, _ = play([
            area("20:00:00", "MapCrypt", 111),
            death("20:02:00"),
            area("20:02:05", "HideoutTwisted", 1),
            area("20:03:05", "MapCrypt", 111),
            area("20:05:05", "HideoutTwisted", 1),
        ])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].status, COMPLETED)
        self.assertEqual((runs[0].deaths, runs[0].died), (1, False))    # 살아서 끝냈다
        self.assertEqual(runs[0].seconds, 125 + 120)  # 은신처 1분 제외

    def test_checkpoint_revive_then_finish_is_completion(self):
        runs, _ = play([
            area("20:00:00", "MapCrypt", 111),
            death("20:01:00"),
            area("20:01:10", "MapCrypt", 111),  # 맵 안에서 부활
            area("20:01:40", "HideoutTwisted", 1),
        ])
        self.assertEqual(runs[0].status, COMPLETED)

    def test_old_death_does_not_block_completion(self):
        runs, _ = play([
            area("20:00:00", "MapCrypt", 111),
            death("20:01:00"),
            area("20:10:00", "HideoutTwisted", 1),
        ])
        self.assertEqual(runs[0].status, COMPLETED)

    def test_reenter_after_completion_reopens(self):
        runs, _ = play([
            area("20:00:00", "MapCrypt", 111),
            area("20:02:00", "HideoutTwisted", 1),
            area("20:03:00", "MapCrypt", 111),
        ])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].status, ACTIVE)

    def test_excluded_area_is_not_a_run(self):
        runs, store = play([
            area("20:00:00", "MapAbyssPit", 1),         # 제외 지역: 판이 아니다
            area("20:05:00", "HideoutTwisted", 1),
            area("20:06:00", "MapCrypt", 111),
            area("20:08:00", "MapAbyssPit", 2),         # 맵 안에서 들르면 그 판이 이어진다
            area("20:10:00", "HideoutTwisted", 1),
        ], excluded=["MapAbyss"])
        self.assertEqual([(r.area, r.status, r.seconds) for r in runs], [("MapCrypt", COMPLETED, 240)])
        self.assertEqual(len(rows(store)), 1)

    def test_new_map_without_return_abandons(self):
        runs, _ = play([
            area("20:00:00", "MapCrypt", 111),
            area("20:30:00", "MapAugury", 222),
        ])
        self.assertEqual([r.status for r in runs], [ABANDONED, ACTIVE])

    def test_batch_does_not_roll_by_count(self):
        lines = []
        for i in range(12):
            lines += [
                area(f"{20 + i // 6}:{i % 6}0:00", "MapCrypt", 100 + i),
                area(f"{20 + i // 6}:{i % 6}5:00", "HideoutTwisted", 1),
            ]
        runs, _ = play(lines)
        self.assertEqual({r.batch_id for r in runs}, {1})     # 사용자가 닫을 때까지 한 묶음


class Recording(unittest.TestCase):
    """기록 켜기·끄기(사용자 결정 2026-12-09): 기록 켜짐 = 묶음이 열려 있음."""

    def test_nothing_is_recorded_while_off(self):
        store = Store(":memory:", "Standard")
        session(store, [area("20:00:00", "MapCrypt", 111), area("20:05:00", "HideoutTwisted", 1)])
        self.assertEqual((rows(store), store.open_batch()), ([], None))
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM batches").fetchone(), (0,))   # 저절로 열지 않는다

    def test_only_runs_inside_the_interval(self):
        store = Store(":memory:", "Standard")
        session(store, [area("19:00:00", "MapOff1", 1), area("19:05:00", "HideoutTwisted", 1)])
        store.start_recording("2026-12-04 19:30:00")
        session(store, [area("20:00:00", "MapOn", 2), area("20:05:00", "HideoutTwisted", 1)])
        store.close_batch("2026-12-04 20:10:00")
        session(store, [area("21:00:00", "MapOff2", 3), area("21:05:00", "HideoutTwisted", 1)])
        self.assertEqual([(r[0], r[1]) for r in rows(store)], [(1, "MapOn")])

    def test_run_started_in_the_second_recording_was_turned_off_is_not_recorded(self):
        # 실제 e2e에서 찾음: 끈 그 초에 맵에 들어간 판이 닫힌 묶음에 들어갔다
        store = recording()
        store.close_batch("2026-12-04 20:00:00")
        session(store, [area("20:00:00", "MapAfterOff", 1), area("20:05:00", "HideoutTwisted", 1)])
        store.start_recording("2026-12-04 20:10:00")
        session(store, [area("20:10:00", "MapSameSecondOn", 2), area("20:15:00", "HideoutTwisted", 1)])
        self.assertEqual([(r[0], r[1]) for r in rows(store)], [(2, "MapSameSecondOn")])

    def test_turning_on_in_a_map_skips_that_run(self):
        store = Store(":memory:", "Standard")
        snap = session(store, [area("20:00:00", "MapBefore", 1)])
        store.start_recording("2026-12-04 20:02:00")            # 맵 안에서 켬
        session(store, [area("20:05:00", "HideoutTwisted", 1), area("20:06:00", "MapBefore", 1),   # 같은 맵 재입장도
                        area("20:08:00", "HideoutTwisted", 1),
                        area("20:10:00", "MapNext", 2), area("20:15:00", "HideoutTwisted", 1)], snap)
        self.assertEqual([r[1] for r in rows(store)], ["MapNext"])

    def test_restart_continues_the_open_batch_but_loses_the_runs_in_between(self):
        # 프로그램을 끈 동안의 로그는 읽지 않는다(watch는 켤 때 로그 끝부터). 그 사이의 판은 빠진다
        store = recording()
        session(store, [area("20:00:00", "MapA", 1), area("20:05:00", "HideoutTwisted", 1)])
        # 꺼져 있는 동안 MapB(20:10)를 돌았다: 다시 켠 뒤에는 그 뒤의 줄만 읽는다
        session(store, [area("20:30:00", "MapC", 3), area("20:35:00", "HideoutTwisted", 1)])
        self.assertEqual([(r[0], r[1]) for r in rows(store)], [(1, "MapA"), (1, "MapC")])
        self.assertEqual(store.open_batch(), 1)

    def test_restart_marks_the_run_left_in_a_map_abandoned(self):
        store = recording()
        session(store, [area("20:00:00", "MapA", 1)])           # 맵 안에서 프로그램을 껐다
        self.assertEqual(store.abandon_unfinished(), 1)          # 다시 켤 때
        self.assertEqual(rows(store)[0][6], ABANDONED)
        store.close_batch("2026-12-04 21:00:00")                 # 맵 안이던 판이 남아 있지 않으니 닫힌다

    def test_restart_keeps_death_state_within_a_session(self):
        store = recording()
        snap = session(store, [area("20:00:00", "MapCrypt", 111), death("20:02:00")])
        session(store, [area("20:02:05", "HideoutTwisted", 1)], snap)
        self.assertEqual(rows(store)[0][4:], (125.0, 1, COMPLETED))
        self.assertEqual(store.db.execute("SELECT died FROM runs").fetchone(), (1,))


class Replay(unittest.TestCase):
    def test_replay_twice_does_not_duplicate(self):
        log = [
            area("20:00:00", "MapCrypt", 111),
            death("20:01:00"),
            area("20:05:00", "HideoutTwisted", 1),
            area("20:06:00", "MapAugury", 222),
            area("20:10:00", "HideoutTwisted", 1),
        ]
        store = recording()
        session(store, log)
        first = rows(store)
        session(store, log)
        self.assertEqual(len(first), 2)
        self.assertEqual(rows(store), first)

    def test_replay_repairs_a_run_left_active(self):
        store = recording()
        session(store, [area("20:00:00", "MapCrypt", 111)])  # 복귀 줄을 놓친 채 남은 판
        session(store, [
            area("20:00:00", "MapCrypt", 111),
            area("20:08:00", "HideoutTwisted", 1),
        ])
        self.assertEqual(len(rows(store)), 1)
        self.assertEqual(rows(store)[0][4:], (480.0, 0, COMPLETED))

    def test_replay_adds_runs_inside_intervals_only(self):
        store = Store(":memory:", "Standard")
        store.start_recording("2026-12-04 19:50:00")
        store.close_batch("2026-12-04 20:20:00")
        store.start_recording("2026-12-04 20:50:00")
        log = [area("19:00:00", "MapOff1", 1), area("19:05:00", "HideoutTwisted", 1),
               area("20:00:00", "MapIn1", 2), area("20:05:00", "HideoutTwisted", 1),
               area("20:30:00", "MapOff2", 3), area("20:35:00", "HideoutTwisted", 1),
               area("21:00:00", "MapIn2", 4), area("21:05:00", "HideoutTwisted", 1)]
        session(store, log)                                     # --replay(처음부터)
        self.assertEqual([(r[0], r[1]) for r in rows(store)], [(1, "MapIn1"), (2, "MapIn2")])
        session(store, log)
        self.assertEqual(len(rows(store)), 2)

    def test_old_batches_use_first_run_to_last_end_as_interval(self):
        # 기록 키 전의 묶음은 첫 판이 시작될 때 열렸다(started_at = 첫 판 시작). 닫힌 시각이 있으면 거기까지,
        # 없으면(묶음 끝 키가 생기기 전, 판 수로 넘기던 때의 묶음) 마지막 판의 끝까지를 기록 구간으로 본다.
        # 닫히지 않은 묶음 중 가장 늦은 것은 지금 열린 묶음이다(끝 없음)
        store = Store(":memory:", "Standard")
        db = store.db
        db.execute("INSERT INTO batches (started_at, league) VALUES ('2026-12-04 20:00:00', 'Standard')")
        db.execute("INSERT INTO batches (started_at, league, closed_at)"
                   " VALUES ('2026-12-04 21:00:00', 'Standard', '2026-12-04 21:30:00')")
        db.execute("INSERT INTO batches (started_at, league) VALUES ('2026-12-04 22:00:00', 'Standard')")
        db.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, ended_at, status) VALUES"
                   " (1, 'MapA', 1, 80, '2026-12-04 20:00:00', '2026-12-04 20:10:00', 'completed'),"
                   " (1, 'MapZ', 9, 80, '2026-12-04 20:20:00', '2026-12-04 20:30:00', 'completed')")
        db.commit()
        self.assertEqual(store.open_batch(), 3)
        log = [area("20:00:00", "MapA", 1), area("20:10:00", "HideoutTwisted", 1),
               area("20:12:00", "MapLost", 5), area("20:15:00", "HideoutTwisted", 1),   # 묶음 1 구간 안
               area("20:20:00", "MapZ", 9), area("20:30:00", "HideoutTwisted", 1),
               area("20:40:00", "MapGap", 6), area("20:45:00", "HideoutTwisted", 1),    # 묶음 1의 마지막 판 뒤
               area("21:10:00", "MapB", 2), area("21:20:00", "HideoutTwisted", 1),      # 묶음 2 구간 안
               area("21:40:00", "MapAfter", 7), area("21:45:00", "HideoutTwisted", 1),  # 묶음 2를 닫은 뒤
               area("22:10:00", "MapNow", 8), area("22:15:00", "HideoutTwisted", 1)]
        session(store, log)
        self.assertEqual(sorted((r[0], r[1]) for r in rows(store)),
                         [(1, "MapA"), (1, "MapLost"), (1, "MapZ"), (2, "MapB"), (3, "MapNow")])


class LogReading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "Client.txt")

    def write(self, data, mode="ab"):
        with open(self.path, mode) as f:
            f.write(data)

    def test_follow_reports_offset_of_last_complete_line(self):
        self.write(b"one\ntwo\nthr")
        lines, offset = next(follow(self.path, 0))
        self.assertEqual(lines, ["one", "two"])
        self.assertEqual(offset, 8)
        # 그 위치에서 다시 시작하면 끊겼던 줄을 온전히 읽는다
        self.write(b"ee\n")
        self.assertEqual(next(follow(self.path, offset)), (["three"], 14))

    def test_follow_reads_backlog_in_bounded_chunks(self):
        lines = [f"line {i:04d}".encode() for i in range(200)]     # 줄마다 줄바꿈 포함 10바이트
        self.write(b"\n".join(lines) + b"\npartial")
        reader = follow(self.path, 0, chunk_size=64)
        got, offset = [], 0
        while len(got) < 200:
            chunk, offset = next(reader)
            self.assertLessEqual(len(chunk), 7)                    # 한 번에 chunk_size만큼만
            got += chunk
        self.assertEqual(got, [line.decode() for line in lines])
        self.assertEqual(offset, 200 * 10)                         # 끊긴 마지막 줄은 읽지 않은 것으로

    def test_follow_handles_a_line_longer_than_the_chunk(self):
        long_line = b"x" * 300
        self.write(b"short\n" + long_line + b"\nend\n")
        reader = follow(self.path, 0, chunk_size=64)
        got, offset = [], 0
        while len(got) < 3:
            chunk, offset = next(reader)
            got += chunk
        self.assertEqual(got, ["short", long_line.decode(), "end"])
        self.assertEqual(offset, 6 + 301 + 4)

    def test_start_begins_at_end_of_log(self):
        self.write(b"old line" + bytes([10]))
        self.assertEqual(start_offset(self.path, replay=False), 9)
        self.write(b"more" + bytes([10]))
        self.assertEqual(start_offset(self.path, replay=False), 14)     # 다시 켜도 끝부터(따라잡지 않음)

    def test_start_without_log_file_begins_at_zero(self):
        self.assertEqual(start_offset(self.path, replay=False), 0)

    def test_replay_begins_at_zero(self):
        self.write(b"first" + bytes([10]))
        self.assertEqual(start_offset(self.path, replay=True), 0)


if __name__ == "__main__":
    unittest.main()
