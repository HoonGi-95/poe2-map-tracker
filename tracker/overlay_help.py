"""처음 켰을 때의 사용법 창을 그린다(overlay.Overlay의 옆 창 안, 내용은 overlay_view.help_popup).

큰 키 표시 두 줄, 시작하는 법 한 줄, 단추. 나머지는 [자세히]를 눌러야 보인다.
"""
import tkinter as tk

from . import overlay_view as view

C = view.COLORS
FAMILY = "Malgun Gothic"


def draw_help(overlay, model):
    """overlay.popup_body를 채운다. 마지막 자식은 단추 줄이다. model.payload: [자세히]를 펼쳤는지."""
    from .overlay import _button, link
    px, body, opened = overlay._px, overlay.popup_body, model.payload
    bg = body["bg"]

    def label(parent, text, size, tone, weight="normal"):
        return tk.Label(parent, text=text, font=(FAMILY, size, weight), fg=C[tone], bg=parent["bg"], anchor="w",
                        justify="left")

    box = tk.Frame(body, bg=bg, padx=px(10), pady=px(8))
    box.pack(fill="x")
    label(box, model.title, 13, model.tone, "bold").pack(fill="x", pady=(0, px(14)))

    rows = tk.Frame(box, bg=bg)
    rows.pack(fill="x")
    for n, (key, when, how) in enumerate(model.keys):
        chip = tk.Label(rows, text=key, font=(FAMILY, 15, "bold"), fg=C["primary_text"], bg=C["primary"],
                        padx=px(12), pady=px(7))
        chip.grid(row=n, column=0, sticky="ew", pady=(0, px(14)))
        words = tk.Frame(rows, bg=bg)
        words.grid(row=n, column=1, sticky="w", padx=(px(14), 0), pady=(0, px(14)))
        label(words, when, 12, "text", "bold").pack(fill="x")
        label(words, how, 10, "note").pack(fill="x", pady=(px(2), 0))

    start = tk.Frame(box, bg=C["panel2"], padx=px(12), pady=px(9))
    start.pack(fill="x")
    label(start, model.lines[0], 10, "gold2").pack(fill="x")

    guide = tk.Frame(box, bg=bg)
    guide.pack(fill="x", pady=(px(12), 0))
    if overlay.s.get("next_step", True):
        label(guide, "다음에 할 일은 화면 위에 보입니다", 9, "text2").pack(side="left")
        link(guide, view.GUIDE_OFF, overlay.stop_guide).pack(side="left", padx=(px(12), 0))
    else:
        label(guide, view.GUIDE_OFF_DONE, 9, "text2").pack(side="left")

    if opened:
        more = tk.Frame(box, bg=bg)
        more.pack(fill="x", pady=(px(12), 0))
        tk.Frame(more, bg=C["btn_line"], height=1).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, px(8)))
        more.columnconfigure(1, weight=1)
        for n, (name, text) in enumerate(model.more, 1):
            label(more, name, 9, "gold").grid(row=n, column=0, sticky="nw", pady=px(3))
            label(more, text, 9, "text").grid(row=n, column=1, sticky="w", padx=(px(14), 0), pady=px(3))

    def toggle():
        model.payload = not opened
        overlay.show_popup(model)

    row = tk.Frame(body, bg=bg, padx=px(10))
    row.pack(fill="x", pady=(px(6), px(8)))
    for n, (text, action) in enumerate(model.buttons):
        btn = _button(row, text, lambda a=action: overlay._popup_button(a))
        btn.configure(font=(FAMILY, 10), padx=px(12), pady=px(4))
        if n == 0:
            overlay._primary(btn, True)
        btn.pack(side="left", padx=(0, px(6)))
    more_btn = _button(row, "자세히 ▴" if opened else "자세히 ▾", toggle, tone="text2")
    more_btn.configure(font=(FAMILY, 10), padx=px(8), pady=px(4))
    more_btn.pack(side="right")
