"""시험용 글자 모양: 꺾은선으로 그린 숫자 0~9와 로마 숫자 I, V, X. 게임 글꼴과 무관하다(게임 화면에서 뽑은 것이 아니다).

게임 화면에서 뽑은 기준 모양(assets/marks-53px.json)은 공개 저장소에 없으므로(docs/distribution.md "공개 저장소") 늘 도는
시험은 이것으로 그리고 읽는다. 그 파일이 있는 개발 PC에서는 같은 시험을 그 파일로도 한 번 더 돈다(REAL).
파일의 모양(cell, count, mark, '#' 획, '.' 테두리, ' ' 보지 않음)과 글자가 놓이는 자리는 실제 것과 같게 둔다.
"""
import json
import os
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_PATH = os.path.join(ROOT, "assets", "marks-53px.json")

# 글자마다 꺾은선들. 점은 (x, y), 붓은 2x2픽셀이라 획 상자는 점의 범위보다 1픽셀씩 크다
LINES = {
    "0": [[(3, 0), (6, 5), (3, 10), (0, 5), (3, 0)]],                                   # 마름모
    "1": [[(0, 3), (2, 0), (2, 10)], [(0, 10), (4, 10)]],
    "2": [[(0, 0), (6, 0), (0, 10), (6, 10)]],                                          # Z
    "3": [[(0, 0), (6, 0), (2, 4), (6, 7), (3, 10), (0, 10)]],
    "4": [[(3, 0), (0, 6), (6, 6)], [(4, 3), (4, 10)]],
    "5": [[(6, 0), (0, 0), (0, 4), (6, 4), (6, 10), (0, 10)]],
    "6": [[(4, 0), (0, 5), (0, 10), (6, 10), (6, 5), (0, 5)]],
    "7": [[(0, 3), (0, 0), (6, 0), (3, 5), (3, 10)]],
    "8": [[(0, 0), (6, 0), (0, 10), (6, 10), (0, 0)]],                                  # 모래시계
    "9": [[(6, 5), (0, 5), (0, 0), (6, 0), (6, 5), (2, 10)]],
    "I": [[(0, 0), (0, 9)]],
    "V": [[(0, 0), (3, 9), (6, 0)]],
    "X": [[(0, 0), (6, 9)], [(6, 0), (0, 9)]],
}


def draw(lines):
    """꺾은선 -> 기준 모양의 행들: 획 '#', 획에 닿은 픽셀 '.', 나머지 ' '. 상자는 획보다 사방 1픽셀 크다."""
    ink = set()
    for line in lines:
        for (x0, y0), (x1, y1) in zip(line, line[1:]):
            steps = max(abs(x1 - x0), abs(y1 - y0))
            for i in range(steps + 1):
                x = round(x0 + (x1 - x0) * i / steps)
                y = round(y0 + (y1 - y0) * i / steps)
                ink |= {(x + dx, y + dy) for dx in (0, 1) for dy in (0, 1)}
    w, h = max(x for x, _ in ink) + 1, max(y for _, y in ink) + 1

    def pixel(x, y):
        if (x, y) in ink:
            return "#"
        near = any((x + dx, y + dy) in ink for dx in (-1, 0, 1) for dy in (-1, 0, 1))
        return "." if near else " "
    return ["".join(pixel(x, y) for x in range(-1, w + 1)) for y in range(-1, h + 1)]


def profile():
    """기준 모양 파일과 같은 모양의 dict(칸 53픽셀)."""
    glyphs = {ch: draw(lines) for ch, lines in LINES.items()}
    return {
        "about": ["시험용으로 그린 글자 모양. 게임 화면에서 뽑은 것이 아니다."],
        "cell": 53,
        "count": {"area": [0, 0, 46, 23], "anchor": "left", "anchor_at": [0, 10], "max_glyphs": 4,
                  "glyphs": {ch: glyphs[ch] for ch in "0123456789"}},
        "mark": {"area": [14, 25, 52, 52], "anchor": "right", "anchor_at": [42, 52], "max_glyphs": 5,
                 "glyphs": {ch: glyphs[ch] for ch in "IVX"}},
    }


def letters(p, overlap):
    """profile: 기준 모양, glyphs: 글자 -> 행들, overlap: 이웃한 숫자 상자가 겹치는 픽셀 수."""
    return SimpleNamespace(profile=p, glyphs={**p["count"]["glyphs"], **p["mark"]["glyphs"]}, overlap=overlap)


MADE = letters(profile(), 1)        # 테두리 1픽셀을 같이 쓴다
REAL = None                         # 게임 화면에서 뽑은 것. 이 비공개 파일이 있는 PC에서만
if os.path.isfile(REAL_PATH):
    with open(REAL_PATH, encoding="utf-8") as f:
        REAL = letters(json.load(f), 2)     # 게임에서는 2픽셀 겹친다
NO_REAL = "선택 시험: 게임 화면에서 뽑은 기준 모양(assets/marks-53px.json)이 있을 때만 돈다"


if __name__ == "__main__":          # 눈으로 보기: python tests/made_glyphs.py
    for name, rows in MADE.glyphs.items():
        print(name, *rows, sep="\n")
