"""펼친 오버레이의 대가 줄: 설정 atlas_masters의 이름들을 늘 한 줄에 나란히 보이고 지금 것만 강조한다(사용자 결정 2026-12-22).

다른 이름을 한 번 누르면 바로 바뀐다(확인 창 없음). 강조된 것을 다시 누르면 아무 일도 없다(실수로 지워지지 않게).
고른 것은 pick(id)으로 알리기만 하고, 보이는 값은 늘 상태(refresh)에서 온다. 단추는 목록이 바뀔 때만 다시 만든다.
"""
import tkinter as tk

from . import overlay_view as view

C = view.COLORS


class MasterRow:
    """pick(id): 지금 것이 아닌 이름을 눌렀다."""

    def __init__(self, parent, pick):
        self.pick = pick
        self.now = None
        self.frame = tk.Frame(parent, bg=C["panel"])
        from .overlay import BOLD
        self.note = tk.Label(self.frame, text="", font=BOLD, fg=C["warn"], bg=C["panel"], anchor="w")
        self.row = tk.Frame(self.frame, bg=C["panel"], height=1)
        self.row.pack(fill="x")
        self.masters = None
        self.buttons = {}       # {id: 단추}

    def refresh(self, status):
        from .overlay import BUTTON, PRIMARY
        masters = status.get("masters") or []
        if masters != self.masters:
            self._build(masters)
        self.now = status.get("master")
        note = view.master_note(status)
        self.note.configure(text=note or "")
        if note:
            self.note.pack(fill="x", before=self.row)
        else:
            self.note.pack_forget()
        for mid, btn in self.buttons.items():
            on = mid == self.now        # 색만이 아니라 바탕의 밝기로도 다르게
            btn.configure(bg=C["bronze"] if on else C["btn"], fg=C["gold2"] if on else C["note"],
                          font=PRIMARY if on else BUTTON, activebackground=C["bronze"] if on else C["line"],
                          activeforeground=C["gold2"],
                          highlightbackground=C["warn"] if note else C["gold"] if on else C["btn_line"])

    def _build(self, masters):
        from .overlay import _button
        self.masters = [dict(m) for m in masters]
        for btn in self.buttons.values():
            btn.destroy()
        self.buttons = {}
        for col, m in enumerate(masters):
            btn = self.buttons[m["id"]] = _button(self.row, m["name"], lambda mid=m["id"]: self._picked(mid))
            btn.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 2, 0))
            self.row.columnconfigure(col, weight=1, uniform="master")

    def _picked(self, mid):
        if mid != self.now:
            self.pick(mid)
