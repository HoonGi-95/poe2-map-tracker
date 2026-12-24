"""진짜 watch_with_overlay를 가짜 로그·단축키·프로세스로 돌려 캡처 직후 가치를 보이는 연결을 본다(test_overlay_window.py가 따로 띄운다).

게임이 앞에 없으므로 오버레이 창은 투명도 0으로만 만들어진다. 화면·클립보드·네트워크를 쓰지 않는다. 결과는 JSON 한 줄."""
import json
import os
import sys
import time
from unittest import mock

import test_0_datadir  # noqa: F401  (새 버전 확인을 막고, 데이터 폴더가 없으면 임시 폴더를 준다)
from test_capture_value import Pipe
from tracker import __main__ as main
from tracker import capturevalue, menu, overlay, paths, settings, tray

seen, views, pipes, launched, running = [], [], [], [], set()


class Loop:
    def call(self, fn, name=""):
        fn()
        return True

    def stop(self):
        seen.append("loop stopped")


class View(overlay.Overlay):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        views.append(self)


def popen(cmd, **kw):
    pipes.append(Pipe())
    return pipes[-1]


def until(what):
    for _ in range(200):
        if what():
            return
        time.sleep(0.05)
    raise RuntimeError("기다리던 일이 일어나지 않았다")


def on_main(fn):
    """메인 스레드에서 읽는다."""
    got = []
    views[0].bridge.post(lambda: got.append(fn()))
    until(lambda: got)
    return got[0]


def status(**kw):
    return dict({"recording": True, "batch_id": 1, "tablets": 0, "slots": 4, "runs": 1, "in_map": False, "at_home": True,
                 "tablet_names": [], "recorded": 1, "skipped": [], "waystone": None, "masters": [], "master": None,
                 "keys": {"toggle": "Ctrl+F3", "capture": "F3", "register": "F4"}, "since": None, "unconfirmed": 5,
                 "last_run": {"id": 1, "area": "MapA", "started_at": "2026-12-09 20:00:00", "ended_at": "2026-12-09 20:05:00",
                              "status": "completed", "captures": 1, "occupied": 7}}, **kw)


hooks = {}


def start_hotkeys(cfg, *args, on_event, **kw):
    hooks["on_event"] = on_event
    hooks["actions"] = mock.Mock(listeners=[], grid=None)
    return Loop(), hooks["actions"]


def capture(taken_at):
    hooks["on_event"]({"type": "captured", "id": 5, "taken_at": taken_at, "occupied": 7, "added": False, "replaced": False,
                       "ask": True, "key": "F3", "note": None})
    publish(status())


def publish(state):
    for listener in hooks["actions"].listeners:
        listener(state)


VALUE = {"state": "value", "as_of": "2026-12-09 19:00:00", "without": False,
         "run": {"id": 1, "seconds": 300, "divine": 0.82, "chaos": 164, "items": 7, "unknown": 0, "unpriced": 0, "excluded": {}},
         "batch": {"runs": 1, "seconds": 300, "divine": 0.82, "per_hour": 9.84, "unknown": 0, "unpriced": 0, "unanalyzed": 0}}


def play(follower, publish_=None):
    """로그를 읽는 스레드 자리에서 도는 각본."""
    try:
        until(lambda: views and hasattr(views[0], "bridge"))
        view = views[0]
        capture("t1")
        until(lambda: pipes)
        out["pending"] = on_main(lambda: view.capture_question.lines)
        pipes[0].feed(capturevalue.PREFIX + json.dumps(VALUE))
        until(lambda: on_main(lambda: view.value["state"]) == "value")
        out["head"] = on_main(lambda: view.capture_question.head)
        out["title"] = on_main(lambda: view.now_title["text"])
        pipes[0].end()
        capture("t2")
        until(lambda: len(pipes) == 2)
        follower.tracker.in_map = True
        publish(status(in_map=True, unconfirmed=None))
        until(lambda: pipes[1].killed)
        out["in map"] = on_main(lambda: [view.value, view.capture_question])
        # [통계]가 끝날 때 미룬 캡처 한 줄: 은신처에서만
        publish(status(unconfirmed=None))
        for home in (True, False):
            publish(status(unconfirmed=None, at_home=home))
            on_main(lambda: view.commands["stats"]())
            launched[-1].on_line("stats", main.DEFERRED + " 캡처 7장은 숫자를 한 번 알려 주면 계산됩니다.")
            launched[-1].on_end("stats", 0, os.devnull)
            out[f"stats home={home}"] = on_main(lambda: view.popup_model.lines)
        on_main(lambda: view.commands["glyphs"]())
        out["glyphs"] = [launched[-1].name, launched[-1].args]
        capture("t3")
        until(lambda: len(pipes) == 3)
        # [통계]가 도는 동안 쉬고, 끝나면 이어받는다
        on_main(lambda: view.commands["stats"]())
        until(lambda: pipes[2].killed)
        out["during stats"] = [on_main(lambda: view.capture_question.lines), len(pipes)]
        launched[-1].on_end("stats", 0, os.devnull)
        until(lambda: len(pipes) == 4)
        # 띄우지 못하면 쉬는 상태로 남지 않는다
        running.add("broken")
        on_main(lambda: view.commands["stats"]())
        running.clear()
        until(lambda: len(pipes) == 5)
        # 아이템 데이터를 받는 중이면 [통계]와 [숫자 알려 주기]를 거절하고, 도는 계산은 건드리지 않는다
        running.add("update")
        count = len(launched)
        for name in ("stats", "glyphs"):
            on_main(lambda: view.commands[name]())
            out[f"{name} during update"] = on_main(lambda: view.popup_model.lines)
        running.clear()
        out["refused"] = [len(launched) - count, len(pipes), pipes[-1].killed]
    except Exception as err:
        out["error"] = repr(err)
    finally:
        views[0].bridge.post(views[0].root.quit)


class Launched:
    def __init__(self, launcher, name, args):
        self.on_line, self.on_end, self.name, self.args = launcher.on_line, launcher.on_end, name, args


def start(launcher, name, args):
    if "broken" in running:
        raise OSError("없음")
    launched.append(Launched(launcher, name, args))
    return True


class Bridge(overlay.Bridge):
    def __init__(self, root, *args):
        super().__init__(root, *args)
        views[0].bridge = self


out = {}
if __name__ == "__main__":
    os.makedirs(paths.data_dir(), exist_ok=True)
    cfg = settings.load(main.ROOT)
    follower = main.LogFollower(cfg, False)
    follower.tracker = mock.Mock(in_map=False)
    with mock.patch.object(main, "start_hotkeys", start_hotkeys), mock.patch.object(overlay, "Overlay", View), \
            mock.patch.object(overlay, "Bridge", Bridge), mock.patch.object(main.LogFollower, "run", play), \
            mock.patch.object(tray, "Tray", mock.Mock()), mock.patch.object(main.datastate, "missing", lambda *a: None), \
            mock.patch.object(main, "update_result", lambda: None), mock.patch("builtins.print"), \
            mock.patch.object(menu.Launcher, "start", start), \
            mock.patch.object(menu.Launcher, "running", lambda self, name: name in running), \
            mock.patch.object(capturevalue.subprocess, "Popen", popen):
        main.watch_with_overlay(cfg, follower, None, True, None, lambda: False, lambda front: None)
    out["killed at the end"] = pipes[-1].killed
    sys.stdout.buffer.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.flush()
    os._exit(0)
