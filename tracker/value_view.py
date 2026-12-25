"""캡처한 판의 가치를 오버레이에 보일 글로 만든다(tkinter와 떼어 둔 순수 함수). 결과의 모양은 __main__.analyze_capture.

값은 통계와 같은 규칙으로 계산된 것이다. 값에 들어가지 않은 칸(모름, 시세 없음)이 하나라도 있으면 실제는 그 이상이므로
"이상"을 붙인다. 값을 낼 수 없으면 값 대신 까닭 한 줄을 보인다.
"""
from datetime import datetime

from .overlay_view import NOW, OK, Popup

PENDING = {"state": "pending"}
WAITING = ("updating", "stats")     # 기다리면 값이 온다(capturevalue의 쉬는 까닭)
LEARN = ("숫자 알려 주기", "glyphs")
REASONS = {
    "marks": "몇 개인지 아직 읽지 못해 값이 나오지 않습니다. 숫자가 어떻게 생겼는지 한 번만 알려 주세요.",
    "prices": "시세를 받은 적이 없습니다. 통계를 한 번 열면 받습니다.",
    "data": "아이템 데이터가 아직 없어 값이 나오지 않습니다. 다 받은 뒤 통계를 열면 계산합니다.",
    "updating": "아이템 데이터를 받는 중입니다. 다 받으면 계산합니다.",
    "stats": "통계를 만드는 중입니다. 끝나면 계산합니다.",
    "failed": "값을 계산하지 못했습니다. 캡처는 저장되어 있어 통계를 열면 다시 분석합니다.",
}
WITHOUT = "숫자를 읽지 않고 분석해 개수를 모릅니다. 숫자를 한 번 알려 주면 값이 나옵니다."
NOTHING = "값을 알 수 있는 아이템이 없습니다."
KINDS = (("waystone", "경로석"), ("tablet", "서판"), ("jewel", "주얼"), ("unusable", "붉은 바탕 장비"),
         ("remembered", "답한 그림"), ("large", "장비"))


def div(value):
    if 0 < value < 0.01:
        return "0.01 div 미만"
    return f"{value:,.2f} div" if value < 100 else f"{value:,.0f} div"


def per_hour(value):
    return div(value) if value < 1 else f"{value:,.1f} div"


def span(seconds):
    """'6분 12초', '1시간 3분'."""
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}시간 {m}분" if h else f"{m}분 {s}초" if m else f"{s}초"


def age(as_of, now=None):
    """시세 기준 시각이 얼마나 됐는지: '방금', '35분 전', '2시간 전', '3일 전'. 보이는 그때 계산한다."""
    try:
        minutes = int(((now or datetime.now()) - datetime.strptime(as_of, "%Y-%m-%d %H:%M:%S")).total_seconds() // 60)
    except (TypeError, ValueError):
        return "모름"
    if minutes < 1:
        return "방금"
    if minutes < 60:
        return f"{minutes}분 전"
    return f"{minutes // 60}시간 전" if minutes < 48 * 60 else f"{minutes // 1440}일 전"


def has_value(value):
    """보일 값이 있는지. 값에 든 것이 하나도 없는데 못 읽은 칸이 있으면 0이라고 하지 않는다."""
    run = (value or {}).get("run")
    return bool(value and value["state"] == "value" and (run["divine"] or not (run["unknown"] or run["unpriced"])))


def _more(row):
    return " 이상" if row["unknown"] or row["unpriced"] else ""


def headline(value):
    run = value["run"]
    chaos = f" · {run['chaos']:,.0f} 카오스" if run["chaos"] >= 0.5 else ""
    return f"이번 판 약 {div(run['divine'])}{chaos}{_more(run)}"


def cells(run):
    """옆 창의 줄들: '아이템 13칸 · 모름 1칸', '뺀 것 3: 경로석 2 · 장비 1'(통계와 같은 모양, report.excluded_text). 장비는 여러 칸이어도
    하나로 센다. 옆 창의 폭(320px)을 넘지 않게 뺀 것은 따로 한 줄이고, 종류가 셋을 넘으면 셋씩 나눈다."""
    parts = [f"아이템 {run['items']}칸"]
    if run["unknown"]:
        parts.append(f"모름 {run['unknown']}칸")
    out = run["excluded"]
    kinds = [f"{name} {out[kind]}" for kind, name in KINDS if out.get(kind)]
    rows = [" · ".join(kinds[i:i + 3]) for i in range(0, len(kinds), 3)]
    if rows:
        rows[0] = f"뺀 것 {sum(out.values())}: {rows[0]}"
    return [" · ".join(parts), *rows]


def left_out(row, how=False):
    """값에 들어가지 않은 칸을 알리는 줄들. how: 고치는 법도."""
    lines = []
    if row["unknown"]:
        lines.append(f"모름 {row['unknown']}칸은 값에 들어가지 않았습니다"
                     + (". 통계의 [정리할 것]에서 정하면 반영됩니다." if how else ""))
    if row["unpriced"]:
        lines.append(f"시세 없는 아이템 {row['unpriced']}칸은 값에 들어가지 않았습니다" + ("." if how else ""))
    return lines


def lines(value, occupied, now=None):
    """옆 창의 (굵은 줄, 나머지 줄들, 글자 모양 단추를 둘지)."""
    state = value["state"]
    seen = f"아이템이 있어 보이는 칸 약 {occupied}개"
    if state == "pending":
        return "", [seen, "계산 중…"], False
    if state != "value":
        return "", [seen, REASONS[state]], state == "marks"
    run = value["run"]
    if value.get("without") and not has_value(value):
        return "", [*cells(run), WITHOUT], True
    basis = f"시세 기준 {age(value['as_of'], now)}"
    if not has_value(value):
        return "", [NOTHING, *cells(run), *left_out(run, True), basis], False
    return headline(value), [*cells(run), *left_out(run, True), basis], False


def fill(model, value, occupied, now=None):
    """"저장할까요?" 창에 값을 넣는다. 첫 줄(보이는 칸 수)을 바꾸고 나머지는 그대로."""
    head, first, learn = lines(value, occupied, now)
    return Popup(model.kind, model.title, first + model.lines[1:], model.buttons, model.seconds, model.tone,
                 model.payload, model.small, head=head, extra=[LEARN] if learn else [])


def saved_popup(value, event, seconds, now=None):
    """묻지 않고 저장했을 때, 또는 [저장]을 누른 뒤에 값이 나왔을 때. 계산하는 동안은 닫지 않는다."""
    head, body, learn = lines(value, event["occupied"], now)
    title = "저장됨" if value["state"] in ("pending", "value") else f"캡처했습니다 · 아이템 {event['occupied']}칸"
    if value["state"] not in ("pending", "value"):
        body = body[1:]
    if event.get("note"):
        body.append(event["note"])
    return Popup("saved", title, body, [], None if value["state"] in ("pending", *WAITING) else seconds * (2 if learn else 1),
                 "gold", head=head, extra=[LEARN] if learn else [])


def box(now_box, status, value, now=None):
    """할 일 상자(overlay_view.now_box)에 값을 더한 (종류, 큰 글, 작은 글, 맨 아래 작은 글, 글자 모양 단추를 둘지).
    캡처한 판의 상자("캡처됨", "판 N개를 채웠습니다")일 때만 더한다."""
    if now_box is None:
        return None
    kind, title, note = now_box
    last = status.get("last_run") or {}
    captured = last.get("status") == "completed" and last.get("captures") and last.get("occupied")
    if (not value or status["in_map"] or not captured or not (kind == OK or (kind == NOW and title.startswith("판 ")))
            or value.get("run", {}).get("id", last.get("id")) != last.get("id")):
        return kind, title, note, "", False
    if value["state"] == "pending":
        return kind, title, f"이번 판 계산 중…\n{note}", "", False
    if value["state"] != "value":
        return kind, title, f"{REASONS[value['state']]}\n{note}", "", value["state"] == "marks"
    run, batch = value["run"], value["batch"]
    if value.get("without") and not has_value(value):
        return kind, title, f"{WITHOUT}\n{note}", "", True
    known = has_value(value)
    if known and kind == OK:
        title = f"캡처됨 · 이번 판 {div(run['divine'])}{_more(run)}"
    rows = [f"이번 판  {span(run['seconds'])} · {div(run['divine']) + _more(run) if known else '값 모름'}",
            f"이 묶음 {batch['runs']}판  {span(batch['seconds'])} · {div(batch['divine'])}{_more(batch)}"]
    if batch["per_hour"] is not None:
        rows.append(f"시간당  {per_hour(batch['per_hour'])}{_more(batch)}")
    small = left_out(batch)
    if batch["unanalyzed"]:
        small.append(f"분석 전 판 {batch['unanalyzed']}개는 뺐습니다")
    small.append(f"시세 {age(value['as_of'], now)}")
    return kind, title, "\n".join(rows + [note]), " · ".join(small), False
