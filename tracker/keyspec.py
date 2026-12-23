"""단축키를 바꿀 때 받은 키를 글(예: 'Ctrl+F5')로 만들고 쓸 수 있는지 검사한다. 순수 함수다(창 없이 시험한다).

받는 창(overlay.KeyCapture)은 tkinter 키 이벤트의 keysym과 그때 눌려 있던 수정 키만 넘긴다.
"""
from .hotkeys import KEYS, parse_key

MODIFIER_KEYSYMS = {
    "Control_L": "Ctrl", "Control_R": "Ctrl", "Alt_L": "Alt", "Alt_R": "Alt", "Shift_L": "Shift", "Shift_R": "Shift",
}
ORDER = ("Ctrl", "Alt", "Shift")
# tkinter keysym -> hotkeys.KEYS의 이름
KEYSYM_NAMES = {
    "Pause": "pause", "Scroll_Lock": "scrolllock", "Insert": "insert", "Delete": "delete", "Home": "home",
    "End": "end", "Prior": "pageup", "Next": "pagedown", "space": "space",
    **{f"F{n}": f"f{n}" for n in range(1, 25)},
    **{f"KP_{n}": f"num{n}" for n in range(10)},
}
SHOWN = {"pause": "Pause", "scrolllock": "ScrollLock", "insert": "Insert", "delete": "Delete", "home": "Home",
         "end": "End", "pageup": "PageUp", "pagedown": "PageDown", "space": "Space"}


# tkinter(Windows) 키 이벤트의 state 비트
STATE_BITS = {"Shift": 0x0001, "Ctrl": 0x0004, "Alt": 0x20000}


def state_modifiers(state):
    """키 이벤트의 state에서 눌려 있던 수정 키."""
    return {name for name, bit in STATE_BITS.items() if state & bit}


def key_name(keysym):
    """keysym을 KEYS의 이름으로. 단축키로 쓸 수 없는 키(Esc, Enter, 수정 키 등)는 None."""
    if keysym in KEYSYM_NAMES:
        return KEYSYM_NAMES[keysym]
    if len(keysym) == 1 and keysym.isascii() and keysym.isalnum():
        return keysym.lower()
    return None


def shown(name):
    if name.startswith("f") and name[1:].isdigit():
        return name.upper()
    if name.startswith("num"):
        return "Num" + name[3:]
    return SHOWN.get(name, name.upper())


def combo(keysym, modifiers):
    """(키 조합 글, 안내). keysym이 수정 키 자체면 (None, None)(다음 키를 기다림). 쓸 수 없는 키면 (None, 이유)."""
    if keysym in MODIFIER_KEYSYMS:
        return None, None
    if keysym == "Escape":
        return None, "Esc는 단축키로 쓸 수 없습니다(창을 닫으려면 [닫기])."
    name = key_name(keysym)
    if name is None:
        return None, f"{keysym} 키는 단축키로 쓸 수 없습니다. F1~F24, 글자, 숫자 같은 키를 누르세요."
    mods = [m for m in ORDER if m in modifiers]
    return "+".join(mods + [shown(name)]), None


def same(a, b):
    try:
        return parse_key(a) == parse_key(b)
    except ValueError:
        return False


def check(spec, action, current, reserved):
    """spec을 action의 키로 쓸 수 있는지. (괜찮은지, 문구). current: {동작: 지금 키}, reserved: {키: 이유}."""
    try:
        mods, vk = parse_key(spec)
    except ValueError as err:
        return False, str(err)
    if vk not in KEYS.values():
        return False, f"{spec}은(는) 쓸 수 없습니다."
    for key, reason in reserved.items():
        if same(spec, key):
            return False, f"{spec}은(는) {reason}"
    for other, key in current.items():
        if other != action and same(spec, key):
            return False, f"{spec}은(는) 이미 다른 동작({other})에 쓰고 있습니다."
    if not mods and spec.lower() in {"space"} | {chr(c) for c in range(ord("a"), ord("z") + 1)} \
            | {str(n) for n in range(10)}:
        return False, f"{spec} 하나만으로는 채팅이나 게임 입력과 겹칩니다. Ctrl이나 Alt를 함께 누르세요."
    return True, f"{spec}로 바꿀 수 있습니다."
