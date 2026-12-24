"""오버레이에 보일 내용을 만든다. tkinter와 떼어 둔 순수 함수다(시험하기 쉽게).

입력은 Actions.status()와 Actions.on_event의 dict다. 화면·클립보드를 읽지 않고, 로그 이벤트로 바뀐 기록 상태만 본다.
"""
import re
from dataclasses import dataclass, field

# 웹 통계 화면(web/style.css)과 같은 색. 게임 자산은 쓰지 않는다
COLORS = {
    "bg": "#0b0a08", "panel": "#15120e", "panel2": "#1d1913", "line": "#2e271d",
    "bronze": "#5e4a2e", "bronze2": "#8a6d40", "gold": "#c9a45c", "gold2": "#e2c27f",
    "text": "#e3dccd", "text2": "#a69d8b", "text3": "#7d7465",
    "good": "#6fb35a", "warn": "#e0a83a", "crit": "#d8584a", "off": "#6b6458",
    "btn": "#2a2217", "btn_line": "#3a2f1f", "primary": "#d9b25f", "primary_text": "#1a1408",
    "note": "#cdbf9f",
}

# 가운데 상자의 종류: 지금 할 일(주황), 살펴볼 것(주황, 할 일은 아니라 아이콘 테두리는 그대로), 다 됨(초록), 그 밖
NOW, CHECK, OK, IDLE = "now", "check", "ok", "idle"
BOX = {NOW: ("#3a2a10", "#e8a33a"), CHECK: ("#3a2a10", "#e8a33a"), OK: ("#1c2a1c", "#7fc77f"), IDLE: ("#221c14", "#6b5a36")}     # (바탕, 왼쪽 띠)
MOD_WIDTH = 40      # 옵션 한 줄의 최대 글자 수


def clock(ts):
    """'2026-12-09 20:05:11' -> '20:05'."""
    return ts[11:16] if ts and len(ts) >= 16 else (ts or "")


def short(text, width=MOD_WIDTH):
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[:width - 1] + "…"


def tablet_name(item):
    return item.get("base") or item.get("name") or "서판"


def tablet_title(item):
    """'환영 서판 · 희귀 · 잔여 9회'."""
    parts = [tablet_name(item)]
    if item.get("rarity_text"):
        parts.append(item["rarity_text"])
    if item.get("uses") is not None:
        parts.append(f"잔여 {item['uses']}회")
    return " · ".join(parts)


def waystone_title(item):
    """'경로석 15등급 · 희귀'."""
    head = "경로석" + (f" {item['tier']}등급" if item.get("tier") is not None else "")
    return " · ".join([head] + ([item["rarity_text"]] if item.get("rarity_text") else []))


def waystone_numbers(item):
    """'희귀도 +13%  무리 +13%  ...' (게임 텍스트에 있는 요약 수치만)."""
    return "  ".join(f"{name} {text}" for name, _, text in item.get("summary") or [])


def mod_lines(item, limit=6):
    lines = [short(m.get("text", "")) for m in item.get("mods") or [] if m.get("text")]
    if len(lines) > limit:
        lines = lines[:limit - 1] + [f"외 {len(lines) - limit + 1}줄"]
    return lines


@dataclass
class Popup:
    """오버레이 옆에 잠깐 띄우는 창의 내용. buttons: [(글, 할 일 이름)]. seconds: None이면 닫을 때까지."""
    kind: str
    title: str
    lines: list = field(default_factory=list)
    buttons: list = field(default_factory=list)
    seconds: float = None
    tone: str = "gold"
    payload: dict = None
    small: str = None       # 단추 아래의 작은 글
    keys: list = field(default_factory=list)    # 사용법: [(키, 언제, 무엇에 대고)]. 큰 키 표시로 그린다
    more: list = field(default_factory=list)    # 사용법: [자세히]를 누르면 보이는 [(이름, 짧은 설명)]
    head: str = ""          # 제목 아래의 굵은 줄(이번 판의 값)
    extra: list = field(default_factory=list)   # 눌러도 창을 답한 것으로 치지 않는 단추(숫자 알려 주기)


def registration_popup(event, seconds):
    """F4로 등록한 것의 요약과 [취소]."""
    item = event["item"]
    if event["kind"] == "tablet":
        title = tablet_title(item)
        lines = mod_lines(item)
        full = event["count"] >= event["slots"]
        note = f"서판 {event['count']}장 등록 완료" if full else f"서판 {event['count']}/{event['slots']} 등록됨"
    else:
        title = waystone_title(item)
        numbers = waystone_numbers(item)
        lines = ([numbers] if numbers else []) + mod_lines(item)
        note = "다음 판에 붙음" + (" (기다리던 경로석을 바꿈)" if event.get("replaced") else "")
    if event.get("note"):       # 이 누름으로 묶음을 시작하거나 바꿈
        lines.append(event["note"])
    return Popup("registered", title, lines + [note], [("취소", "cancel")], seconds, "gold", event["undo"])


MORE_LEFT = "다시 들어갔다 온 뒤 추가로 가져온 것이 있으면 캡처되지 않았습니다."


def ask_popup(event):
    """등록 키가 묻는 것(actions._ask). 정한 시간 안에 등록 키를 한 번 더 눌러도 [예]와 같다."""
    key, kind = event.get("key", "등록 키"), event["kind"]
    yes, no = ("예", "yes"), ("아니오", "no")
    if kind == "start":
        title = "새 묶음을 시작할까요?"
        lines = [f"[{key}]를 한 번 더 누르면 시작하고, 마우스를 올린 아이템을 등록합니다."]
        if event.get("in_map"):
            lines.append("맵 안이라 지금 판은 기록하지 않고 다음 판부터 기록합니다.")
        yes = ("묶음만 시작", "yes")
    elif kind == "switch":
        title = f"지금 묶음({event['batch']})을 끝내고 새 묶음을 시작할까요?"
        lines = [tablet_title(event["item"]), f"[{key}]를 한 번 더 누르면 이 서판을 새 묶음에 등록합니다."]
        if event.get("uncaptured"):
            lines.append("마지막 판을 아직 캡처하지 않았습니다. 지금 바꾸면 그 판은 통계에서 빠집니다.")
        elif event.get("more"):
            lines.append(MORE_LEFT)
    else:
        title = "같은 서판이 이미 있습니다. 한 장 더 등록할까요?"
        lines = [tablet_title(event["item"]), f"{key}를 한 번 더 눌러도 됩니다."]
    return Popup("ask", title, lines, [yes, no], event["seconds"], "warn")


def master_popup(masters):
    """묶음을 열었는데 대가를 정하지 않았을 때(사용자 결정 2026-12-22). 고르거나 맵에 들어갈 때까지 떠 있는다."""
    return Popup("master", "대가를 골라 주세요", ["고른 대가가 판마다 함께 기록됩니다. 고르지 않으면 모름으로 남습니다."],
                 [(m["name"], "master:" + m["id"]) for m in masters] + [("나중에", "close")], None, "warn")


def message_popup(text, seconds, tone="warn", title=None):
    return Popup("message", title or ("알림" if tone != "crit" else "실패"), [text], [], seconds, tone)


def guide_popup(text, seconds):
    """하지 않은 까닭(맵 안, 복사된 것 없음, 서판이 다 참 등). 오류가 아니므로 붉게 보이지 않는다."""
    return message_popup(text, seconds, "gold", "안내")


def ended_popup(event, seconds):
    """기록을 끝냈다(Ctrl+F3, [기록 끝])."""
    lines = [f"묶음 {event['batch']} 끝 · 판 {event['runs']}개"]
    if event.get("skipped"):
        lines.append(f"캡처가 없는 판 {event['skipped']}개는 통계에서 뺐습니다.")
    if event.get("more"):
        lines.append(MORE_LEFT)
    return Popup("message", "기록 끝", lines, [], seconds, "gold")


# 오버레이의 알림 줄에 넣지 않는 줄(단축키 진단, 상태 알림 오류, 보내는 데 걸린 시간): 콘솔과 watch.log에만 남는다
DIAGNOSTIC = re.compile(r"^\[(단축키|상태 알림 오류)\]|Ctrl\+C를 한 번 보냈습니다")
CONSOLE_ONLY = re.compile(r"(?<=남아 있습니다\.) \(지역 ID [^)]*\)$|\(또는 python -m [^)]*\)|(?<=^\[캡처\]) #\d+")     # 줄 안의 명령어와 캡처 번호(DB)


def user_notice(text):
    """Actions의 로그 한 줄을 오버레이의 알림 줄에 보일 글로. 개발자가 보는 줄이면 None."""
    if DIAGNOSTIC.search(text):
        return None
    return CONSOLE_ONLY.sub("", text)


def capture_due(status):
    """캡처해야 할 판이 있는지(알림 띠와 아이콘 반짝임의 조건): 기록 중, 마지막 판이 끝나 맵 밖에 있음, 이번 귀환에서 아직
    캡처하지 않음. 캡처한 뒤 같은 맵에 다시 들어갔다 나오면 새로 얻은 것이 있으므로 다시 True다. 이번에 켜기 전에 끝난
    판은 캡처를 붙일 수 없으므로(Store.capture_target의 since) False."""
    last = status.get("last_run")
    if not status["recording"] or status["in_map"] or not last or last["status"] != "completed":
        return False
    ended = last.get("ended_at")
    if status.get("since") and (ended or "") < status["since"]:
        return False
    return not last["captures"] or last.get("captured_end", ended) != ended


def at_home(status):
    """지금 은신처에 있는지. 모르면(켠 뒤 지역을 아직 모름) False: 위쪽 띠는 은신처에서만 보인다."""
    return bool(status and status.get("at_home"))


def capture_empty(status):
    """이번 귀환의 마지막 캡처에 아이템이 보이지 않았는지(인벤토리를 닫은 채 찍음). 다시 캡처하면 덮어쓴다."""
    last = status.get("last_run")
    return bool(status["recording"] and not status["in_map"] and last and last["status"] == "completed"
                and last["captures"] and last.get("occupied") == 0 and not capture_due(status))


def banner_lines(status, icon_capture, empty=False):
    """알림 띠의 (큰 글, 작은 글 또는 None). empty: 방금 한 캡처에 아이템이 보이지 않아 다시 캡처하기를 기다린다."""
    key = status["keys"]["capture"]
    click = "또는 반짝이는 아이콘 오른쪽 클릭" if icon_capture else None
    if empty:
        return f"아이템이 안 보임 · 다시 캡처 [{key}]", "\n".join(filter(None, ("인벤토리를 연 채로", click)))
    if status["last_run"]["captures"]:      # 캡처한 판에 다시 들어갔다 나옴: 앞 캡처의 것이 남아 있으면 두 번 세게 된다
        return (f"추가로 가져온 것이 있으면 캡처 · [{key}]",
                "\n".join(filter(None, ("먼저 캡처한 것은 보관함에 넣은 뒤", click))))
    if status["last_run"].get("died"):
        return f"사망한 판 · 주운 것이 있으면 캡처 [{key}]", click
    return f"보상 캡처 · 인벤토리를 열고 [{key}]", click


GUIDE_SCALE = 0.7       # 다음 할 일 안내의 글자 크기(캡처 띠에 대한 비율)


def next_step(status, reminder_runs=0):
    """은신처에서 지금 누를 키 하나: (큰 글, 작은 글 또는 None). 무엇에 대고 무슨 키인지 적는다. 기록이 꺼져 있거나, 맵 안이거나,
    캡처할 판이 있으면(그때는 캡처 띠) None."""
    if not status or not status["recording"] or status["in_map"] or capture_due(status):
        return None
    keys = status["keys"]
    if reminder_runs and status["runs"] >= reminder_runs:
        return f"판 {status['runs']}개를 채웠습니다 · 묶음을 끝내려면 [{keys['toggle']}]", None
    register = keys["register"]
    tablets = not status.get("recorded") and status["tablets"] < status["slots"]     # 첫 판 전에 서판을 더 넣을 수 있다
    count = f"서판 {status['tablets']}/{status['slots']}"
    if status.get("waystone"):
        return "경로석 등록됨 · 맵에 들어가세요", f"{count} · 더 넣으려면 서판에 마우스를 올리고 [{register}]" if tablets else None
    if tablets:
        return f"서판에 마우스를 올리고 [{register}]", f"{count} · 다 넣었으면 경로석에 [{register}]"
    return f"경로석에 마우스를 올리고 [{register}] → 맵 입장", "경로석 등록은 선택입니다"


EMPTY_CAPTURE = "아이템이 보이지 않습니다. 인벤토리를 열고 다시 캡처하세요."
ICON_HINT = "오른쪽 클릭으로 캡처"


def capture_popup(event):
    """캡처한 뒤 저장할지 묻는다. 닫을 때까지 떠 있는다(답이 없으면 저장)."""
    if event["occupied"]:
        title, lines, tone = "캡처했습니다. 저장할까요?", [f"아이템이 있어 보이는 칸 약 {event['occupied']}개"], "gold"
    else:
        title, lines, tone = "아이템이 보이지 않습니다", ["인벤토리를 열고 다시 캡처하세요."], "warn"
    if event.get("added"):
        lines.append("다시 들어갔다 온 판이라 앞 캡처에 더합니다.")
    if event.get("replaced"):
        lines.append("앞 캡처를 덮어썼습니다. [버리기]를 누르면 앞 캡처로 되돌립니다.")
    if event.get("note"):
        lines.append(event["note"])
    lines.append("답하지 않으면 저장됩니다.")
    return Popup("capture", title, lines,
                 [("저장", "keep_capture"), ("버리기", "discard_capture"), ("다시 보지 않기", "never_ask")], None, tone,
                 event["id"], "이 확인은 설정에서 바꿀 수 있습니다.")


def quit_question(status):
    """[끝내기]를 누를 때 끝내면 잃는 것이 있는지. 있으면 그 까닭 한 줄, 없으면 None(그때는 묻지 않고 끝낸다).
    끝내는 것은 Ctrl+C로 끌 때와 같다(docs/run-tracking.md "재시작과 다시 읽기"). 열린 묶음은 다시 켜면 이어지므로
    기록 중이라는 것만으로는 잃지 않는다. 잃는 것:
    - 맵 안이던 판: 다시 켤 때 끝을 몰라 중단으로 바뀐다(Store.abandon_unfinished. 캡처가 있으면 그 캡처 때로 되돌림).
    - 이번에 켠 뒤 끝나 아직 캡처하지 않은 판: 다시 켠 뒤에는 그 판에 캡처를 붙이지 않는다(Store.capture_target의 since).
    - 이번에 켠 뒤 죽어서 끝난 판(캡처했어도): 같은 맵에 다시 들어가면 그 판에 이어지는데, 판 판정(RunTracker)은 메모리에만 있어
      다시 켠 뒤에는 새 판이 되고 앞 판은 사망으로 남는다. 다른 맵을 시작하기 전까지다(판정에 시간 제한이 없다).
    기록이 꺼져 있으면 기록하는 판이 없으므로 None. status: Actions.status()(또는 instance.saved_status)."""
    if not status or not status.get("recording"):
        return None
    last = status.get("last_run")
    if not last:
        return None
    area = map_name(last)
    if last["status"] == "active" and status.get("in_map"):
        if last.get("captures"):
            return (f"맵 안입니다({area}). 지금 끝내면 이 판은 마지막 캡처 때까지만 남고, "
                    "다시 들어간 뒤의 시간과 보상은 빠집니다.")
        return f"맵 안입니다({area}). 지금 끝내면 이 판은 끝을 알 수 없어 통계에서 빠집니다."
    since = status.get("since")
    if last["status"] != "completed" or since and (last.get("ended_at") or "") < since:
        return None     # 이번에 켜기 전에 끝난 판: 지금도 캡처를 붙이거나 이어 갈 수 없다(끝내도 달라지지 않음)
    lost = []
    if not last.get("captures"):
        lost.append(f"마지막 판({area})의 보상을 아직 캡처하지 않았습니다. 지금 끝내면 다시 켜도 이 판에는 캡처를 붙일 수 없어 "
                    "통계에서 빠집니다.")
    if last.get("died"):
        lost.append(("이 판은" if lost else f"마지막 판({area})은") + " 죽어서 끝난 판입니다. 지금 끝내면 같은 맵에 다시 들어가도 이어지지 않습니다.")
    return " ".join(lost) or None


def quit_popup(question, seconds):
    """[끝내기]를 눌렀는데 잃는 것이 있을 때 한 번 묻는다."""
    return Popup("quit", "기록 중입니다. 끝낼까요?",
                 [question, QUIT_KEEPS],
                 [("끝내기", "quit"), ("그대로 두기", "close")], seconds, "warn")


# 펼친 창의 [통계]·[설정]. 누르면 그 명령을 따로 프로세스로 띄운다(__main__.MENU_COMMANDS)
MENU = (("stats", "통계"), ("settings", "설정"), ("grid", "보상 칸 정하기"))


def menu_label(name, running):
    label = dict(MENU)[name]
    if not running:
        return label
    return {"stats": "통계 만드는 중…", "grid": "칸 정하기 창 열림"}.get(name, f"{label} 창 열림")


def menu_refusal(name, status):
    """누른 것을 거절할 까닭. 통계는 무거우므로(캡처 분석, 시세 받기) 맵 안에서는 기록을 켰는지와 상관없이
    하지 않는다(CLAUDE.md 리소스 제약: 무거운 일은 맵핑 중이 아닐 때). status["in_map"]: 지금 경로석 맵 안인지
    (watch는 LogFollower.in_waystone_map을 준다. 판이 이어지는 하위 지역은 맵 안, 그 밖의 지역은 맵 밖)."""
    if name == "stats" and status and status.get("in_map"):
        return "경로석 맵 안입니다. 통계는 캡처 분석과 시세 받기로 무거우니 맵을 나온 뒤 누르세요."
    if name == "grid" and status and status.get("in_map"):
        return "경로석 맵 안입니다. 게임을 가리는 창이 뜨니, 맵을 나온 뒤 인벤토리를 연 채 누르세요."
    if name == "glyphs" and status and status.get("in_map"):
        return "경로석 맵 안입니다. 맵을 나온 뒤 누르세요."
    return None


MENU_TEXT = {
    ("stats", "started"): ("통계를 만드는 중입니다. 캡처 분석과 시세 받기가 끝나면 통계 화면을 엽니다.", "gold"),
    ("stats", "busy"): ("통계를 이미 만드는 중입니다. 끝나면 통계 화면을 엽니다.", "warn"),
    ("stats", "done"): ("통계 화면을 열었습니다.", "good"),
    ("settings", "started"): ("설정 창을 열었습니다. 단축키는 펼친 창의 [더 보기] → [단축키]에서 바꿉니다.", "gold"),
    ("grid", "started"): ("칸 정하기 창을 엽니다. 초록 선이 인벤토리 칸과 맞으면 [저장]을 누르세요.", "gold"),
    ("grid", "busy"): ("칸 정하기 창이 이미 열려 있습니다.", "warn"),
    ("settings", "busy"): ("설정 창이 이미 열려 있습니다.", "warn"),
    ("glyphs", "started"): ("통계 창에 숫자 알려 주기 화면을 여는 중입니다.", "gold"),
    ("glyphs", "busy"): ("숫자 알려 주기 화면을 이미 여는 중입니다.", "warn"),
    ("glyphs", "done"): ("숫자 알려 주기 화면을 열었습니다. 보이는 숫자를 몇 칸만 알려 주면 바로 계산합니다.", "good"),
}


TITLES = dict(MENU, update="아이템 데이터", glyphs="숫자 알려 주기")     # update: watch가 필요할 때 띄우는 아이템 데이터 받기


def update_deferred_text(reason):
    """맵 안이거나 어디인지 아직 몰라(켤 때) 아이템 데이터를 받지 않았을 때. 맵 밖 지역에 들어가면 받는다."""
    return (f"{reason}. 경로석 맵 안이거나 어디인지 아직 몰라 지금은 받지 않았습니다. 경로석 맵이 아닌 곳"
            "(은신처, 마을 등)에 들어가면 받습니다. "
            "그동안 캡처는 그대로 되고 분석만 미뤄집니다.")


def update_popup(event, seconds):
    """아이템 데이터 받기의 시작(started: text=까닭), 진행(progress), 끝(done), 실패(failed), 미룸(deferred),
    멈춤(blocked: 4xx 뒤 같은 요청을 되풀이하지 않음, text=까닭과 푸는 법)."""
    state, text = event["state"], event.get("text") or ""
    if state == "started":
        return Popup("menu", "아이템 데이터", [f"{text}. 이름표·시세 항목·아이콘을 받습니다(처음에는 2분쯤).",
                                              "그동안 [통계]는 기다려 주세요. 캡처는 그대로 됩니다."], [], seconds, "gold")
    if state == "progress":
        return Popup("menu", "아이템 데이터 받는 중", [text], [], seconds, "gold")
    if state == "done":
        return Popup("menu", "아이템 데이터", ["다 받았습니다." + (f" ({text})" if text else "")], [], seconds, "good")
    if state == "blocked":
        return Popup("menu", "아이템 데이터: 멈춤", [text], [], seconds * 2, "warn")
    if state == "failed":
        lines = [f"받지 못했습니다: {text}", event.get("next") or "다음에 프로그램을 켤 때 다시 받습니다."]
        return Popup("menu", "아이템 데이터: 실패", lines + ([f"자세한 내용: {event['log']}"] if event.get("log") else []),
                     [], seconds * 2, "crit")
    return Popup("menu", "아이템 데이터", [text], [], seconds * 2, "warn")


def with_ro(version):
    """'0.1.1로', '0.1.3으로'(마지막 숫자를 읽는 소리에 맞춘 토씨)."""
    return version + ("으로" if version[-1:] in "036" else "로")


def app_update_label(offer):
    """새 버전이 있을 때의 트레이 메뉴와 펼친 창 단추의 글. offer: selfupdate.Updater.offer."""
    return (f"새 버전 {with_ro(offer['version'])} 업데이트" if offer["can"] else
            f"새 버전 {offer['version']} 내려받기 페이지 열기")


def app_update_offer(offer, seconds):
    """새 버전을 알리는 옆 창. 은신처에서 한 번. 누르지 않으면 아무 일도 하지 않는다."""
    title = f"새 버전이 있습니다 · {offer['version']}"
    if not offer["can"]:
        return Popup("offer", title, [f"지금 {offer['current']}. 내려받기 페이지에서 받을 수 있습니다."],
                     [("페이지 열기", "app_update"), ("나중에", "close")], seconds, "gold")
    return Popup("offer", title, [f"지금 {offer['current']}. 누르면 {offer['size'] / 1e6:.0f} MB를 받아 바꾸고 다시 켭니다.",
                                  "기록과 설정은 그대로입니다."],
                 [("업데이트", "app_update"), ("나중에", "close")], seconds, "gold")


QUIT_KEEPS = "열린 묶음은 그대로 남아, 다시 켜면 이어서 기록합니다."
UPDATE_QUESTION = "업데이트하려면 프로그램을 껐다 켭니다. 계속할까요?"


def app_update_popup(event, seconds):
    """업데이트의 진행과 결과(selfupdate.Updater). text: 까닭이나 진행."""
    state, text, version = event["state"], event.get("text") or "", event["version"]
    page = [("릴리스 페이지 열기", "app_update"), ("닫기", "close")]
    if state == "ask":
        return Popup("menu", UPDATE_QUESTION, [text, QUIT_KEEPS], [("업데이트", "app_update"), ("그대로 두기", "close")],
                     seconds * 2, "warn", text)
    if state == "failed":
        return Popup("menu", "업데이트하지 못했습니다", [text, "지금 버전을 그대로 씁니다. 릴리스 페이지에서 직접 받을 수 있습니다."],
                     page, seconds * 3, "crit")
    if state == "result_failed":
        return Popup("menu", "업데이트하지 못했습니다", [text], [("확인", "close")], None, "crit")
    if state == "result_done":
        lines = [f"바로 앞 버전은 {event['old']} 폴더에 남겨 두었습니다."]
        if event.get("older"):
            lines.append("그보다 오래된 버전의 폴더는 지웁니다.")
        return Popup("menu", f"{with_ro(version)} 바뀌었습니다", lines, [("확인", "close")], None, "good")
    title, line = {
        "started": ("새 버전 받는 중", "받는 동안 하던 일을 계속해도 됩니다."),
        "progress": ("새 버전 받는 중", text),
        "busy": ("새 버전", "이미 업데이트하는 중입니다."),
        "refused": ("새 버전", text),
        "waiting": ("새 버전을 받아 두었습니다", f"{text} 준비되면 [업데이트]를 다시 누르세요."),
        "restarting": ("다시 켜는 중", "받은 파일을 확인했습니다. 프로그램을 끄고 새 버전으로 다시 켭니다. 관리자 권한을 한 번 더 "
                                  "물을 수 있습니다."),
    }[state]
    return Popup("menu", title, [line], [], seconds * (1 if state in ("busy", "refused") else 2), "gold")


def menu_popup(event, seconds):
    """[통계]·[설정]의 진행(started, busy), 끝(done), 실패(failed), 거절(refused). update는 update_popup."""
    name, state = event["name"], event["state"]
    if name == "update":
        return update_popup(event, seconds)
    if name == "app_update":
        return app_update_popup(event, seconds)
    title = TITLES[name]
    if state in ("failed", "refused"):
        lines = [event["text"]] + ([f"자세한 내용: {event['log']}"] if event.get("log") else [])
        if state == "refused":
            return Popup("menu", title, lines, [], seconds, "gold")
        return Popup("menu", f"{title}: 실패", lines, [], seconds * 2, "crit")
    text, tone = MENU_TEXT.get((name, state)) or (event.get("text") or "닫았습니다.", "good")
    if state == "done" and event.get("text"):
        text = event["text"]
    return Popup("menu", title, [text], [], seconds, tone)


GUIDE_OFF = "안내 다시 보지 않기"
GUIDE_OFF_DONE = "화면 위 안내를 껐습니다. [설정]에서 다시 켤 수 있습니다."


def help_popup(keys):
    """처음 켰을 때의 사용법. 한눈에 보이는 것은 키 두 개와 시작하는 법뿐이고, 나머지는 [자세히]로 접어 둔다
    (사용자 요청 2026-12-23). 그리는 것은 overlay_help.py."""
    t, c, r = keys["toggle"], keys["capture"], keys["register"]
    return Popup(
        "help", "키 두 개만 알면 됩니다", [f"서판이나 경로석에 {r} 두 번 → 기록 시작"],
        [("시작하기", "close"), ("다시 보지 않기", "never")], None, "gold",
        keys=[(r, "맵에 들어가기 전", "서판·경로석에 마우스를 올리고"), (c, "맵에서 나온 뒤", "인벤토리를 열고")],
        more=[("처음 한 번", "인벤토리를 열고 [더 보기] → [보상 칸 정하기]"),
              ("기록 끝", f"{t} (시작도 이 키로 됩니다)"),
              ("펼치기", "아이콘 왼쪽 클릭"),
              ("캡처", "반짝이는 아이콘 오른쪽 클릭도 됩니다"),
              ("통계", "은신처에서 아이콘을 펼쳐 [통계]"),
              (f"{r} 키", "게임에 Ctrl+C를 한 번 보냅니다. [설정]에서 끔"),
              ("동작", "게임이 맨 앞일 때만")])


def key_state_text(state):
    """단축키 항목에 보일 등록 상태 (글, 색 이름). 모르면 None."""
    if state is None:
        return None
    return {True: ("등록됨", "good"), False: ("실패", "crit"), None: ("쉬는 중", "text3")}[state[1]]


def key_failure_items(status, key_failures):
    """등록하지 못한 단축키 {동작: 키}. 캡처 키는 기록 중에만 보인다(그때만 등록하므로)."""
    return [f"{spec}을(를) 다른 프로그램이 쓰는 중 · [단축키]에서 바꾸세요"
            for action, spec in (key_failures or {}).items() if action != "capture" or status["recording"]]


def next_waystone(status):
    """다음 판의 경로석 한 줄."""
    if status.get("waystone"):
        return waystone_title(status["waystone"]).replace("경로석 ", "다음 경로석: ", 1) + " (등록됨)"
    return f"다음 경로석에 마우스를 올리고 {status['keys']['register']} (선택)"


def map_name(run):
    """판의 맵 이름. 로그에서 이름을 아직 못 읽은 맵이면 지역 ID."""
    return run.get("area_name") or run.get("area") or "?"


def now_box(status, reminder_runs, empty=False):
    """펼친 창 가운데 상자: 지금 할 일 하나 (종류, 큰 글, 작은 글). 기록이 꺼져 있으면 None(할 일은 [기록 시작] 단추뿐).
    종류가 NOW면 접힌 아이콘의 테두리도 주황이다. empty: banner_lines와 같다(아이템이 안 보여 다시 캡처하기를 기다림)."""
    if not status["recording"]:
        return None
    keys, last = status["keys"], status.get("last_run")
    state = last["status"] if last else None
    if status["in_map"]:
        if state == "active":
            return IDLE, f"맵 안 · {map_name(last)}", f"나오면 인벤토리를 열고 {keys['capture']}"
        return IDLE, "맵 안 · 기록하지 않는 판", "다음에 들어가는 맵부터 기록합니다"
    if empty:
        return NOW, "아이템이 보이지 않습니다", f"인벤토리를 열고 다시 캡처하세요 · {keys['capture']}"
    if capture_due(status):
        if last["captures"]:        # 캡처한 뒤 같은 맵에 다시 들어갔다 옴
            return NOW, "더 얻은 것이 있으면 캡처하세요", f"먼저 캡처한 것은 보관함에 넣은 뒤 · {keys['capture']}"
        if last.get("died"):
            return NOW, "사망한 판 · 주운 것이 있으면 캡처", f"인벤토리를 열고 {keys['capture']}"
        return NOW, "보상을 캡처하세요", f"인벤토리를 열고 {keys['capture']}"
    if capture_empty(status):       # 다시 캡처하지 않은 채 넘어감. 정말 얻은 것이 없는 판일 수도 있다
        return CHECK, "아이템 없이 캡처됨", f"인벤토리를 열고 다시 캡처하면 바뀝니다 · {keys['capture']}"
    if reminder_runs and status["runs"] >= reminder_runs:
        return NOW, f"판 {status['runs']}개를 채웠습니다", f"묶음을 끝내려면 {keys['toggle']}"
    if state == "completed" and last["captures"]:
        occupied = last.get("occupied")
        return OK, "캡처됨" + (f" · {occupied}칸" if occupied is not None else ""), next_waystone(status)
    if state == "completed":        # capture_due가 아니고 캡처도 없음: 이번에 켜기 전에 끝난 판
        return IDLE, "앞 판은 캡처할 수 없습니다", "프로그램을 켜기 전에 끝난 판입니다. 다음 맵부터 캡처하세요"
    if not status.get("recorded") and status["tablets"] < status["slots"]:
        return (IDLE, f"서판을 등록하세요 · {status['tablets']}/{status['slots']}",
                f"서판에 마우스를 올리고 {keys['register']}. 없으면 그대로 맵으로")
    if not status.get("recorded"):
        return OK, f"서판 {status['tablets']}장 등록 완료", next_waystone(status)
    return IDLE, "다음 맵으로 가세요", next_waystone(status)


ICON_RING = COLORS["bronze2"]   # 할 일이 없을 때 동그라미 테두리


def icon(status, urgent, key_failed=False):
    """접힌 아이콘의 (채움 색, 테두리 색, 가운데 글자). 글자 없이 색으로만 보인다(사용자 요청 2026-12-10).
    채움: 기록 중이면 초록, 꺼져 있으면 빨강. 테두리: 할 일(urgent)이 있으면 주황, 없으면 청동.
    가운데 '!': 등록하지 못한 단축키가 있을 때(그때도 할 일이라 테두리는 주황)."""
    fill = COLORS["good"] if status["recording"] else COLORS["crit"]
    return fill, COLORS["warn"] if urgent or key_failed else ICON_RING, "!" if key_failed else ""


def head(status):
    """맨 위 한 줄 (글, 점 색)."""
    return ("기록 중", COLORS["good"]) if status["recording"] else ("기록 꺼짐", COLORS["off"])


def sub_line(status, fits=lambda text: len(text) <= 36):
    """머리줄 아래의 작은 글 한 줄. 판 수는 방금 돈 판까지 센다: 맵 안 "4판째", 나와서 캡처하기 전 "4판(캡처 전)", 캡처하면 "4판".
    이제 캡처할 수 없는 판(켜기 전에 끝남)은 기록에 들지 않으므로 세지 않는다.
    기록이 꺼져 있으면 빈 글(줄을 숨긴다). 묶음에 이름이 있으면 앞에 붙인다. 한 줄에 안 들어가면(fits(글)) 번호를 빼고, 그래도 넘치면
    이름을 줄인다(판 수와 서판 수는 늘 보이게)."""
    if not status["recording"]:
        return ""
    last = status.get("last_run")
    running = status["in_map"] and last and last["status"] == "active"
    waiting = capture_due(status) and not last["captures"]
    runs = f"{status['runs'] + 1}판" + ("째" if running else "(캡처 전)") if running or waiting else f"{status['runs']}판"
    number, rest = f"묶음 {status['batch_id']}", f" · {runs} · 서판 {status['tablets']}장"
    name = status.get("batch_name")
    if not name:
        return number + rest
    if fits(f"{name} · {number}{rest}"):
        return f"{name} · {number}{rest}"
    if fits(name + rest):
        return name + rest
    while len(name) > 1 and not fits(f"{name}…{rest}"):
        name = name[:-1].rstrip()
    return f"{name}…{rest}"


def details(status):
    """[더 보기] 안의 자세한 것: 서판 이름, 다음 판 경로석의 수치, 마지막 판."""
    if not status["recording"]:
        return []
    lines = []
    if status.get("tablet_names"):
        lines.append("서판: " + ", ".join(status["tablet_names"]))
    w = status.get("waystone")
    if w:
        numbers = waystone_numbers(w)
        lines.append(waystone_title(w) + (f" · {numbers}" if numbers else ""))
    last = status.get("last_run")
    if last:
        lines.append(f"마지막 판: {map_name(last)} · {clock(last['started_at'])} 시작")
    return lines


def warning_line(failures, warnings, fits=lambda text: len(text) <= 36):
    """맨 아래 경고 한 줄(없으면 ""). 여럿이면 첫째와 나머지 수, 길면 자른다(fits(글): 한 줄에 들어가는지). 전문은 [더 보기] 안에."""
    items = list(failures) + list(reversed(warnings))
    if not items:
        return ""
    text, more = " ".join(items[0].split()), f" (외 {len(items) - 1})" if len(items) > 1 else ""
    if fits(text + more):
        return text + more
    while text and not fits(text + "…" + more):
        text = text[:-1]
    return text + "…" + more


def master_note(status):
    """대가 줄 위의 안내 또는 None: 기록 중인데 아직 고르지 않았을 때만(사용자 결정 2026-12-22)."""
    if status.get("recording") and status.get("masters") and status.get("master") is None:
        return "대가를 골라 주세요"
    return None


def batch_start_text(status):
    """묶음의 첫 판이 시작될 때 한 번: 무엇이 붙은 채로 기록되는지(사용자 결정 2026-12-22)."""
    parts = [f"묶음 {status['batch_id']} 시작", f"서판 {status['tablets']}장"]
    if status.get("masters"):
        name = {m["id"]: m["name"] for m in status["masters"]}.get(status.get("master"))
        parts.append(f"대가 {name}" if name else "대가 정하지 않음")
    return " · ".join(parts)


class Reminders:
    """잊지 않게 한 번씩 알릴 것을 기록 상태의 변화로 고른다. 같은 묶음에서 같은 알림은 한 번만.
    처음 보는 묶음은 그때의 상태를 알린 것으로 친다(프로그램을 다시 켰을 때 지난 일을 다시 알리지 않게)."""

    def __init__(self, reminder_runs):
        self.reminder_runs = reminder_runs
        self.batches = {}

    def update(self, status):
        bid = status.get("batch_id")
        if not status["recording"] or bid is None:
            return []
        seen = self.batches.get(bid)
        if seen is None:
            self.batches[bid] = {"skipped": {n for n, _ in status.get("skipped") or ()},
                                 "started": status.get("recorded", 0) > 0,
                                 "end": bool(self.reminder_runs) and status["runs"] >= self.reminder_runs}
            return []
        out = []
        for n, area in status.get("skipped") or ():
            if n not in seen["skipped"]:       # 순번만 본다: 맵 이름은 나중에 알게 되면 바뀐다
                seen["skipped"].add(n)
                out.append(f"판 {n}({area})은 캡처가 없어 통계에서 뺐습니다.")
        if not seen["started"] and status.get("recorded", 0) > 0:
            seen["started"] = True
            out.append(batch_start_text(status))
        if not seen["end"] and self.reminder_runs and status["runs"] >= self.reminder_runs:
            seen["end"] = True
            out.append(f"판 {status['runs']}개. 묶음을 끝내려면 은신처에서 {status['keys']['toggle']}.")
        return out


BLINK = (COLORS["warn"], COLORS["text"])    # 반짝일 때 번갈아 보이는 아이콘의 (채움, 테두리)


def banner_scale(game):
    """알림 띠의 (큰 글자, 작은 글자, 여백) 픽셀. 게임 창 높이에 맞춘다(1080에서 26, 14, 14)."""
    k = min(max(game[3] / 1080, 0.7), 2.5)
    return round(26 * k), round(14 * k), round(14 * k)


def banner_origin(game, size, avoid, gap=8):
    """알림 띠의 왼쪽 위: 게임 창의 위쪽 가운데. avoid(보상을 읽을 칸, 오버레이 창)와 겹치면 그 왼쪽, 오른쪽, 아래 순으로
    비킨다. 비킬 자리가 없으면 가운데 그대로(겹치는 채로 캡처하면 capture_guard가 숨긴다)."""
    (gx, gy, gw, gh), (w, h) = game, size
    x, y = gx + (gw - w) // 2, gy + round(gh * 0.03)
    spots = [(x, y)]
    for ax, ay, aw, ah in avoid:
        spots += [(ax - gap - w, y), (ax + aw + gap, y), (x, ay + ah + gap)]
    for sx, sy in spots:
        inside = gx <= sx and sx + w <= gx + gw and gy <= sy and sy + h <= gy + gh
        if inside and not any(overlaps((sx, sy, w, h), a) for a in avoid):
            return sx, sy
    return x, y


def _clamp(v, lo, hi):
    return max(lo, min(v, hi)) if hi >= lo else lo


def panel_origin(anchor, icon_size, panel_size, monitor, direction=None):
    """펼친 창의 왼쪽 위와 펼치는 방향 (x, y, 오른쪽으로, 위로). 아이콘(anchor = 왼쪽 위)이 모니터의 왼쪽 절반이면
    오른쪽으로, 아래쪽 절반이면 위로 펼친다(아이콘 자리에서 화면 안쪽으로). 모니터 밖으로 나가면 안으로 민다.
    direction(오른쪽으로, 위로)을 주면 방향을 다시 정하지 않는다(끄는 동안)."""
    (ax, ay), (iw, ih), (pw, ph), (mx, my, mw, mh) = anchor, icon_size, panel_size, monitor
    if direction is None:
        rightward = ax + iw / 2 < mx + mw / 2
        upward = ay + ih / 2 > my + mh / 2
    else:
        rightward, upward = direction
    x = ax if rightward else ax + iw - pw
    y = ay + ih - ph if upward else ay
    return _clamp(x, mx, mx + mw - pw), _clamp(y, my, my + mh - ph), rightward, upward


def panel_direction(anchor, icon_size, panel_size, monitor, avoid):
    """펼칠 방향 (오른쪽으로, 위로). 평소 방향으로 펼쳐 avoid(보상을 읽을 칸)와 겹치면 겹치지 않는 다른 방향, 모두 겹치면
    평소 방향(캡처하는 동안에는 capture_guard가 숨긴다)."""
    first = panel_origin(anchor, icon_size, panel_size, monitor)[2:]
    if avoid is None:
        return first
    right, up = first
    for direction in (first, (right, not up), (not right, up), (not right, not up)):
        x, y = panel_origin(anchor, icon_size, panel_size, monitor, direction)[:2]
        if not overlaps((x, y) + tuple(panel_size), avoid):
            return direction
    return first


def dragged(rect, delta, icon_size, monitor, direction):
    """창을 delta만큼 끈 뒤의 (창의 왼쪽 위, 아이콘 자리). 창은 모니터 안에 머물고(끝에 닿으면 멈춤), 아이콘 자리는
    그 창에 맞는 자리(direction으로 펼친 창의 아이콘 쪽 모서리)라 늘 모니터 안이다. 접혔으면 rect가 아이콘이다."""
    (x, y, w, h), (dx, dy), (iw, ih), (mx, my, mw, mh) = rect, delta, icon_size, monitor
    wx = _clamp(x + dx, mx, mx + mw - w)
    wy = _clamp(y + dy, my, my + mh - h)
    rightward, upward = direction
    return (wx, wy), (wx if rightward else wx + w - iw, wy + h - ih if upward else wy)


def popup_origin(rect, popup_size, monitor, rightward, upward, gap=6):
    """옆 창의 왼쪽 위. rect(오버레이 창)의 화면 안쪽 옆에 둔다. 그쪽에 자리가 없으면 반대쪽, 그래도 없으면 안으로 민다.
    위로 펼친 경우 아래 끝을, 아니면 위 끝을 맞춘다."""
    (rx, ry, rw, rh), (w, h), (mx, my, mw, mh) = rect, popup_size, monitor
    inside = rx + rw + gap if rightward else rx - gap - w
    other = rx - gap - w if rightward else rx + rw + gap
    fits = lambda v: mx <= v and v + w <= mx + mw
    x = inside if fits(inside) or not fits(other) else other
    y = ry + rh - h if upward else ry
    return _clamp(x, mx, mx + mw - w), _clamp(y, my, my + mh - h)


def overlay_anchor(settings, icon_size, default):
    """저장된 아이콘 위치(왼쪽 위). 옛 설정(x_right = 오른쪽 끝)이면 옮겨 계산한다. (x, y, 옛 설정에서 옮겼는지)."""
    if settings.get("x") is not None:
        return settings["x"], settings.get("y", default[1]), False
    if settings.get("x_right") is not None:
        y = settings.get("y")
        return settings["x_right"] - icon_size[0], default[1] if y is None else y, True
    return default[0], default[1], False


def overlaps(a, b):
    """두 사각형 (x, y, w, h)가 겹치는지."""
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
