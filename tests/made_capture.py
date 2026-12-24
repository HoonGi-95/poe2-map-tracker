"""지어낸 데이터 폴더 하나: 그려서 만든 아이콘·시세·글자 모양과, 그것으로 그린 캡처. 게임에서 나온 것은 없다.

캡처를 분석하는 명령을 따로 프로세스로 돌려 보는 시험(test_capture_value.py)과 무게를 재는 데 쓴다. 밖으로 요청하지 않는다.
"""
import json
import os
import random

from tracker import gamedata, marks_files, paths
from tracker.actions import Actions
from tracker.grid import Grid
from tracker.png import write_png
from tracker.store import Store

from made_glyphs import MADE
from test_rewards import Game, table
from test_vision import CELL, ICONS, disc, halves, screen

LEAGUE = "Standard"
ITEMS = {"red": ("a", 0.5), "green": ("b", 0.001), "split": ("c", None)}      # {아이콘: (id, 디바인. None이면 시세 없음)}


class World:
    """root: 비어 있는 데이터 폴더(POE2_TRACKER_DATA로도 준 것). more: 더 만들 아이콘 수(무게를 잴 때)."""

    def __init__(self, root, more=0, glyphs=True, prices=True, data=True):
        self.root = root
        assert os.path.normcase(paths.data_dir()) == os.path.normcase(root), "진짜 데이터 폴더에 쓰지 않는다"
        self.write("settings.json", {"league": LEAGUE})
        self.data = gamedata.GameData(paths.path("gamedata"))
        if data:
            self.make_data(more)
        if glyphs:
            self.learn()
        if prices:
            self.price()
        self.store = Store(paths.path("db"), LEAGUE)
        self.store.start_recording("2026-12-09 00:00:00")
        self.game = Game(self.store)
        self.now = "2026-12-09 21:00:00"
        self.events, self.screen = [], None
        self.actions = Actions(lambda: self.store, Grid(0, 0, CELL, 4, 2), lambda g: (self.screen, g), paths.path("captures"),
                               30.0, lambda k: None, lambda t: None, lambda: self.now)
        self.actions.on_event = self.events.append

    def write(self, name, value):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)

    def make_data(self, more):
        icons = {name: ICONS[name] for name in ITEMS}
        rng = random.Random(7)
        color = lambda: tuple(rng.randrange(40, 240) for _ in range(3))
        for i in range(more):
            icons[f"x{i}"] = disc(color()) if i % 2 else halves(color(), color())
        os.makedirs(self.data.icon_dir, exist_ok=True)
        for name, (w, h, rows) in icons.items():
            write_png(self.data.icon_path(name), w, h, rows)
        self.write("gamedata/items.json", [
            {"id": ITEMS.get(n, (n,))[0], "category": "Currency", "ko": f"지어낸 {n}", "en": n, "icon": n} for n in icons])
        self.write("gamedata/excluded_icons.json", {})
        self.data.build_signatures(CELL, log=lambda *_: None)

    def learn(self):
        self.write(os.path.relpath(marks_files.data_file(CELL), self.root), MADE.profile)

    def price(self):
        self.write(f"gamedata/price_lists/{LEAGUE}_Currency.json",
                   table({i: v for i, v in ITEMS.values() if v is not None}, 200.0))

    def run(self, start, end, name, seed):
        self.game.run(start, end, name, seed)

    def draw(self, cells):
        """cells: {(행, 열): (아이콘 이름, 개수 글자)}. 4x2칸."""
        px = [bytearray(r) for r in screen({at: name for at, (name, _) in cells.items()})]
        for (row, col), (_, count) in cells.items():
            x = col * CELL + 4
            for ch in count:
                glyph = MADE.glyphs[ch]
                for dy, line in enumerate(glyph):
                    for dx, c in enumerate(line):
                        if c in "#.":
                            at = 4 * (x + dx)
                            px[row * CELL + 4 + dy][at:at + 3] = bytes((240, 240, 236) if c == "#" else (0, 0, 0))
                x += len(glyph[0]) - MADE.overlap
        self.screen = [bytes(r) for r in px]

    def capture(self, cells, now=None):
        """화면을 그려 캡처 키를 누른 것처럼 저장한다. captured 이벤트."""
        self.now = now or self.now
        self.draw(cells)
        self.actions.capture()
        return [e for e in self.events if e["type"] == "captured"][-1]
