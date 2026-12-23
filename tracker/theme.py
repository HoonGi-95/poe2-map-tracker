"""보통 창(설정, 보상 칸 정하기)의 모양. 색은 오버레이·통계 화면과 같다(overlay_view.COLORS).

표준 tkinter/ttk만 쓴다. 크기는 96dpi 픽셀로 적고 px()가 화면 배율에 맞춘다(글자는 포인트라 Tk가 맞춘다).
"""
import ctypes
import sys
import tkinter as tk
from tkinter import ttk

from .overlay_view import COLORS as C

FAMILY = "Malgun Gothic"
TITLE, HEAD, BODY, SMALL = (FAMILY, 15, "bold"), (FAMILY, 11, "bold"), (FAMILY, 10), (FAMILY, 9)


def px(widget, n):
    return round(n * float(widget.tk.call("tk", "scaling")) * 72 / 96)


def label(parent, text="", font=BODY, tone="text", **kw):
    return tk.Label(parent, text=text, font=font, fg=C[tone], bg=parent["bg"], anchor="w", justify="left", bd=0,
                    **kw)


def button(parent, text, command, primary=False):
    btn = tk.Button(parent, text=text, command=command, font=BODY, relief="flat", bd=0, cursor="hand2",
                    padx=px(parent, 12), pady=px(parent, 4), highlightthickness=1, disabledforeground=C["text3"])
    set_primary(btn, primary)
    return btn


def set_primary(btn, on):
    """지금 누를 단추를 밝게."""
    bg, fg = (C["primary"], C["primary_text"]) if on else (C["btn"], C["text"])
    btn.configure(bg=bg, fg=fg, activebackground=C["gold2"] if on else C["line"],
                  activeforeground=C["primary_text"] if on else C["gold2"],
                  highlightbackground=bg if on else C["btn_line"], highlightcolor=C["gold2"])


def link(parent, text, command):
    """덜 쓰는 일을 하는 작은 글 단추."""
    return tk.Button(parent, text=text, command=command, font=SMALL + ("underline",), relief="flat", bd=0,
                     cursor="hand2", bg=parent["bg"], fg=C["text2"], activebackground=parent["bg"],
                     activeforeground=C["gold2"], highlightthickness=1, highlightbackground=parent["bg"],
                     highlightcolor=C["gold2"], padx=px(parent, 2), pady=0)


def check(parent, text, variable):
    return tk.Checkbutton(parent, text=text, variable=variable, font=BODY, fg=C["text"], bg=parent["bg"],
                          selectcolor=C["btn"], activebackground=parent["bg"], activeforeground=C["gold2"],
                          anchor="w", justify="left", bd=0, highlightthickness=1, highlightbackground=parent["bg"],
                          highlightcolor=C["gold2"], cursor="hand2")


def entry(parent, variable):
    return tk.Entry(parent, textvariable=variable, font=SMALL, fg=C["text"], bg=C["bg"], insertbackground=C["text"],
                    relief="flat", highlightthickness=1, highlightbackground=C["btn_line"], highlightcolor=C["bronze2"],
                    selectbackground=C["bronze"], selectforeground=C["text"])


def combobox(parent, variable, values):
    """어두운 고르기 상자. 윈도우 기본 모양은 색을 바꿀 수 없어 clam 모양을 쓴다."""
    style = ttk.Style(parent)
    style.theme_use("clam")
    style.configure("Dark.TCombobox", fieldbackground=C["bg"], background=C["btn"], foreground=C["text"],
                    arrowcolor=C["gold"], bordercolor=C["btn_line"], lightcolor=C["btn_line"], darkcolor=C["btn_line"],
                    insertcolor=C["text"], selectbackground=C["bronze"], selectforeground=C["text"],
                    padding=px(parent, 4))
    style.map("Dark.TCombobox", background=[("active", C["line"])], bordercolor=[("focus", C["bronze2"])])
    root = parent.winfo_toplevel()
    for name, value in (("background", C["panel2"]), ("foreground", C["text"]), ("selectBackground", C["bronze"]),
                        ("selectForeground", C["text"]), ("font", BODY)):
        root.option_add(f"*TCombobox*Listbox.{name}", value)
    return ttk.Combobox(parent, textvariable=variable, values=values, style="Dark.TCombobox", font=BODY)


def window(root, title):
    """바탕색과 어두운 제목 줄(Windows 10 2004부터. 안 되면 보통 제목 줄)."""
    root.title(title)
    root.configure(bg=C["bg"])
    if sys.platform != "win32":
        return
    try:
        root.update_idletasks()
        on = ctypes.c_int(1)
        ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(ctypes.c_void_p(int(root.wm_frame(), 16)), 20,
                                                      ctypes.byref(on), ctypes.sizeof(on))
    except (OSError, AttributeError, tk.TclError):
        pass


def middle(text, limit):
    """긴 경로의 가운데를 줄인다(앞의 드라이브와 끝의 파일 이름은 보인다)."""
    if len(text) <= limit:
        return text
    head = limit // 3
    return text[:head] + "…" + text[-(limit - head - 1):]
