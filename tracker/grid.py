"""보상을 읽을 칸의 위치(Grid)와, 캡처 직후에 쓰는 싼 확인.

`watch`가 불러오는 모듈이라 인식 모듈(vision, marks, inventory)을 불러오지 않는다.
"""
from dataclasses import dataclass


@dataclass
class Grid:
    x: float                # 첫 칸의 왼쪽 위(격자선 위치)
    y: float
    pitch: float            # 칸 간격(px). 해상도에 따라 소수일 수 있다
    cols: int               # 읽을 영역의 칸 수. 인벤토리 전체가 아닐 수 있다
    rows: int

    @property
    def cell(self):
        return round(self.pitch)

    def origin(self, col, row):
        return round(self.x + col * self.pitch), round(self.y + row * self.pitch)

    def fits(self, width, height):
        """격자 전체가 width x height 이미지 안에 들어오는지."""
        x0, y0 = self.origin(0, 0)
        x1, y1 = self.origin(self.cols - 1, self.rows - 1)
        return x0 >= 0 and y0 >= 0 and x1 + self.cell <= width and y1 + self.cell <= height


def count_occupied(rows, grid, empty_below=60.0, step=4):
    """아이템이 있어 보이는 칸 수. 칸 안쪽을 step픽셀 간격으로 듬성듬성 본 평균 밝기(r+g+b)로만 센다.
    캡처 직후 빈 화면(아이템 0칸)을 찍었는지 알려 주기 위한 싼 확인이다(인식이 아니다).
    인벤토리를 닫은 채 찍어도 뒤의 게임 화면이 밝으면 칸이 있다고 나온다."""
    height, width = len(rows), len(rows[0]) // 4 if rows else 0
    cell = grid.cell
    pad = cell // 8
    found = 0
    for row in range(grid.rows):
        for col in range(grid.cols):
            x0, y0 = grid.origin(col, row)
            total = n = 0
            for y in range(max(y0 + pad, 0), min(y0 + cell - pad, height), step):
                line = rows[y]
                for x in range(max(x0 + pad, 0), min(x0 + cell - pad, width), step):
                    i = 4 * x
                    total += line[i] + line[i + 1] + line[i + 2]
                    n += 1
            if n and total / n >= empty_below:
                found += 1
    return found
