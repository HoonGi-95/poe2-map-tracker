"""오버레이의 [보상 칸 정하기]: 누른 그 한 번에 게임 화면을 한 번 복사해, 칸 정하기 창(set-grid)이 읽을 그림으로 둔다.

- 단추를 누를 때만 부른다(타이머·이벤트로 부르지 않고 다시 시도하지 않는다).
- 그림은 데이터 폴더의 한 파일(paths의 grid_shot)에만 두고, 창이 읽자마자 지운다. 밖으로 보내지 않는다.
- watch가 부르므로 인식 모듈(vision, gridfind)을 불러오지 않는다. 칸 찾기는 따로 띄운 창의 프로세스가 한다.
"""
import os

from .png import encode_png


def area(game, bounds):
    """복사할 자리: 게임 창 안쪽 중 화면에 보이는 부분 (x, y, w, h). 게임 창이 없거나 화면 밖이면 None."""
    if game is None:
        return None
    x0, y0 = max(game[0], bounds[0]), max(game[1], bounds[1])
    x1 = min(game[0] + game[2], bounds[0] + bounds[2])
    y1 = min(game[1] + game[3], bounds[1] + bounds[3])
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


def take(rect, guard, grab, path):
    """rect를 한 번 복사해 path에 PNG로 쓴다. guard(rect): 복사하는 동안 오버레이를 숨기는 context manager."""
    with guard(rect):
        rows = grab(*rect)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "wb") as f:
            f.write(encode_png(rect[2], rect[3], rows, level=1))    # 곧 지울 파일이라 빨리 쓰는 쪽
    except BaseException:
        discard(path)
        raise


def discard(path):
    """그림을 지운다. 없으면 아무 일도 없다."""
    try:
        os.remove(path)
    except OSError:
        pass
