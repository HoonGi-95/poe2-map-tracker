"""설정 읽기와, 이 PC에서 정한 값 저장.

저장소의 config.json은 모두에게 같은 기본값이다. 사람마다 다른 값(로그 경로,
인벤토리 위치, 들고 다니는 칸, 리그)은 데이터 폴더(paths.data_dir())의 settings.json에 따로 저장하고,
읽을 때 기본값 위에 덮어쓴다. config.json은 고치지 않는다.

root는 프로그램 폴더(config.json이 있는 곳), data는 데이터 폴더다. data를 주지 않으면 paths.data_dir().
"""

import json
import os

from . import paths


def _local_path(data):
    return paths.path("settings", data)


def _read_local(data):
    path = _local_path(data)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _overlay(base, changes):
    """묶음(dict) 값은 안의 항목만 바꾸고, 나머지 값은 통째로 바꾼다."""
    out = dict(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **value}
        else:
            out[key] = value
    return out


# 더 쓰지 않는 설정: (묶음, 이름, 알림). 이 PC의 설정에 있으면 값을 쓰지 않고 시작할 때 한 번 알린다.
# hotkeys.end_batch(묶음 끝 키)는 기록 키 hotkeys.toggle_batch로 바뀌었다. 사용자가 기록 키를 Ctrl+F3으로 정했으므로
# 옛 값을 기록 키로 옮기지 않는다(주 세션 판단 2026-12-09).
RETIRED = [
    ("hotkeys", "end_batch", "옛 설정 hotkeys.end_batch는 더 쓰지 않습니다. 기록 키는 hotkeys.toggle_batch(기본 Ctrl+F3)입니다."),
]


def load(root, data=None):
    with open(os.path.join(root, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    local = _read_local(data)
    notices = []
    for group, name, text in RETIRED:
        part = local.get(group)
        if isinstance(part, dict) and name in part:
            local = dict(local, **{group: {k: v for k, v in part.items() if k != name}})
            notices.append(text)
    cfg = _overlay(cfg, local)
    if notices:
        cfg["_notices"] = notices
    return cfg


def defaults(root):
    """저장소의 기본 설정(이 PC의 설정을 덮지 않은 것). 오버레이의 [기본값으로]에 쓴다."""
    with open(os.path.join(root, "config.json"), encoding="utf-8") as f:
        return json.load(f)


def save(data, changes):
    """changes를 이 PC의 설정 파일(데이터 폴더의 settings.json)에 더한다. 이미 저장된 다른 값은 그대로 둔다."""
    path = _local_path(data)
    saved = _overlay(_read_local(data), changes)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(saved, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def has_local(data=None):
    return os.path.exists(_local_path(data))


def grid_is_set(data=None):
    """이 PC에서 보상을 읽을 칸을 정한 적이 있는지(없으면 config.json의 1920x1080 기본값을 쓴다)."""
    return "inventory_grid" in _read_local(data)


def grid_problem(is_set, game, screen):
    """칸을 정하지 않은 채 캡처하면 안 되는 까닭 또는 None. game: 게임 창의 자리(모르면 None), screen: 기본 칸을 잰 게임
    창의 자리(config의 inventory_grid_screen). 자리가 같으면 기본 칸을 그대로 쓸 수 있다."""
    if is_set or game is None or list(game) == list(screen):
        return None
    return ("보상을 읽을 칸을 아직 정하지 않아 캡처하지 않았습니다. 인벤토리를 연 채 펼친 창의 [더 보기] → "
            "[보상 칸 정하기]를 누르세요. 한 번만 하면 됩니다.")


def find_log(candidates):
    """흔한 설치 위치 중 로그 파일이 실제로 있는 첫 번째. 없으면 None."""
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None
