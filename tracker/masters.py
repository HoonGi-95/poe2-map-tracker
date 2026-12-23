"""아틀라스 대가(대가 임무) 목록. 사용자가 지금 쓰는 대가를 고르고, 판이 시작될 때 그 판에 적는다. 맵 안에서 바꾸면
진행 중인 그 판의 값도 고친다(사용자 결정 2026-12-22: 까먹고 들어간 뒤 바꾸는 경우).

목록은 설정 atlas_masters([{"id", "name"}])에 있다. 게임이 바뀌면 설정만 고친다. 기록에는 id만 남으므로 이름을 바꿔도 지난
기록이 이어지고, 목록에서 뺀 대가의 지난 판은 id로 보인다. 로그나 화면에서 대가를 알아내지 않는다(사용자가 고르는 값).
"""

UNSET = "정하지 않음"      # 지금 대가를 고르지 않은 때
UNKNOWN = "모름"           # 판에 대가가 적혀 있지 않은 때(NULL)


def choices(cfg):
    """설정의 대가 목록 [{id, name}]. id가 없거나 겹치는 항목은 건너뛴다."""
    out, seen = [], set()
    for m in cfg.get("atlas_masters") or []:
        mid = m.get("id") if isinstance(m, dict) else None
        if isinstance(mid, str) and mid and mid not in seen:
            seen.add(mid)
            out.append({"id": mid, "name": str(m.get("name") or mid)})
    return out


def name_of(masters, mid, none=UNKNOWN):
    """대가 id의 이름. None이면 none, 목록에 없는 id면 그 id."""
    if mid is None:
        return none
    return next((m["name"] for m in masters if m["id"] == mid), mid)


def current(store, masters):
    """이 리그의 지금 대가 id. 정하지 않았거나 목록에서 빠진 것이면 None(없어진 대가를 새 판에 적지 않는다)."""
    mid = store.master()
    return mid if any(m["id"] == mid for m in masters) else None
