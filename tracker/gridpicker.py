"""게임 화면 그림 위에서 보상을 읽을 칸을 정하는 창.

인벤토리 위치는 해상도마다 다르고, 늘 들고 다니는 물건을 두는 칸도 사람마다 달라서 읽을 영역을 사용자가 정한다.
1) 창이 뜨면 인벤토리 격자를 스스로 찾아(gridfind) 전체를 초록 선으로 그려 둔다. 맞으면 [저장]만 누른다.
2) 일부만 셀 때는 그 칸들을 끌어서 잡는다. 찾은 격자가 있으면 그 칸에 맞추므로 아이템이 놓인 칸도 잡힌다.
3) 찾지 못했거나 [직접 잡기]를 누르면 끌어 잡은 영역을 vision.fit_grid가 칸 경계선에 맞춘다.
사용자가 [저장]을 눌러야 값이 정해진다.

화면을 캡처하지 않는다. 받은 이미지 파일만 읽는다(오버레이의 [보상 칸 정하기]가 찍은 것이면 읽은 뒤 바로 지운다).
"""

import tkinter as tk

from . import gridfind, theme, vision
from .grid import Grid
from .png import read_png

NOTES = (
    "· 일부만 셀 때는 그 칸들을 끌어서 잡으세요. 늘 들고 다니는 물건을 두는 칸은 빼고 잡습니다(직사각형 하나).\n"
    "· 판을 시작할 때 이 칸들은 비워 두세요. 여기에 있는 것은 모두 그 판의 보상으로 기록됩니다."
)
SEARCHING = "인벤토리 칸을 찾는 중입니다. 몇 초 걸릴 수 있습니다."
FOUND = "인벤토리 {cols}열 x {rows}행을 찾았습니다. 초록 선이 칸과 맞으면 [저장]을 누르세요. 다르면 셀 칸들을 끌어서 잡으세요."
NOT_FOUND = ("인벤토리 칸을 찾지 못했습니다. 셀 칸들을 끌어서 잡아 주세요.\n"
             "인벤토리가 열려 있지 않거나 아이템이 많으면, 인벤토리를 비우고 연 화면으로 다시 하세요.")
CURRENT = " 노란 점선은 지금 설정된 칸입니다."
MANUAL = "셀 칸들을 끌어서 잡아 주세요. 대충 잡아도 칸에 맞춰집니다."
FITTED = "{cols}열 x {rows}행에 맞췄습니다. 칸 수가 잡으려던 것과 같고 초록 선이 칸 경계와 맞으면 [저장]을 누르세요. 다르면 다시 끌어 주세요."
NOT_FITTED = "칸 경계선을 찾지 못했습니다. 다시 끌어 주세요. 잡는 칸들이 거의 비어 있는 화면이어야 합니다."
AROUND = 2      # 찾은 격자를 크게 보일 때 둘레로 더 보일 칸 수


def choose_cells(rows, width, height, lattice, box):
    """끌어 잡은 box의 칸들(Grid) 또는 None. 이미 찾은 격자 lattice가 있고 box가 그 근처면 그 칸에 맞춘다."""
    snapped = lattice and gridfind.snap(lattice, box)
    if snapped and snapped.fits(width, height):
        return snapped
    return vision.fit_grid(rows, width, height, box)


def view_of(grid, width, height, room):
    """창에 보일 그림의 부분과 줄이는 배수 (x, y, w, h, 배수). grid가 있으면 그 둘레만 되도록 줄이지 않고 보인다."""
    x, y, w, h = 0, 0, width, height
    if grid:
        pad = AROUND * grid.pitch
        x, y = max(int(grid.x - pad), 0), max(int(grid.y - pad), 0)
        w = min(int(grid.x + grid.cols * grid.pitch + pad), width) - x
        h = min(int(grid.y + grid.rows * grid.pitch + pad), height) - y
    shrink = 1
    while w / shrink > room[0] or h / shrink > room[1]:
        shrink += 1
    return x, y, w, h, shrink


class GridPicker:
    def __init__(self, root, image_path, current=None, origin=(0, 0), loaded=None):
        """current: 지금 설정된 칸(Grid, 화면 좌표) 또는 None. origin: 그림의 왼쪽 위의 화면 좌표.
        loaded(): 그림을 다 읽은 뒤 한 번 부른다(찍은 그림 지우기). result는 화면 좌표의 Grid."""
        self.root, self.origin = root, origin
        try:
            self.width, self.height, self.pixels = read_png(image_path)
            self.photo = tk.PhotoImage(master=root, file=image_path)
        finally:
            if loaded:
                loaded()
        self.current = current and Grid(current.x - origin[0], current.y - origin[1], current.pitch,
                                        current.cols, current.rows)
        self.lattice = self.grid = self.result = self.start = None
        self.room = root.winfo_screenwidth() * 0.9, root.winfo_screenheight() * 0.7
        self.shrunk = {1: self.photo}

        theme.window(root, "보상 칸 정하기")
        self.message = theme.label(root, SEARCHING, padx=14, pady=8, wraplength=int(self.room[0]))
        self.message.pack(fill="x")
        theme.label(root, NOTES, theme.SMALL, "text2", padx=14).pack(fill="x", pady=(0, 8))
        self.canvas = tk.Canvas(root, highlightthickness=0, cursor="crosshair")
        self.canvas.pack()
        self.show(None)
        buttons = tk.Frame(root, bg=theme.C["bg"])
        buttons.pack(fill="x", padx=14, pady=10)
        self.save_button = theme.button(buttons, "저장", self.save)
        self.can_save(False)
        self.save_button.pack(side="right")
        theme.button(buttons, "취소", root.destroy).pack(side="right", padx=8)
        self.manual_button = theme.button(buttons, "직접 잡기", self.manual)
        self.manual_button.config(state="disabled")
        self.manual_button.pack(side="left")
        self.job = root.after(50, self.search)      # 창을 먼저 보이고 찾는다

    def can_save(self, on):
        """[저장]을 누를 수 있을 때만 밝게."""
        theme.set_primary(self.save_button, on)
        self.save_button.config(state="normal" if on else "disabled")

    def show(self, grid):
        """grid의 둘레(없으면 그림 전체)를 보인다."""
        self.x, self.y, w, h, k = view_of(grid, self.width, self.height, self.room)
        self.shrink = k
        if k not in self.shrunk:
            self.shrunk[k] = self.photo.subsample(k)
        self.canvas.delete("all")
        self.canvas.config(width=w // k, height=h // k)
        self.canvas.create_image(-self.x / k, -self.y / k, image=self.shrunk[k], anchor="nw")

    def search(self):
        """격자를 찾아 전체를 미리 잡아 둔다. 찾지 못하면 지금 설정된 칸을 점선으로만 보인다(저장은 못 한다)."""
        if not self.root.winfo_exists():    # 그 사이 창을 닫았다
            return
        self.root.update_idletasks()
        self.lattice = found = gridfind.find_grid(self.pixels, self.width, self.height)
        for event, handler in (("<ButtonPress-1>", self.press), ("<B1-Motion>", self.drag),
                               ("<ButtonRelease-1>", self.release)):
            self.canvas.bind(event, handler)
        if found:
            self.manual_button.config(state="normal")
            self.show(found)
            self.take(found, FOUND)
            return
        self.message.config(text=NOT_FOUND + self.draw_current())

    def draw_current(self):
        if not self.current or not self.current.fits(self.width, self.height):
            return ""
        self.draw(self.current, "#ffd24a", dash=(4, 4))
        return CURRENT

    def manual(self):
        """찾은 격자를 버리고 그림 전체에서 직접 잡는다(엉뚱한 곳을 찾았을 때)."""
        self.lattice = self.grid = None
        self.manual_button.config(state="disabled")
        self.can_save(False)
        self.show(None)
        self.message.config(text=MANUAL)

    def press(self, event):
        self.start = (event.x, event.y)
        self.canvas.delete("mark")

    def drag(self, event):
        if self.start:
            self.canvas.delete("mark")
            self.canvas.create_rectangle(*self.start, event.x, event.y, outline="#ffd24a", tags="mark")

    def release(self, event):
        if not self.start:
            return
        (ax, ay), self.start = self.start, None
        k = self.shrink
        self.choose((min(ax, event.x) * k + self.x, min(ay, event.y) * k + self.y,
                     max(ax, event.x) * k + self.x, max(ay, event.y) * k + self.y))

    def choose(self, box):
        """끌어 잡은 영역(그림 좌표)을 칸에 맞추고 결과를 그린다."""
        grid = choose_cells(self.pixels, self.width, self.height, self.lattice, box)
        if grid:
            self.take(grid, FITTED)
            return
        self.grid = None
        self.canvas.delete("mark")
        x0, y0, x1, y1 = box
        k = self.shrink
        self.canvas.create_rectangle((x0 - self.x) / k, (y0 - self.y) / k, (x1 - self.x) / k, (y1 - self.y) / k,
                                     outline="#ff6b5d", tags="mark")
        self.message.config(text=NOT_FITTED)
        self.can_save(False)

    def take(self, grid, text):
        self.grid = grid
        self.draw(grid, "#5dff8a")
        self.message.config(text=text.format(cols=grid.cols, rows=grid.rows))
        self.can_save(True)

    def draw(self, g, color, **kw):
        self.canvas.delete("mark")
        k = self.shrink
        left, top = (g.x - self.x) / k, (g.y - self.y) / k
        p = g.pitch / k
        for c in range(g.cols + 1):
            self.canvas.create_line(left + c * p, top, left + c * p, top + g.rows * p, fill=color, tags="mark", **kw)
        for r in range(g.rows + 1):
            self.canvas.create_line(left, top + r * p, left + g.cols * p, top + r * p, fill=color, tags="mark", **kw)

    def save(self):
        g = self.grid
        self.result = Grid(g.x + self.origin[0], g.y + self.origin[1], g.pitch, g.cols, g.rows)
        self.root.destroy()


def pick_grid(image_path, current=None, origin=(0, 0), loaded=None):
    """창을 띄워 보상을 읽을 칸들을 정하게 한다. 저장하면 Grid(화면 좌표), 취소하면 None."""
    root = tk.Tk()
    picker = GridPicker(root, image_path, current, origin, loaded)
    root.attributes("-topmost", True)       # 게임 위로 한 번 올린다. 그 뒤로는 보통 창이다
    root.after(500, lambda: root.attributes("-topmost", False))
    root.mainloop()
    return picker.result
