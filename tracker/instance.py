"""watch를 한 데이터 폴더에 하나만 켜고, 두 번째로 켜면 켜져 있는 것을 끝낼 수 있게 한다.

창 없는 실행 파일(poe2-tracker.exe, 더블클릭 = watch)에는 콘솔이 없어 Ctrl+C로 끌 수 없다. 오버레이의 [끝내기]는
게임 창이 맨 앞일 때만 보이므로, 게임을 끈 뒤에는 트레이 아이콘(tray.py)에서 끈다. 그 아이콘을 찾지 못해도 프로그램을 한 번 더 켜면(더블클릭)
"이미 켜져 있습니다. [끝내기] [그대로 두기]" 작은 창을 띄운다(docs/overlay.md "끝내기").

- 켜져 있는지: 이름 있는 뮤텍스(Local\\poe2-tracker-watch-<데이터 폴더의 해시>). 데이터 폴더마다 따로라, 시험용
  POE2_TRACKER_DATA로 켠 watch가 사용자의 watch를 건드리지 않는다. 같은 데이터 폴더에 watch 둘이 같이 돌면
  같은 판을 두 번 저장하고 켤 때 상대의 진행 중인 판을 중단으로 바꾸므로, 두 번째는 켜지 않는다.
- 끝내기 부탁: 이름 있는 이벤트(Local\\poe2-tracker-quit-<같은 해시>). 켜져 있는 watch는 스레드 하나가
  WaitForSingleObject(INFINITE)로 막혀 기다린다(주기적으로 확인하지 않는다). 두 번째 프로그램이 [끝내기]를 누르면
  SetEvent 한 번. 끝내는 길은 Ctrl+C와 같다(부르는 쪽이 정한다).
- Local\\ 이름은 로그인 세션마다 따로다. 같은 사용자의 프로그램이면 이 이름으로 끝내기를 부탁할 수 있다(그 사용자는
  어차피 이 프로세스를 끌 수 있다). 게임 프로세스나 게임 창은 보지 않는다.
"""
import ctypes
import hashlib
import os
import threading
from ctypes import wintypes

ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
INFINITE = 0xFFFFFFFF


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateEventW.restype = wintypes.HANDLE
    k.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k.OpenEventW.restype = wintypes.HANDLE
    k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.SetEvent.argtypes = [wintypes.HANDLE]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


def names(data_dir):
    """(뮤텍스 이름, 이벤트 이름). 데이터 폴더 경로(대소문자·구분자 맞춤)의 해시로 짓는다(경로 자체는 이름에 넣지 않음)."""
    key = hashlib.sha256(os.path.normcase(os.path.abspath(data_dir)).encode("utf-8")).hexdigest()[:16]
    return f"Local\\poe2-tracker-watch-{key}", f"Local\\poe2-tracker-quit-{key}"


class Instance:
    """켜져 있는 watch의 표. 프로세스가 끝나면 Windows가 핸들을 닫는다(close는 시험용)."""

    def __init__(self, kernel, mutex, event):
        self.k = kernel
        self.mutex = mutex
        self.event = event
        self.closing = False
        self.thread = None

    def listen(self, on_quit):
        """다른 프로그램이 끝내기를 부탁하면 on_quit()을 기다리는 스레드에서 한 번 부른다."""
        if not self.event:
            return

        def wait():
            self.k.WaitForSingleObject(self.event, INFINITE)    # 막혀서 기다린다
            if not self.closing:
                on_quit()
        self.thread = threading.Thread(target=wait, name="quit-wait", daemon=True)
        self.thread.start()

    def close(self):
        self.closing = True
        if self.event:
            if self.thread is not None:
                self.k.SetEvent(self.event)     # 기다리는 스레드를 깨워 끝낸다(on_quit은 부르지 않음)
                self.thread.join(2)
            self.k.CloseHandle(self.event)
            self.event = None
        if self.mutex:
            self.k.CloseHandle(self.mutex)
            self.mutex = None


def claim(data_dir, kernel=None):
    """이 데이터 폴더의 watch가 이미 켜져 있으면 None. 아니면 Instance(이 프로세스가 켜져 있다는 표).
    뮤텍스를 만들지 못하는 드문 경우에는 막지 않는다(표가 비어 있는 Instance)."""
    k = kernel or _kernel()
    mutex_name, event_name = names(data_dir)
    mutex = k.CreateMutexW(None, False, mutex_name)
    if mutex and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        k.CloseHandle(mutex)
        return None
    event = k.CreateEventW(None, True, False, event_name) if mutex else None
    return Instance(k, mutex, event)


def request_quit(data_dir, kernel=None):
    """켜져 있는 watch에 끝내기를 부탁한다(이벤트를 한 번 켬). 찾지 못하면 False."""
    k = kernel or _kernel()
    h = k.OpenEventW(EVENT_MODIFY_STATE, False, names(data_dir)[1])
    if not h:
        return False
    try:
        return bool(k.SetEvent(h))
    finally:
        k.CloseHandle(h)


def running(data_dir, kernel=None):
    """이 데이터 폴더의 watch가 켜져 있는지(이름 있는 이벤트가 있는지만 본다. 알리지 않는다)."""
    k = kernel or _kernel()
    h = k.OpenEventW(EVENT_MODIFY_STATE, False, names(data_dir)[1])
    if h:
        k.CloseHandle(h)
    return bool(h)


def saved_status(store):
    """두 번째로 켠 프로그램이 보는 기록 상태(DB에서 읽기만). overlay_view.quit_question이 받는 모양.
    맵 안인지는 로그를 따라가는 watch만 알므로, 열린 묶음의 마지막 판이 진행 중(active)이면 맵 안으로 본다."""
    bid = store.open_batch()
    runs = store.batch_runs(bid) if bid else []
    last = runs[-1] if runs else None
    return {"recording": bid is not None, "batch_id": bid, "last_run": last,
            "in_map": bool(last and last["status"] == "active")}


def dialog_lines(status, question):
    """'이미 켜져 있습니다' 창의 글. question: overlay_view.quit_question(끝내면 잃는 것, 없으면 None)."""
    lines = ["poe2-tracker가 이미 켜져 있습니다.",
             "게임 위 오버레이는 게임 창이 맨 앞일 때만 보입니다."]
    if question:
        lines.append(f"기록 중입니다(묶음 {status['batch_id']}). {question}")
    elif status and status.get("recording"):
        lines.append(f"기록 중입니다(묶음 {status['batch_id']}). 끝내도 묶음은 열린 채로 남고, 다시 켜면 이어서 기록합니다.")
    lines.append("켜져 있는 프로그램을 끝낼까요?")
    return lines


def ask(lines):
    """'이미 켜져 있습니다' 작은 창. 'quit' 또는 'keep'. 사용자가 프로그램을 켠 직후라 보통 창으로 띄운다(포커스를 받음).
    Enter·Esc·창 닫기는 [그대로 두기](잘못 두 번 켠 것일 수 있어서)."""
    import tkinter as tk
    from .overlay_view import COLORS as C

    choice = {"value": "keep"}
    root = tk.Tk()
    root.title("poe2-tracker")
    root.configure(bg=C["panel"])
    root.resizable(False, False)
    root.attributes("-topmost", True)
    body = tk.Frame(root, bg=C["panel"], padx=16, pady=12)
    body.pack()
    for i, line in enumerate(lines):
        tk.Label(body, text=line, bg=C["panel"], fg=C["gold" if i == 0 else "text"], justify="left", anchor="w",
                 wraplength=380, bd=0, highlightthickness=0, font=("Malgun Gothic", 10, "bold" if i == 0 else "normal")).pack(fill="x", pady=1)
    row = tk.Frame(body, bg=C["panel"])
    row.pack(fill="x", pady=(10, 0))

    def pick(value):
        choice["value"] = value
        root.destroy()
    keep = tk.Button(row, text="그대로 두기", command=lambda: pick("keep"), bg=C["panel2"], fg=C["text"],
                     activebackground=C["line"], activeforeground=C["gold2"], relief="flat", padx=10)
    keep.pack(side="right")
    tk.Button(row, text="끝내기", command=lambda: pick("quit"), bg=C["panel2"], fg=C["warn"],
              activebackground=C["line"], activeforeground=C["gold2"], relief="flat", padx=10).pack(side="right", padx=(0, 6))
    root.bind("<Escape>", lambda e: pick("keep"))
    root.bind("<Return>", lambda e: pick("keep"))
    root.protocol("WM_DELETE_WINDOW", lambda: pick("keep"))
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    keep.focus_set()
    root.mainloop()
    return choice["value"]
