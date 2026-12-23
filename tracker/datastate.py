"""받아 둔 아이템 데이터(데이터 폴더의 gamedata/)가 지금 설정에 맞는지. 파일이 있는지만 본다(요청·계산 없음).

watch가 켤 때와 설정 창이 끝난 뒤 한 번씩 부르므로 가벼워야 한다(gamedata.py는 urllib·vision을 불러오므로 여기서
쓰지 않는다). 파일 이름은 gamedata.GameData도 여기서 가져다 쓴다.

받아야 하는 때(사용자 결정 2026-12-10):
- 아이템 데이터(이름표로 만든 items.json, 아이콘 서명)가 없을 때
- 지금 리그의 시세 항목(price_categories마다 하나)이 없을 때. 리그를 바꾸면 여기에 걸린다
- 보상에서 뺄 아이템(경로석·서판)의 아이콘을 아직 받아 보지 않았을 때(사용자 결정 2026-12-22). 이 기능 전에
  데이터를 받아 둔 PC가 여기에 걸린다. 받기가 끝까지 가면 EXCLUDED 파일이 생겨(뺄 것이 0개여도, 못 받은 아이콘이 있어도)
  다시 걸리지 않는다. 뺄 종류가 늘면(설정 exclude_items, 2026-12-23 주얼) 한 번 더 걸린다: 받아 본 종류를 EXCLUDED_KINDS에 적어 둔다
- 이름표에 아이콘 주소가 없는 시세 항목의 그림(설정 ninja_icons, 사용자 결정 2026-12-23)을 아직 받아 보지 않았을 때. 위와 같은
  방식으로 한 번만 걸린다(NINJA 파일에 받아 본 항목을 적는다)
게임 패치로 이름표가 오래되었는지 알아보는 기준은 지금 없다(만들지 않음).
"""
import os

ITEMS = "items.json"
SIGS_META = "icon_sigs.json"
SIGS_BIN = "icon_sigs.bin"
ICONS = "icons"
LISTS = "price_lists"
EXCLUDED = "excluded_icons.json"    # 보상에서 뺄 아이템(경로석·서판)의 아이콘. 없으면(이 기능 전의 데이터) 빼지 않는다.
                                    # 받기의 맨 끝(서명까지 만든 뒤)에 쓰므로, 있으면 한 번 끝까지 받은 것이다
EXCLUDED_KINDS = "excluded_kinds.json"      # 끝까지 받아 본 뺄 종류들. 없으면 경로석·서판만 받은 것(2026-12-22의 데이터)
NO_EXCLUDED = "보상에서 뺄 아이템(경로석·서판·주얼)의 아이콘을 다 받지 않았습니다"
NINJA = "ninja_icons.json"          # 이름표에 아이콘이 없는 줄의 그림을 poe.ninja에서 끝까지 받아 본 시세 항목들
NO_NINJA = "이름표에 그림이 없는 시세 항목의 아이콘을 아직 받지 않았습니다"
ICONS_ONLY = (NO_EXCLUDED, NO_NINJA)    # 나머지 데이터는 다 있는 까닭. 실패해도 켤 때마다 다시 보내지 않는다
ICON_FAILS = "icon_failures.json"   # 4xx로 받지 못한 아이콘 주소(자동 받기는 다시 요청하지 않음)


def price_name(league, category):
    """시세 항목 파일 이름(확장자 없음). 리그·항목 이름의 영숫자 밖의 글자는 _로."""
    return "".join(c if c.isalnum() else "_" for c in f"{league}_{category}")


def price_path(root, league, category):
    return os.path.join(root, LISTS, price_name(league, category) + ".json")


def ready(root):
    """화면 인식에 쓸 아이템 데이터가 있는지(분석할 수 있는지)."""
    return all(os.path.exists(os.path.join(root, name)) for name in (ITEMS, SIGS_META, SIGS_BIN))


def excluded_kinds(root):
    """아이콘을 끝까지 받아 본 뺄 종류들(뺄 것이 0개였거나 못 받은 아이콘이 있어도 든다)."""
    import json
    if not os.path.exists(os.path.join(root, EXCLUDED)):
        return set()
    try:
        with open(os.path.join(root, EXCLUDED_KINDS), encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError, TypeError):
        return {"waystone", "tablet"}


def ninja_categories(cfg):
    """아이콘 주소가 없는 줄의 그림을 poe.ninja에서 받을 시세 항목들."""
    rule = cfg.get("ninja_icons") or {}
    return [c for c in rule.get("categories") or () if rule.get("origin") and c in cfg["price_categories"]]


def ninja_tried(root):
    """그 그림을 끝까지 받아 본 시세 항목들(못 받은 그림이 있어도 든다)."""
    import json
    try:
        with open(os.path.join(root, NINJA), encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError, TypeError):
        return set()


def missing(root, cfg):
    """받아야 하는 까닭(사용자에게 보일 글). 받을 것이 없으면 None. 아이콘 몇 개만 없으면 ICONS_ONLY 중 하나."""
    if not ready(root):
        return "아이템 데이터가 없습니다"
    league = cfg["league"]
    if any(not os.path.exists(price_path(root, league, c)) for c in cfg["price_categories"]):
        return f"리그 {league}의 시세 항목이 없습니다"
    if not {r["kind"] for r in cfg.get("exclude_items") or ()} <= excluded_kinds(root):
        return NO_EXCLUDED
    wanted = ninja_categories(cfg)
    if wanted and not set(wanted) <= ninja_tried(root):
        return NO_NINJA
    return None


# ---- 4xx로 끝난 받기를 기억하기(같은 요청을 켤 때마다 되풀이하지 않게, PR #22 리뷰)
#
# update-data가 4xx(429 포함)로 끝나면 까닭을 데이터 폴더의 update-block.json에 남긴다. 그 뒤로는:
# - watch를 켤 때의 자동 받기는 같은 리그면 보내지 않는다(리그를 바꾸면 다른 조건이라 보낸다).
# - 사용자가 직접 받기를 하면([설정]을 열었다 닫음, update-data 명령) 보낸다.
# - 429에 Retry-After가 있었으면 그때까지는 직접 받기도 보내지 않는다.
# update-data를 시작할 때 이 기록을 지우고, 다시 4xx로 끝나면 새로 남긴다. 5xx·네트워크 오류는 남기지 않는다.
# 다만 받는 까닭이 아이콘 몇 개(ICONS_ONLY)뿐이면 무엇으로 실패하든 남긴다(failed_record): 나머지 데이터는 다 있어 급하지
# 않으므로, 켤 때마다 다시 보내지 않는다(주 세션 지시 2026-12-22). 푸는 법은 4xx와 같다.


def retry_until(value, now):
    """Retry-After 머리(초 또는 HTTP 날짜)를 그 시각(epoch 초)으로. 없거나 읽지 못하면 None."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return now + int(value)
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def what_failed(url, cfg):
    """실패한 요청이 무엇인지(사용자에게 보일 글). 주소에서 알아본다."""
    if url == cfg.get("name_table_url"):
        return "이름표"
    from urllib.parse import quote
    for category in cfg.get("price_categories", ()):
        if url == cfg.get("price_list_url", "").format(league=quote(cfg["league"]), type=quote(category)):
            return f"시세 항목 {category}"
    return "아이콘"


def block_record(code, url, retry_after, cfg, now):
    """4xx로 끝난 받기의 기록. retry_after: 응답의 Retry-After 머리(429일 때만 씀)."""
    import time
    until = retry_until(retry_after, now) if code == 429 else None
    return {"code": code, "league": cfg["league"], "what": what_failed(url, cfg),
            "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(now)),
            "retry_until": until,
            "retry_until_text": time.strftime("%Y-%m-%d %H:%M", time.localtime(until)) if until else None}


def failed_record(err, cfg, now):
    """4xx가 아닌 실패(5xx, 네트워크 등)의 기록. 아이콘 몇 개(ICONS_ONLY)만 받으려다 실패했을 때만 남긴다."""
    import time
    return {"code": None, "league": cfg["league"], "error": str(err) or type(err).__name__,
            "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(now))}


def read_block(path):
    import json
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) and "code" in rec else None
    except (OSError, ValueError):
        return None


def write_block(path, rec):
    import json
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def clear_block(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def failure_text(rec):
    """기록을 한 줄로: '2026-12-10 12:00에 시세 항목 Currency(리그 X)에서 404를 받았습니다'."""
    if rec.get("error"):
        return f"{rec.get('at')}에 받지 못했습니다({rec['error']})"
    return f"{rec.get('at')}에 {rec.get('what')}(리그 {rec.get('league')})에서 {rec.get('code')}를 받았습니다"


def waiting(rec, now):
    """429의 Retry-After가 아직 지나지 않았으면 그때까지 기다리라는 글, 아니면 None. 직접 받기에도 쓴다.
    retry_until이 숫자가 아니면(손으로 고쳤거나 상한 파일) 기한이 없는 것으로 본다."""
    until = rec.get("retry_until") if isinstance(rec, dict) else None
    if isinstance(until, (int, float)) and not isinstance(until, bool) and now < until:
        return (f"{failure_text(rec)}(요청 제한). 서버가 알려 준 {rec.get('retry_until_text')} 전에는 "
                "다시 보내지 않습니다")
    return None


def blocked(rec, cfg, manual, now):
    """자동 받기를 지금 보내면 안 되는 까닭(사용자에게 보일 글), 보내도 되면 None. rec: 4xx(또는 failed_record)의 기록.
    manual: 사용자가 직접 받기를 했다([설정]을 열었다 닫음). 그때는 Retry-After만 지킨다.
    지운 빌드 가져오기(2026-12-22)가 예전에 이 파일에 남긴 429 기록(what이 "빌드 …")은 Retry-After까지만 막는다."""
    if not rec:
        return None
    wait = waiting(rec, now)
    if wait:
        return wait
    if manual or rec.get("league") != cfg["league"] or str(rec.get("what", "")).startswith("빌드 "):
        return None
    return (f"{failure_text(rec)}. 같은 요청을 되풀이하지 않게 자동으로 받기를 멈췄습니다. "
            "리그를 바꾸거나 [설정]을 열었다 닫으면 다시 받습니다")


# ---- 받지 못한 아이콘(4xx). 아이콘 하나 때문에 전체 받기를 멈추지 않는다(주 세션 결정 2026-12-10)


def read_icon_failures(root):
    """{아이콘 주소: {"code", "at"}}. 없거나 읽지 못하면 빈 것."""
    import json
    try:
        with open(os.path.join(root, ICON_FAILS), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_icon_failures(root, fails):
    path = os.path.join(root, ICON_FAILS)
    if not fails:
        clear_block(path)
        return
    write_block(path, fails)


def icon_failures_text(root):
    """받지 못한 아이콘이 있으면 짧은 안내, 없으면 None."""
    n = len(read_icon_failures(root))
    if not n:
        return None
    return (f"아이콘 {n}개는 받지 못해(서버가 4xx로 거절) 그 아이템은 '모름'이 됩니다. "
            "자동으로는 다시 요청하지 않고, [설정]을 열었다 닫으면 다시 받아 봅니다")
