"""펼친 오버레이 [더 보기] 안의 [정규식]: 종류를 고르고 한 줄을 누르면 그 정규식을 클립보드에 한 번 쓴다(사용자 결정 2026-12-25).

목록(regexes.py)은 펼칠 때 한 번만 읽는다. 지켜보지 않는다. 클립보드를 읽지 않고 게임에 아무것도 보내지 않는다: 붙여 넣기는
사용자가 한다. 줄이 많으면 화면에 들어가는 만큼씩 쪽을 나눈다(보이는 단추만 만든다).
"""
import tkinter as tk

from . import overlay_view as view
from .regexes import KINDS

C = view.COLORS
HINT = "누르면 복사합니다"
COPIED = "복사했습니다 · 검색창에 Ctrl+V"
EMPTY = "통계 창의 [정규식]에서 추가하세요."
MOST, LEAST = 8, 3      # 한 쪽의 줄 수


def rows_that_fit(free, row_height):
    """남은 높이에 들어가는 줄 수(LEAST~MOST)."""
    return max(LEAST, min(MOST, int(free // row_height)))


class RegexBox:
    """read() -> 목록(못 읽으면 예외). copy(글): 클립보드에 한 번 쓰기(못 쓰면 예외). changed(): 크기가 바뀌었다.
    free(상자 높이) -> 화면에서 이 상자가 쓸 수 있는 높이. width: 글의 폭."""

    def __init__(self, parent, read, copy, changed, free, measure, width):
        self.read, self.copy, self.changed, self.free = read, copy, changed, free
        self.measure, self.width = measure, width
        self.frame = tk.Frame(parent, bg=C["panel"])
        self.items, self.error, self.kind, self.page = [], None, None, 0
        self.buttons = []       # 보이는 정규식 단추

    def open(self):
        self.items, self.error, self.page = [], None, 0
        try:
            self.items = self.read()
        except Exception as err:        # 파일이 깨졌거나 읽지 못함: 오버레이는 그대로 돌고 까닭만 보인다
            self.error = str(err)
        kinds = [k for k in KINDS if any(i["kind"] == k for i in self.items)]
        self.kind = self.kind if self.kind in kinds else kinds[0] if kinds else None
        self.draw()

    def close(self):
        """단추를 지운다(접혀 있는 동안 목록을 쥐고 있지 않는다)."""
        self.items = []
        self._clear()

    def _clear(self):
        for child in self.frame.winfo_children():
            child.destroy()
        self.buttons = []

    def _label(self, text, tone="note"):
        from .overlay import FONT
        label = tk.Label(self.frame, text=text, font=FONT, fg=C[tone], bg=C["panel"], anchor="w", justify="left", wraplength=self.width)
        label.pack(fill="x")
        return label

    def draw(self):
        from .overlay import BUTTON, PRIMARY, _button
        self._clear()
        if self.error or not self.items:
            self.said = self._label(self.error or EMPTY, "crit" if self.error else "note")
            return
        row = tk.Frame(self.frame, bg=C["panel"])
        row.pack(fill="x", pady=(0, 3))
        for col, (kind, name) in enumerate(KINDS.items()):
            n, on = sum(i["kind"] == kind for i in self.items), kind == self.kind
            btn = _button(row, f"{name} {n}", lambda k=kind: self.pick(k))
            btn.configure(bg=C["bronze"] if on else C["btn"], fg=C["gold2"] if on else C["note"], font=PRIMARY if on else BUTTON,
                          state="normal" if n else "disabled")
            btn.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 3, 0))
            row.columnconfigure(col, weight=1, uniform="kind")
        self.said = self._label(HINT)
        shown = [i for i in self.items if i["kind"] == self.kind]
        probe = self._item(shown[0])        # 줄 하나의 높이(화면 배율에 따라 다르다)
        probe.update_idletasks()
        height = probe.winfo_reqheight() + 2
        rows = rows_that_fit(self.free(self.frame.winfo_reqheight()) - 2 * height, height)     # 두 줄: 재어 본 것과 쪽 넘기기
        pages = -(-len(shown) // rows)
        self.page = min(self.page, pages - 1)
        probe.destroy()
        self.buttons = [self._item(i) for i in shown[self.page * rows:(self.page + 1) * rows]]
        if pages > 1:
            turn = tk.Frame(self.frame, bg=C["panel"])
            turn.pack(fill="x", pady=(2, 0))
            self.back = _button(turn, "◀", lambda: self.turn(-1))
            self.back.configure(state="normal" if self.page else "disabled")
            self.back.pack(side="left")
            self.next = _button(turn, "▶", lambda: self.turn(1))
            self.next.configure(state="normal" if self.page < pages - 1 else "disabled")
            self.next.pack(side="right")
            tk.Label(turn, text=f"{self.page + 1} / {pages}", fg=C["note"], bg=C["panel"]).pack()

    def _item(self, item):
        from .overlay import _button
        name = item["name"]
        while len(name) > 1 and self.measure(name) > self.width - 20:
            name = name[:-2] + "…"
        btn = _button(self.frame, name, lambda: self.picked(item, btn))
        btn.configure(anchor="w")
        btn.pack(fill="x", pady=(0, 2))
        return btn

    def pick(self, kind):
        self.kind, self.page = kind, 0
        self.draw()
        self.changed()

    def turn(self, step):
        self.page += step
        self.draw()
        self.changed()

    def picked(self, item, btn):
        for b in self.buttons:
            b.configure(fg=C["text"])
        try:
            self.copy(item["text"])
        except Exception as err:        # 다른 프로그램이 클립보드를 쥐고 있음 등. 다시 시도하지 않는다
            self.said.configure(text=f"복사하지 못했습니다. 다시 누르세요. ({err})", fg=C["crit"])
        else:
            self.said.configure(text=COPIED, fg=C["gold2"])
            btn.configure(fg=C["gold2"])     # 어느 것을 복사했는지
        self.changed()
