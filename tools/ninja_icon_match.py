"""poe.ninja 그림이 지금 아이콘(GGG 이미지 서버의 PNG) 대신 쓸 만큼 닮았는지 잰다. 개발용. **요청은 보내지 않는다.**

같은 아이템의 그림이 둘 다 있을 때, GGG 그림을 인벤토리 칸 모양으로 그려(게임이 그리는 크기·위치 후보마다) 그 칸을
(가) GGG 그림의 서명, (나) poe.ninja 그림의 서명으로 견준 점수를 나란히 찍는다. 낮을수록 닮았고, 설정 match.max_score를
넘거나 다음으로 닮은 아이콘과의 차이가 min_margin보다 작으면 게임에서도 모름이 된다. '알아봄'은 그 아이템의 아이콘을
poe.ninja 그림으로 바꿔 놓고 전체 아이콘과 견준 실제 판정(vision.scan)이다.

  python tools/ninja_icon_match.py --list 10              # 둘 다 있는 아이템과 그림 주소. 받는 것은 사람이 따로 한다
  python tools/ninja_icon_match.py --webp 폴더            # 받아 둔 .webp들(파일 이름은 주소의 끝 그대로)과 견주기
  python tools/ninja_icon_match.py --received             # poe.ninja에서 받아 둔 아이콘이 다른 아이콘과 갈리는지

데이터 폴더는 프로그램과 같다(환경 변수 POE2_TRACKER_DATA로 사본을 줄 수 있다). 읽기만 한다.
실제 게임 화면이 아니라 그려 본 칸이라, 밝기·테두리·개수 숫자는 들어 있지 않다.
"""
import argparse
import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tracker import datastate, paths, settings, vision                # noqa: E402
from tracker.gamedata import GameData, ninja_image                    # noqa: E402

BACKGROUND = (2, 2, 29)     # 아이템이 든 칸의 바탕색(docs/recognition.md)
PAD = 2 * vision.ALIGN


def draw_cell(icon, cell, size, pos):
    """아이콘을 칸 하나에 그린 화면(둘레 PAD픽셀). size, pos: vision.variants의 한 후보."""
    w, h, rows = icon
    side = cell + 2 * PAD
    px = [bytearray(bytes((*BACKGROUND, 255)) * side) for _ in range(side)]
    for i, (r, g, b, a, n) in enumerate(vision._shrink(rows, w, h, size)):
        x, y = PAD + pos + i % size, PAD + pos + i // size
        if a and 0 <= x < side and 0 <= y < side:
            px[y][4 * x:4 * x + 3] = bytes((c + bg * (255 * n - a)) // (255 * n) for c, bg in zip((r, g, b), BACKGROUND))
    return [bytes(row) for row in px]


def judge(key, icon, shown, sigs, load_icon, cell, match):
    """아이콘 key의 그림을 icon으로 두고, shown을 그린 칸을 읽는다. 후보 자리마다의 결과 중 가장 나쁜 것
    (점수, 다음 아이콘의 점수, 다음 아이콘 키, 모든 자리에서 알아봤는지). 점수는 거친 비교다."""
    own = {**sigs, key: vision.icon_signatures(icon[2], icon[0], icon[1], cell)}
    matcher = vision.Matcher(own, lambda k: icon if k == key else load_icon(k), match["max_score"], match["min_margin"])
    grid = vision.Grid(PAD, PAD, cell, 1, 1)
    worst, always = None, True
    for size, pos in vision.variants(cell):
        rows = draw_cell(shown, cell, size, pos)
        ranked = matcher.rank(vision.cell_signature(rows, PAD, PAD, cell))
        score = next((s for s, k in ranked if k == key), 999.0)
        other = next(((s, k) for s, k in ranked if k != key), (999.0, None))
        always &= vision.scan(rows, grid, matcher, 0)[0][2].key == key
        if worst is None or score > worst[0]:
            worst = (score, *other)
    return (*worst, always)


def pairs(data, cfg):
    """두 그림이 모두 있는 아이템 [(아이템, poe.ninja 그림 주소)]. 요청하지 않는다(받아 둔 시세 항목 목록만 본다)."""
    out, seen = [], set()
    origin = (cfg.get("ninja_icons") or {}).get("origin") or "-"
    tables = {}
    for item in data.items():
        if not item["icon"] or item["icon"] in seen or item["icon_url"].startswith(origin) \
                or not os.path.exists(data.icon_path(item["icon"])):
            continue
        if item["category"] not in tables:
            table = data.cached_price_table(cfg["league"], item["category"])
            tables[item["category"]] = {e["id"]: e.get("image") for e in (table[0].get("items", []) if table else ())}
        url = tables[item["category"]].get(item["id"])
        if isinstance(url, str) and url.startswith(origin):
            seen.add(item["icon"])
            out.append((item, url))
    return out


def file_name(url):
    return urllib.parse.unquote(url.rsplit("/", 1)[-1])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--list", type=int, metavar="N")
    what.add_argument("--webp", metavar="폴더")
    what.add_argument("--received", action="store_true")
    parser.add_argument("--category", help="이 시세 항목만")
    args = parser.parse_args(argv)
    cfg = settings.load(ROOT)
    data = GameData(paths.path("gamedata"))
    if not datastate.ready(data.root):
        sys.exit(f"아이템 데이터가 없습니다: {data.root}")
    cell, match = round(cfg["inventory_grid"]["pitch"]), cfg["match"]
    both = [(i, u) for i, u in pairs(data, cfg) if args.category in (None, i["category"])]
    if args.list is not None:
        for item, url in both[:args.list]:
            print(f"{item['category']}\t{item['en']}\t{url}")
        return 0

    sigs = data.signatures(cell)
    if sigs is None:
        sys.exit(f"아이콘 서명이 칸 크기 {cell}px로 만들어져 있지 않습니다. stats를 한 번 돌린 뒤 다시 하세요.")
    names = {}
    for item in data.items():
        names.setdefault(item["icon"], item["en"])
    names.update((k, v["en"]) for k, v in data.excluded().items())
    print(f"칸 {cell}px, 기준: 점수 {match['max_score']} 이하, 다음 아이콘과의 차이 {match['min_margin']} 이상")
    if args.received:
        origin = (cfg.get("ninja_icons") or {}).get("origin") or "-"
        got = [i for i in data.items() if i["icon"] in sigs and i["icon_url"].startswith(origin)]
        for item in got:
            icon = data.load_icon(item["icon"])
            score, second, other, ok = judge(item["icon"], icon, icon, sigs, data.load_icon, cell, match)
            print(f"{item['en']}: 제 점수 {score:.1f}, 다음 {second:.1f}({names.get(other)}), {'알아봄' if ok else '모름'}")
        print(f"받아 둔 poe.ninja 아이콘 {len(got)}개")
        return 0

    found = known = 0
    for item, url in both:
        path = os.path.join(args.webp, file_name(url))
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            ninja = ninja_image(f.read(), (cfg.get("ninja_icons") or {}).get("trim") or 0)
        ggg = data.load_icon(item["icon"])
        base = judge(item["icon"], ggg, ggg, sigs, data.load_icon, cell, match)
        score, second, other, ok = judge(item["icon"], ninja, ggg, sigs, data.load_icon, cell, match)
        found, known = found + 1, known + ok
        print(f"{item['en']}: GGG {base[0]:.1f}({'알아봄' if base[3] else '모름'}), poe.ninja {score:.1f}, "
              f"다음 {second:.1f}({names.get(other)}), {'알아봄' if ok else '모름'}")
    print(f"견준 아이템 {found}개 중 poe.ninja 그림으로 알아본 것 {known}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
