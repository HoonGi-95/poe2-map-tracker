"""이 PC에 맞는 값을 정하는 창: 로그 파일, 리그, 보상을 읽을 칸, 그 밖의 설정.

받는 사람이 설정 파일을 손으로 고치지 않아도 되게 한다. [저장](처음이면 [시작하기])을 눌러야 값이 바뀐다.
리그 목록은 사용자가 버튼을 누를 때만 한 번 받는다. 화면은 캡처하지 않는다.
보상을 읽을 칸은 게임에서 오버레이의 [보상 칸 정하기]로 정하도록 안내하고, 스크린샷 파일에서 정하는 길은 작게 남긴다.

처음이면 왼쪽 카드 셋에 차례(1 로그 파일, 2 리그, 3 보상을 읽을 칸)를 보이고 나머지는 [그 밖의 설정]으로 접어 둔다.
설정한 적이 있으면 번호 없이 왼쪽에 카드, 오른쪽에 나머지를 모두 보인다. 모양은 theme.py.
"""

import os
import tkinter as tk
from tkinter import filedialog

from . import settings, theme
from .grid import Grid
from .gridpicker import GridPicker
from .theme import C, px


GRID_KEYS = ("x", "y", "pitch", "cols", "rows")
WIDTH = 440         # 카드 안쪽의 폭(96dpi 픽셀)
# GGG 개발자 문서의 "Third-Party Notice"가 정한 문장. 고치거나 번역해 바꾸지 않는다(docs/distribution.md "공개 저장소")
NOTICE = "This product isn't affiliated with or endorsed by Grinding Gear Games in any way."
SIDE = 340          # 오른쪽(그 밖의 설정) 카드 안쪽의 폭
PATH_LETTERS = 52   # 카드에 보일 경로의 글자 수
NEED_BOTH = "로그 파일과 리그를 정해 주세요. 로그 파일은 [찾기]로 고를 수 있습니다."
NO_LOG_FILE = ("그 위치에 로그 파일이 없습니다. 이대로면 판이 기록되지 않습니다. [찾기]로 다시 고르세요.\n"
               "게임을 아직 한 번도 켜지 않아서 없는 것이라면 [{button}]을 한 번 더 누르세요.")
# 기록 중(묶음이 열려 있음)에 리그나 로그 파일을 바꾸면 열린 묶음이 다른 리그·다른 로그와 섞인다
RECORDING = "기록 중(묶음 #{bid})입니다. 리그와 로그 파일은 기록을 끈 뒤에 바꿀 수 있습니다."
LOCKED = ("기록 중(묶음 #{bid})이라 리그와 로그 파일을 바꾸지 않았습니다. 오버레이에서 기록을 끈 뒤 다시 저장하세요.\n"
          "보상을 읽을 칸만 바꾸려면 리그와 로그 파일을 원래대로 두고 저장하세요.")
GRID_NOTE = "인벤토리를 열고, 게임 위 아이콘을 펼쳐\n[더 보기] → [보상 칸 정하기]를 누르세요."
KEYS_NOTE = "키 바꾸기: 게임 위 아이콘을 펼쳐 [더 보기] → [단축키]"
# 캡처 알림 설정: (config의 overlay 항목, 이름, 짧은 설명 또는 ""). 줄을 더하면 카드에 그대로 늘어난다(작은 화면의 한도: test_settings)
REMINDERS = (("capture_banner", "화면 위쪽 알림 띠", "은신처에서, 캡처할 판이 있으면 알려 줍니다"),
             ("next_step", "다음 할 일 안내", "은신처에서 누를 키를 보여 줍니다. 익숙해지면 끄세요"),
             ("icon_capture", "캡처할 판이 있으면 아이콘 반짝임·오른쪽 클릭 캡처", ""),
             ("capture_confirm", "캡처한 뒤 \"저장할까요?\" 묻기", "끄면 바로 저장합니다"),
             ("capture_value", "캡처한 뒤 이번 판의 가치 보이기", ""))
SEND_COPY = "등록 키(F4)가 Ctrl+C를 대신 누르기"
SEND_COPY_NOTE = "끄면 게임에 입력을 보내지 않습니다. 아이템에 직접\nCtrl+C를 누른 뒤 등록 키를 누르세요."
STATS_APP = "통계를 프로그램 창으로 열기"
STATS_APP_NOTE = "끄면 기본 브라우저로 엽니다. 창은 Microsoft Edge로 띄웁니다."
UPDATE_CHECK = "켤 때 새 버전이 있는지 확인"
UPDATE_CHECK_NOTE = "GitHub에 한 번 물어봅니다. 누르기 전에는 받지 않습니다."
UPDATE_FOUND = "새 버전 {version} · 트레이 메뉴에서 받기"
GLYPHS_OPENING = "통계 화면의 [숫자 알려 주기]를 여는 중…"
GLYPHS_FAILED = "통계 화면을 열지 못했습니다. 오버레이의 [통계]를 누른 뒤 [정리할 것]의 숫자 알려 주기로 가세요."


class Card:
    """카드 하나: (번호) 제목, 지금 상태 한 줄, 작은 설명, 오른쪽의 할 일 단추. body에 더 넣을 수 있다."""

    def __init__(self, parent, title, width, number=None):
        p = lambda n: px(parent, n)
        self.frame = tk.Frame(parent, bg=C["panel"], highlightthickness=1, highlightbackground=C["line"],
                              padx=p(14), pady=p(9))
        self.frame.pack(fill="x", pady=(0, p(6)))
        self.frame.columnconfigure(1, weight=1, minsize=p(width) - (p(38) if number else 0))
        if number:
            tk.Label(self.frame, text=str(number), font=theme.HEAD, fg=C["primary_text"], bg=C["bronze2"], width=2,
                     pady=p(2)).grid(row=0, column=0, sticky="nw", padx=(0, p(12)))
        self.body = tk.Frame(self.frame, bg=C["panel"])
        self.body.grid(row=0, column=1, rowspan=2, sticky="nsew")
        self.body.columnconfigure(0, weight=1)
        theme.label(self.body, title, theme.HEAD, "gold").grid(row=0, column=0, sticky="w")
        self.wrap = p(width - (38 if number else 0) - 96)
        self.state = theme.label(self.body, wraplength=self.wrap)
        self.note = theme.label(self.body, font=theme.SMALL, tone="text2", wraplength=self.wrap)
        self.side = tk.Frame(self.body, bg=C["panel"])
        self.side.grid(row=0, column=1, rowspan=3, sticky="ne", padx=(p(8), 0))

    def show(self, state, tone, note=""):
        """tone: good(다 됨), warn(할 일), text(그 밖)."""
        mark = {"good": "✓ ", "warn": "! "}.get(tone, "")
        self.state.configure(text=mark + state, fg=C[tone])
        self.state.grid(row=1, column=0, sticky="w", pady=(px(self.body, 2), 0))
        self.note.configure(text=note)
        if note:
            self.note.grid(row=2, column=0, sticky="w")
        else:
            self.note.grid_remove()


class SetupWindow:
    def __init__(self, root, data_dir, cfg, fetch_leagues, recording=None, glyphs=None, new_version=None):
        """new_version: watch가 찾은 새 버전의 번호 또는 None. data_dir: 데이터 폴더(None이면 paths.data_dir()). recording() -> 이 리그의 열린 묶음 id 또는 None.
        glyphs: (상태 글, 화면 열기) 숫자 알려 주기 줄. 상태 글은 창을 열 때 한 번 정한 것, 화면 열기()는 단추를 누를 때
        따로 스레드에서 부르고 열었으면 True(편집 서버를 띄우고 통계 화면의 [숫자 알려 주기]를 연다). None이면 줄을 두지 않는다."""
        self.root, self.cfg, self.fetch_leagues = root, cfg, fetch_leagues
        self.recording = recording or (lambda: None)
        self.glyphs = glyphs
        self.saved = None               # 저장을 누르면 바뀐 값들
        grid = cfg["inventory_grid"]
        self.grid_values = {k: grid[k] for k in GRID_KEYS}
        self.grid_changed = False
        self.grid_known = settings.grid_is_set(data_dir)    # 이 PC에서 정한 적이 있는지

        self.first_time = not settings.has_local(data_dir)
        self.button_name = "시작하기" if self.first_time else "저장"
        self.warned_path = None     # 파일이 없다고 이미 알린 경로
        self.leagues_loaded = False
        self.league_checked = not self.first_time   # 처음에는 기본 리그가 채워져 있을 뿐이라 확인하라고 보인다
        theme.window(root, "poe2-tracker 처음 설정" if self.first_time else "poe2-tracker 설정")
        p = lambda n: px(root, n)
        body = tk.Frame(root, bg=C["bg"], padx=p(18), pady=p(14))
        body.pack(fill="both", expand=True)
        theme.label(body, "세 가지만 정하면 됩니다" if self.first_time else "설정", theme.TITLE).pack(
            fill="x", pady=(0, p(10)))
        columns = tk.Frame(body, bg=C["bg"])
        columns.pack(fill="both", expand=True)
        left = tk.Frame(columns, bg=C["bg"])
        left.pack(side="left", anchor="n")
        self.side = tk.Frame(columns, bg=C["bg"])       # 그 밖의 설정

        self._build_log(left)
        self._build_league(left)
        self._build_grid(left)
        self.glyphs_card = None
        self._build_glyphs(left)
        self._build_reminders(self.side)
        self._build_keys(self.side)
        self._build_stats_and_update(self.side, new_version)

        # 알림: 할 일이 있을 때만 단추 위에 보인다
        self.message = theme.label(body, tone="text", font=theme.BODY, padx=p(12), pady=p(7))
        self.message.configure(bg=C["panel2"], highlightthickness=1, highlightbackground=C["line"])
        self.notice = theme.label(body, NOTICE, (theme.FAMILY, 8), "text2")
        self.notice.pack(fill="x", side="bottom", pady=(p(8), 0))
        self.footer = tk.Frame(body, bg=C["bg"])
        self.footer.pack(fill="x", side="bottom", pady=(p(6), 0))
        self.save_button = theme.button(self.footer, self.button_name, self.save)
        self.save_button.configure(padx=p(22), pady=p(6))
        self.save_button.pack(side="right")
        cancel = theme.button(self.footer, "나중에" if self.first_time else "취소", root.destroy)
        cancel.configure(pady=p(6))
        cancel.pack(side="right", padx=p(8))
        self.more_button = None
        if self.first_time:
            self.more_button = theme.link(self.footer, "", self.toggle_more)
            self.more_button.pack(side="left")
        self.more = self.first_time
        self.toggle_more()              # 처음이면 접고, 아니면 펼친 채로

        traces = [(self.log_path, self.log_path.trace_add("write", lambda *a: self.refresh())),
                  (self.league, self.league.trace_add("write", lambda *a: self.league_chosen()))]

        def untrace(event):     # 값의 콜백이 창을 붙잡고 있으면 닫은 뒤에도 Tk 객체가 남는다
            if event.widget is root:
                while traces:
                    var, name = traces.pop()
                    var.trace_remove("write", name)
        root.bind("<Destroy>", untrace)
        self.refresh()
        bid = self.recording()
        if bid:
            self.say(RECORDING.format(bid=bid))

    # ---- 카드

    def _build_log(self, parent):
        # 처음 설정할 때는 흔한 설치 위치에서 찾아 보고, 못 찾으면 비워 둔다.
        # 없는 경로를 채워 두면 그대로 저장되어 판이 기록되지 않는다.
        cfg = self.cfg
        start = settings.find_log(cfg["log_path_candidates"]) or "" if self.first_time else cfg["log_path"]
        self.log_path = tk.StringVar(self.root, value=start)
        card = self.log_card = self.card(parent, "게임 로그 파일", 1)
        self.log_button = theme.button(card.side, "찾기", self.browse_log)
        self.log_button.pack(anchor="e")
        theme.link(card.side, "직접 입력", self.toggle_path).pack(anchor="e", pady=(px(parent, 3), 0))
        self.path_entry = theme.entry(card.body, self.log_path)

    def _build_league(self, parent):
        cfg = self.cfg
        card = self.league_card = self.card(parent, "리그", 2)
        self.league = tk.StringVar(self.root, value=cfg["league"])
        self.league_box = theme.combobox(card.body, self.league, [cfg["league"]])
        self.league_box.grid(row=3, column=0, sticky="ew", pady=(px(parent, 5), 0))
        self.league_box.bind("<<ComboboxSelected>>", lambda e: self.league_chosen())
        self.league_button = theme.button(card.side, "목록 받기", self.load_leagues)
        self.league_button.pack(anchor="e")

    def _build_grid(self, parent):
        card = self.grid_card = self.card(parent, "보상을 읽을 칸", 3)
        theme.link(card.side, "파일에서…", self.pick_grid).pack(anchor="e")

    def _build_glyphs(self, parent):
        # 숫자를 읽을 기준 모양은 이 PC의 캡처로 통계 화면에서 만든다(docs/recognition.md "기준 모양 만들기")
        if not self.glyphs:
            return
        card = self.glyphs_card = Card(parent, "숫자 알려 주기", WIDTH)
        self.glyphs_label = card.note
        card.note.configure(text=self.glyphs[0])
        card.note.grid(row=2, column=0, sticky="w", pady=(px(parent, 2), 0))
        self.glyphs_button = theme.button(card.side, "알려 주기…", self.open_glyphs)
        self.glyphs_button.pack(anchor="e")

    def _build_reminders(self, parent):
        overlay = self.cfg.get("overlay", {})
        card = Card(parent, "캡처 알림", SIDE)
        self.reminders = {}
        for n, (key, name, note) in enumerate(REMINDERS):
            self.reminders[key] = tk.BooleanVar(self.root, value=bool(overlay.get(key, True)))
            self.option(card, 3 + 2 * n, name, note, self.reminders[key])

    def _build_keys(self, parent):
        card = Card(parent, "단축키", SIDE)
        self.send_copy = tk.BooleanVar(self.root, value=bool(self.cfg.get("register_sends_copy", True)))
        self.option(card, 3, SEND_COPY, SEND_COPY_NOTE, self.send_copy)
        theme.label(card.body, KEYS_NOTE, theme.SMALL, "text2").grid(row=5, column=0, columnspan=2, sticky="w",
                                                                    pady=(px(parent, 4), 0))

    def _build_stats_and_update(self, parent, new_version):
        # 한 카드에 둔다: 나누면 작은 화면(1366x768)에서 아래쪽 단추가 잘린다. 새 버전은 줄을 늘리지 않게 제목 옆에 적는다
        card = Card(parent, "통계와 업데이트", SIDE)
        if new_version:
            theme.label(card.side, UPDATE_FOUND.format(version=new_version), theme.SMALL, "text").pack(
                anchor="e", pady=(px(parent, 3), 0))
        self.stats_app = tk.BooleanVar(self.root, value=self.cfg.get("stats_window") != "browser")
        self.option(card, 3, STATS_APP, STATS_APP_NOTE, self.stats_app)
        self.update_check = tk.BooleanVar(self.root, value=bool(self.cfg.get("update_check", True)))
        self.option(card, 5, UPDATE_CHECK, UPDATE_CHECK_NOTE, self.update_check)

    def card(self, parent, title, number):
        return Card(parent, title, WIDTH, number if self.first_time else None)

    @staticmethod
    def option(card, row, name, note, variable):
        p = lambda n: px(card.body, n)
        theme.check(card.body, name, variable).grid(row=row, column=0, columnspan=2, sticky="w", pady=(p(3), 0))
        if note:
            theme.label(card.body, note, theme.SMALL, "text2").grid(row=row + 1, column=0, columnspan=2, sticky="w",
                                                                   padx=(p(22), 0))

    # ---- 보이기

    def refresh(self):
        """카드의 상태 줄과 [시작하기]의 밝기."""
        path, league = self.log_path.get().strip(), self.league.get().strip()
        here = bool(path) and os.path.isfile(path)
        short = theme.middle(path, PATH_LETTERS)
        if here:
            self.log_card.show("찾았습니다", "good", short)
        elif path:
            self.log_card.show("그 위치에 파일이 없습니다", "warn", short)
        else:
            self.log_card.show("찾지 못했습니다", "warn", "게임 폴더의 logs 안에 있는 로그 파일을 골라 주세요")
        theme.set_primary(self.log_button, not here)
        if not league:
            self.league_card.show("아직 정하지 않음", "warn")
        elif self.league_checked:
            self.league_card.show(league, "good")
        else:
            self.league_card.show("플레이하는 리그가 맞나요?", "warn", "다르면 [목록 받기]를 누르고 고르세요")
        theme.set_primary(self.league_button, here and not self.league_checked and not self.leagues_loaded)
        self.show_grid()
        theme.set_primary(self.save_button, not self.first_time or (here and bool(league)))

    def show_grid(self):
        g = self.grid_values
        if self.grid_known or self.grid_changed:
            self.grid_card.show(f"{g['cols']}열 x {g['rows']}행", "good",
                                f"첫 칸 ({g['x']}, {g['y']}) · 칸 간격 {g['pitch']}px")
        else:
            self.grid_card.show("시작한 뒤 게임에서 정합니다" if self.first_time else "아직 정하지 않음 · 기본값을 씁니다",
                                "text" if self.first_time else "warn", GRID_NOTE)

    def say(self, text, tone="text"):
        """단추 위의 알림 한 칸. tone: text(안내), warn(할 일), crit(실패), good."""
        self.message.configure(text=text, fg=C[tone], highlightbackground=C["line" if tone == "text" else tone])
        self.wrap_message()
        self.message.pack(fill="x", after=self.footer, pady=(px(self.root, 4), 0), side="bottom")

    def toggle_more(self):
        self.more = not self.more
        if self.more:
            self.side.pack(side="left", anchor="n", padx=(px(self.root, 12), 0))
        else:
            self.side.pack_forget()
        if self.glyphs_card:            # 왼쪽 카드 셋 아래. 오른쪽에 두면 다 펼친 창이 작은 화면을 넘는다
            if self.more:
                self.glyphs_card.frame.pack(fill="x", pady=(0, px(self.root, 6)))
            else:
                self.glyphs_card.frame.pack_forget()
        self.wrap_message()
        if self.more_button:
            self.more_button.configure(text="그 밖의 설정 접기" if self.more else "그 밖의 설정 보기")

    def wrap_message(self):
        """알림의 폭을 카드에 맞춘다(알림이 창을 넓히지 않게)."""
        self.message.configure(wraplength=px(self.root, WIDTH + (SIDE + 40 if self.more else 0)))

    def toggle_path(self):
        """경로를 직접 적는 칸. 평소에는 줄인 경로만 보인다."""
        if self.path_entry.winfo_manager():
            self.path_entry.grid_remove()
        else:
            self.path_entry.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(px(self.root, 6), 0), ipady=3)
            self.path_entry.icursor("end")
            self.path_entry.xview_moveto(1)

    def league_chosen(self):
        self.league_checked = True
        self.refresh()

    # ---- 단추

    def browse_log(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="게임 로그 파일", filetypes=[("로그 파일", "*.txt"), ("모든 파일", "*.*")]
        )
        if path:
            self.log_path.set(path)

    def load_leagues(self):
        """버튼을 누를 때마다 한 번만 요청한다."""
        try:
            leagues = self.fetch_leagues()
        except Exception as err:    # 네트워크 오류, 4xx 등: 다시 시도하지 않고 알린다
            self.say(f"리그 목록을 받지 못했습니다: {err}\n리그 칸에 이름을 직접 적어도 됩니다.", "crit")
            return
        self.league_box.config(values=leagues)
        self.leagues_loaded = True
        self.refresh()
        self.say(f"리그 {len(leagues)}개를 받았습니다. 실제로 플레이하는 리그를 고르세요.")

    def pick_grid(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="인벤토리를 연 화면의 스크린샷 (칸이 거의 빈 상태)", filetypes=[("PNG 이미지", "*.png")]
        )
        if not path:
            return
        window = tk.Toplevel(self.root)
        picker = GridPicker(window, path, Grid(**self.grid_values))
        window.grab_set()
        self.root.wait_window(window)
        if picker.result:
            self.set_grid(picker.result)

    def set_grid(self, grid):
        self.grid_values = {k: getattr(grid, k) for k in GRID_KEYS}
        self.grid_changed = True
        self.show_grid()

    def open_glyphs(self):
        """통계 화면의 [숫자 알려 주기]를 연다. 편집 서버가 뜰 때까지 몇 초 걸리므로 따로 스레드에서(창이 멈추지 않게)."""
        import threading
        self.glyphs_button.config(state="disabled")
        self.say(GLYPHS_OPENING)
        box = {}

        def run():
            try:
                box["ok"] = bool(self.glyphs[1]())
            except Exception:       # 띄우지 못함: 알리고 끝(다시 누를 수 있다)
                box["ok"] = False

        worker = threading.Thread(target=run, daemon=True, name="open-glyphs")
        worker.start()

        def poll():     # 끝났는지는 Tk 스레드에서 본다(작업 스레드는 창을 건드리지 않는다)
            if worker.is_alive():
                try:
                    self.root.after(200, poll)
                except tk.TclError:
                    pass
                return
            self.glyphs_opened(box.get("ok", False))

        self.root.after(200, poll)

    def glyphs_opened(self, ok):
        try:
            self.glyphs_button.config(state="normal")
            self.say(*(("통계 화면의 [숫자 알려 주기]를 열었습니다.", "good") if ok else (GLYPHS_FAILED, "crit")))
        except tk.TclError:     # 그 사이 창을 닫았다
            pass

    def changes(self):
        changes = {"log_path": self.log_path.get().strip(), "league": self.league.get().strip()}
        overlay = self.cfg.get("overlay", {})
        reminders = {key: var.get() for key, var in self.reminders.items() if var.get() != bool(overlay.get(key, True))}
        if reminders:
            changes["overlay"] = reminders
        if self.grid_changed:
            changes["inventory_grid"] = dict(self.grid_values)
        if self.send_copy.get() != bool(self.cfg.get("register_sends_copy", True)):
            changes["register_sends_copy"] = self.send_copy.get()
        if self.stats_app.get() != (self.cfg.get("stats_window") != "browser"):
            changes["stats_window"] = "app" if self.stats_app.get() else "browser"
        if self.update_check.get() != bool(self.cfg.get("update_check", True)):
            changes["update_check"] = self.update_check.get()
        return changes

    def save(self):
        changes = self.changes()
        if not changes["log_path"] or not changes["league"]:
            self.say(NEED_BOTH, "warn")
            return
        if changes["log_path"] != self.cfg["log_path"] or changes["league"] != self.cfg["league"]:
            bid = self.recording()      # 저장을 누른 때의 기록 상태(창을 연 뒤 기록을 켜고 끌 수 있다)
            if bid:
                self.say(LOCKED.format(bid=bid), "warn")
                return
        # 로그 파일이 없으면 판이 기록되지 않는다. 한 번 알리고, 같은 경로로 다시 누르면 저장한다
        # (게임을 아직 한 번도 켜지 않아 파일이 없는 경우가 있다).
        if not os.path.isfile(changes["log_path"]) and self.warned_path != changes["log_path"]:
            self.warned_path = changes["log_path"]
            self.say(NO_LOG_FILE.format(button=self.button_name), "warn")
            return
        self.saved = changes
        self.root.destroy()


def open_setup(data_dir, cfg, fetch_leagues, recording=None, glyphs=None, new_version=None):
    """설정 창을 띄운다. 저장하면 바뀐 값들, 취소하면 None."""
    from .capture import use_physical_pixels
    use_physical_pixels()       # 화면 배율이 100%가 아니어도 글자가 흐리지 않게(화면은 읽지 않는다)
    root = tk.Tk()
    root.withdraw()
    window = SetupWindow(root, data_dir, cfg, fetch_leagues, recording, glyphs, new_version)
    root.update_idletasks()
    x = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
    y = (root.winfo_screenheight() - root.winfo_reqheight()) // 3
    root.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    root.resizable(False, False)
    root.deiconify()
    root.mainloop()
    return window.saved
