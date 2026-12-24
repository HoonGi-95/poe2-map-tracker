"""아이템 이름표, 시세 항목, 아이콘을 내려받아 데이터 폴더(paths.path("gamedata")) 아래에 둔다.

게임이 패치되면 바뀌는 데이터라 저장소에 넣지 않고 `update-data` 명령으로 갱신한다. 오버레이를 켠 watch는
받아야 할 때(datastate.missing) 이 명령을 따로 프로세스로 띄운다.
- 이름표: Exiled Exchange 2(MIT)의 언어별 items.ndjson. 한국어 이름과 영어 이름, 아이콘 주소가 있다.
- 시세 항목: poe.ninja의 항목별 목록. 여기 있는 아이템만 화면 인식 대상으로 삼는다.
- 뺄 아이템(경로석·서판·주얼): 이름표에서 설정 exclude_items에 맞는 줄. 아이콘만 받아 캡처에서 알아보고 보상에서 빼는 데 쓴다
  (사용자 결정 2026-12-22). 시세 항목 목록(items.json)에 섞지 않고 따로 둔다(고르는 목록에 나오지 않게).
- 이름표에 아이콘 주소가 없는 시세 항목(설정 ninja_icons의 항목만, 지금 혈통 보조 젬): 시세 항목 목록에 적힌 그림 주소에서
  받는다(사용자 결정 2026-12-23). WebP라 풀어서 PNG로 둔다(webp.py). 그 뒤로는 다른 아이콘과 같다.
- 아이콘 서명: 화면 인식에 쓰는 줄인 아이콘. 계산이 무거워 여기서 한 번만 한다.

요청은 한 번에 하나씩 보내고, 이미 받은 아이콘은 다시 받지 않는다.
시세 항목은 poe.ninja의 이용 지침대로 받아 둔 것을 일정 시간 다시 쓰고,
다시 받을 때는 바뀌었을 때만 내용을 받는다(조건부 요청).
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import datastate, vision
from .png import encode_png, png_size, read_png


PNG_END = bytes.fromhex("0000000049454e44ae426082")     # PNG의 마지막 12바이트(IEND)


def _field(row, path):
    """row["a"]["b"]를 "a.b"로 읽는다. 없으면 None."""
    for part in path.split("."):
        row = row.get(part) if isinstance(row, dict) else None
    return row


def excluded_rows(rows, rules):
    """이름표 줄 중 보상에서 뺄 아이템 [(종류, 줄)]. rules: config의 exclude_items. 규칙 하나는 아래를 모두 만족하는 줄에 맞고,
    먼저 맞은 규칙의 종류를 쓴다.
    - where: {칸 이름("craftable.category"처럼 점으로): 값}이 모두 같다.
    - base_of: 고유 아이템의 베이스(unique.base)가 앞의 규칙들로 그 종류가 된 아이템의 refName이다.
    - name_pattern: name이나 refName에 이 정규식이 있다."""
    out, taken, bases = [], set(), {}
    for rule in rules or ():
        kind, where = rule["kind"], rule.get("where") or {}
        pattern = re.compile(rule["name_pattern"]) if rule.get("name_pattern") else None
        base_of = rule.get("base_of")
        if not (where or pattern or base_of):
            continue                # 조건 없는 규칙은 모든 아이템에 맞으므로 쓰지 않는다
        for n, row in enumerate(rows):
            if n in taken or any(_field(row, k) != v for k, v in where.items()):
                continue
            if base_of and _field(row, "unique.base") not in bases.get(base_of, ()):
                continue
            if pattern and not (pattern.search(row["name"]) or pattern.search(row["refName"])):
                continue
            taken.add(n)
            out.append((kind, row))
        bases.setdefault(kind, set()).update(r["refName"] for k, r in out if k == kind)
    return out


def _icon_key(url):
    """아이콘 파일 이름(주소에서). 주소가 없거나 http가 아니면 None."""
    return hashlib.md5(url.encode()).hexdigest()[:12] if isinstance(url, str) and url.startswith("http") else None


def _complete_png(data):
    return data[:4] == bytes.fromhex("89504e47") and data[-12:] == PNG_END


def _is_complete_png_file(path):
    """받다가 끊긴 파일을 가려낸다. 없거나 잘린 파일이면 False."""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
            f.seek(-12, os.SEEK_END)
            return _complete_png(head + f.read())
    except OSError:
        return False


def _write_atomic(path, data):
    """다 쓴 뒤에 이름을 바꾼다. 도중에 끊겨도 잘린 파일이 제자리에 남지 않는다."""
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _get(url, user_agent, etag=None):
    """(내용, ETag)를 돌려준다. etag를 줬는데 바뀌지 않았으면 내용은 None."""
    headers = {"User-Agent": user_agent}
    if etag:
        headers["If-None-Match"] = etag
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.read(), res.headers.get("ETag")
    except urllib.error.HTTPError as err:
        if err.code == 304:
            return None, etag
        raise


def _same_origin(url, origin):
    """주소의 방식과 호스트가 설정에 적힌 것과 똑같은지."""
    try:
        return isinstance(url, str) and bool(origin) and urllib.parse.urlsplit(url)[:2] == urllib.parse.urlsplit(origin)[:2]
    except ValueError:
        return False


class _StayAtOrigin(urllib.request.HTTPRedirectHandler):
    """다른 호스트로 넘기는 응답은 따라가지 않는다(3xx HTTPError가 난다)."""
    def __init__(self, origin):
        self.origin = origin

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, newurl) if _same_origin(newurl, self.origin) else None


def _get_image(url, user_agent, origin):
    """시세 항목 목록에 적힌 그림. 주소에 빈칸 같은 글자가 그대로 있으면 %로 바꿔 보낸다."""
    req = urllib.request.Request(urllib.parse.quote(url, safe="%/:?&=+,;@!$'()*~#[]"), headers={"User-Agent": user_agent})
    with urllib.request.build_opener(_StayAtOrigin(origin)).open(req, timeout=30) as res:
        return res.read()


def ninja_image(data, trim=0):
    """poe.ninja의 WebP를 풀어 (너비, 높이, 행). trim: 오른쪽·아래에서 잘라 낼 빈 띠(px, 설정 ninja_icons.trim). 그림이 108px 틀의
    왼쪽 위 104px에 들어 있어, 자르지 않으면 GGG 아이콘보다 조금 작게 대조된다(docs/recognition.md "poe.ninja 그림")."""
    from . import webp
    w, h, rows = webp.decode(data)
    trim = trim if 0 < trim < min(w, h) else 0
    return w - trim, h - trim, [row[:4 * (w - trim)] for row in rows[:h - trim]]


def _as_png(data, trim):
    """받은 그림을 PNG 바이트로. 풀지 못하면 빈 바이트(온전한 PNG가 아닌 것으로 다룬다)."""
    if _complete_png(data):
        return data
    try:
        return encode_png(*ninja_image(data, trim))
    except (OSError, ValueError):
        return b""


def fetch_leagues(cfg):
    """시세 사이트가 아는 리그 이름들. 첫 항목이 현재 챌린지 리그다. 요청 한 번."""
    data, _ = _get(cfg["league_list_url"], cfg["user_agent"])
    return [league["id"] for league in json.loads(data)]



_multi_icons = {}       # GameData.multi_icons가 읽은 것 하나


class GameData:
    def __init__(self, root):
        self.root = root
        self.icon_dir = os.path.join(root, datastate.ICONS)
        self.list_dir = os.path.join(root, datastate.LISTS)
        self.etags_path = os.path.join(root, datastate.LISTS, "etags.json")
        self.items_path = os.path.join(root, datastate.ITEMS)
        self.excluded_path = os.path.join(root, datastate.EXCLUDED)
        self.sigs_meta = os.path.join(root, datastate.SIGS_META)
        self.sigs_bin = os.path.join(root, datastate.SIGS_BIN)

    def icon_path(self, key):
        return os.path.join(self.icon_dir, key + ".png")

    def load_icon(self, key):
        return read_png(self.icon_path(key))

    def exists(self):
        return datastate.ready(self.root)

    # ---- 읽기

    def items(self):
        with open(self.items_path, encoding="utf-8") as f:
            return json.load(f)

    def names_by_icon(self):
        """{아이콘 키: [같은 아이콘을 쓰는 아이템들]}. 등급만 다른 아이템은 아이콘이 같다."""
        by_icon = {}
        for item in self.items():
            if item["icon"]:
                by_icon.setdefault(item["icon"], []).append(item)
        return by_icon

    def multi_icons(self, unit=64):
        """여러 칸짜리 시세 아이콘 {아이콘 키: (열, 행)}(multicell.cells_of_icon). 받아 둔 파일의 머리만 읽는다.
        파일이 수백 개라 프로세스에서 한 번만 읽고 기억한다(아이콘 폴더나 이름표가 바뀌면 다시)."""
        from .multicell import cells_of_icon
        stamp = (self.icon_dir, unit, *(os.stat(p).st_mtime_ns if os.path.exists(p) else None for p in (self.icon_dir, self.items_path)))
        if stamp in _multi_icons:
            return dict(_multi_icons[stamp])
        out = {}
        for key in self.names_by_icon():
            size = png_size(self.icon_path(key))
            cells = size and cells_of_icon(size, unit)
            if cells:
                out[key] = cells
        _multi_icons.clear()
        _multi_icons[stamp] = out
        return dict(out)

    def excluded(self):
        """보상에서 뺄 아이콘 {아이콘 키: {"kind", "ko", "en"}}. 아직 받지 않았으면 빈 것(빼지 않는다).
        시세 항목과 같은 아이콘은 빼지 않는다."""
        try:
            with open(self.excluded_path, encoding="utf-8") as f:
                icons = json.load(f)
        except (OSError, ValueError):
            return {}
        priced = self.names_by_icon()
        return {k: v for k, v in icons.items() if k not in priced}

    def excluded_kinds(self):
        """서명까지 있어 캡처에서 가려 볼 수 있는 뺄 종류들."""
        with open(self.sigs_meta, encoding="utf-8") as f:
            keys = set(json.load(f)["keys"])
        return {v["kind"] for k, v in self.excluded().items() if k in keys}

    def signatures(self, cell):
        """저장해 둔 아이콘 서명. 칸 크기가 달라졌으면 다시 계산해야 하므로 None."""
        with open(self.sigs_meta, encoding="utf-8") as f:
            meta = json.load(f)
        if meta["cell"] != cell or meta["variants"] != len(vision.VARIANTS):
            return None
        with open(self.sigs_bin, "rb") as f:
            blob = f.read()
        size = vision.COARSE * vision.COARSE * 4
        sigs, pos = {}, 0
        for key in meta["keys"]:
            sigs[key] = [blob[pos + i * size:pos + (i + 1) * size] for i in range(meta["variants"])]
            pos += size * meta["variants"]
        return sigs

    # ---- 갱신

    def price_list(self, cfg, category, log=print):
        """시세 항목 하나의 아이템 목록."""
        return self.price_table(cfg, category).get("items", [])

    def _price_name(self, league, category):
        return datastate.price_name(league, category), datastate.price_path(self.root, league, category)

    def price_file_time(self, league, category):
        """받아 둔 시세 파일의 수정 시각(ns). 없으면 None."""
        try:
            return os.stat(self._price_name(league, category)[1]).st_mtime_ns
        except OSError:
            return None

    def cached_price_table(self, league, category):
        """요청 없이 받아 둔 시세표와 그 파일을 받은(또는 바뀌지 않았음을 확인한) 시각. 없으면 None."""
        _, path = self._price_name(league, category)
        try:
            with open(path, encoding="utf-8") as f:
                table = json.load(f)
            at = os.path.getmtime(path)
        except (OSError, ValueError):
            return None
        return table, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at))

    def price_table(self, cfg, category):
        """시세 항목 하나의 시세표 전체(poe.ninja 응답). 받아 둔 것이 새것이면 요청하지 않고,
        다시 받을 때는 조건부로 요청한다."""
        league = cfg["league"]
        name, path = self._price_name(league, category)
        os.makedirs(self.list_dir, exist_ok=True)
        max_age = cfg["price_list_min_age_minutes"] * 60
        if not (os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age):
            etags = {}
            if os.path.exists(self.etags_path):
                with open(self.etags_path, encoding="utf-8") as f:
                    etags = json.load(f)
            url = cfg["price_list_url"].format(
                league=urllib.parse.quote(league), type=urllib.parse.quote(category)
            )
            time.sleep(cfg["price_list_delay_seconds"])
            data, etag = _get(url, cfg["user_agent"], etags.get(name) if os.path.exists(path) else None)
            if data is None:
                os.utime(path)          # 바뀌지 않았다: 받아 둔 것을 새것으로 친다
            else:
                _write_atomic(path, data)
                etags[name] = etag
                _write_atomic(self.etags_path, json.dumps(etags).encode("utf-8"))
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def update(self, cfg, log=print, progress=None, retry_failed_icons=True):
        """progress(글): 진행을 짧게 알린다(이름표, 시세 항목 k/K, 아이콘 n/N을 10% 단위로, 서명 계산).
        오버레이가 띄운 update-data는 이것을 옆 창에 보인다.
        아이콘 하나가 4xx(429 밖)면 그 아이콘만 건너뛰고 끝까지 받는다. 그 주소는 datastate.ICON_FAILS에 남기고,
        retry_failed_icons가 False면(자동 받기) 다시 요청하지 않는다. 429는 그대로 멈춘다(요청 제한)."""
        progress = progress or (lambda text: None)
        os.makedirs(self.icon_dir, exist_ok=True)
        os.makedirs(self.list_dir, exist_ok=True)
        ua, delay = cfg["user_agent"], cfg["request_delay_seconds"]

        log("이름표 받는 중...")
        progress("이름표")
        table, rows = {}, []
        raw_names = _get(cfg["name_table_url"], ua)[0]
        for line in raw_names.decode("utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if "refName" in row and "name" in row:
                    table.setdefault(row["refName"], row)
                    rows.append(row)

        items, missing, ninja = [], [], {}
        ninja_from, ninja_rule = datastate.ninja_categories(cfg), cfg.get("ninja_icons") or {}
        origin, trim = ninja_rule.get("origin"), ninja_rule.get("trim") or 0
        categories = cfg["price_categories"]
        for k, category in enumerate(categories, 1):
            progress(f"시세 항목 {k}/{len(categories)}")
            listed = self.price_list(cfg, category, log)
            log(f"시세 항목 {category}: {len(listed)}종")
            for entry in listed:
                row = table.get(entry["name"])
                if row is None:
                    missing.append(entry["name"])
                    continue
                icon_url = row.get("icon", "")
                key = _icon_key(icon_url)
                if not key and category in ninja_from and _same_origin(entry.get("image"), origin):
                    icon_url = entry["image"]
                    key = _icon_key(icon_url)
                    ninja[key] = icon_url
                items.append({
                    "id": entry["id"], "category": category, "en": entry["name"], "ko": row["name"],
                    "icon": key, "icon_url": icon_url if key else None,
                })
        if missing:
            log(f"이름표에 없는 아이템 {len(missing)}종은 건너뜀: {', '.join(missing[:5])}")

        urls = {i["icon"]: i["icon_url"] for i in items if i["icon"]}
        excluded = {}
        for kind, row in excluded_rows(rows, cfg.get("exclude_items")):
            key = _icon_key(row.get("icon"))
            if key and key not in urls:         # 시세 항목과 아이콘이 같으면 빼지 않는다(보상을 잃는 것보다 모름이 낫다)
                excluded.setdefault(key, {"kind": kind, "ko": row["name"], "en": row["refName"], "url": row["icon"]})
        kinds = [v["kind"] for v in excluded.values()]
        if kinds:
            log("보상에서 뺄 아이템의 아이콘 " + ", ".join(f"{k} {kinds.count(k)}개" for k in dict.fromkeys(kinds)))
        urls.update((k, v["url"]) for k, v in excluded.items())
        fails = {u: v for u, v in datastate.read_icon_failures(self.root).items() if u in urls.values()}
        todo = [k for k in urls if not _is_complete_png_file(self.icon_path(k))
                and (retry_failed_icons or urls[k] not in fails)]
        shut = []           # 이 PC가 WebP를 열지 못하면 받아도 쓸 수 없으므로 요청하지 않는다
        if any(k in ninja for k in todo):
            from . import webp
            if not webp.available():
                shut = [k for k in todo if k in ninja]
                todo = [k for k in todo if k not in ninja]
        if ninja:
            log(f"이름표에 그림이 없어 시세 사이트의 그림을 쓰는 아이템 {len(ninja)}개")
        log(f"아이콘 {len(urls)}개 중 새로 받을 것 {len(todo)}개"
            + (f"(전에 받지 못한 {len(fails)}개는 자동으로는 다시 요청하지 않음)" if fails and not retry_failed_icons else ""))
        step = max(1, -(-len(todo) // 10))     # 10% 단위(올림)
        try:
            for n, key in enumerate(todo, 1):
                if n == 1 or n % step == 0:
                    progress(f"아이콘 {n}/{len(todo)}")
                time.sleep(delay)
                try:
                    data = _as_png(_get_image(urls[key], ua, origin), trim) if key in ninja else _get(urls[key], ua)[0]
                except urllib.error.HTTPError as err:
                    if 300 <= err.code < 500 and err.code != 429:       # 3xx: 다른 호스트로 넘겨 따라가지 않음(_StayAtOrigin)
                        fails[urls[key]] = {"code": err.code, "at": time.strftime("%Y-%m-%d %H:%M")}
                        log(f"  아이콘을 받지 못해 건너뜀({err.code}): {urls[key]}")
                        continue
                    raise
                fails.pop(urls[key], None)
                if not _complete_png(data):
                    log(f"  온전한 그림이 아니라 건너뜀: {urls[key]}")
                    continue
                _write_atomic(self.icon_path(key), data)
                if n % 100 == 0:
                    log(f"  {n}/{len(todo)}")
        finally:
            datastate.write_icon_failures(self.root, fails)
        lacking = sum(1 for k in urls if not _is_complete_png_file(self.icon_path(k)))

        _write_atomic(self.items_path, json.dumps(items, ensure_ascii=False).encode("utf-8"))
        progress("아이콘 서명 계산")
        self.build_signatures(cfg["inventory_grid"]["pitch"], log, excluded)
        # 맨 끝에 쓴다: 이 파일이 있으면 자동 받기가 다시 나가지 않으므로(datastate.missing) 도중에 끊기면 없어야 한다
        _write_atomic(self.excluded_path, json.dumps(excluded, ensure_ascii=False).encode("utf-8"))
        kinds_asked = sorted({r["kind"] for r in cfg.get("exclude_items") or ()})
        _write_atomic(os.path.join(self.root, datastate.EXCLUDED_KINDS), json.dumps(kinds_asked).encode("utf-8"))
        _write_atomic(os.path.join(self.root, datastate.NINJA), json.dumps(ninja_from).encode("utf-8"))
        log(f"완료: 아이템 {len(items)}종" + (f", 아이콘 {lacking}개 못 받음(그 아이템은 '모름')" if lacking else "")
            + (f". 그중 {len(shut)}개는 이 PC에 WebP를 여는 기능(Microsoft Store의 'WebP 이미지 확장')이 없어 요청하지 않음" if shut else ""))

    def build_signatures(self, pitch, log=print, excluded=None):
        """excluded: 뺄 아이콘 키들(받는 중이라 아직 저장하지 않은 것). None이면 저장된 것."""
        cell = round(pitch)
        keys, blob = [], bytearray()
        started = time.perf_counter()
        for key in sorted({*self.names_by_icon(), *(self.excluded() if excluded is None else excluded)}):
            if not _is_complete_png_file(self.icon_path(key)):
                continue    # 받지 못한 아이콘. 다음 update-data에서 다시 받는다(자동으로 받는 까닭에는 넣지 않음)
            w, h, rows = self.load_icon(key)
            if w != h:      # 한 칸짜리가 아닌 아이콘은 대상이 아니다
                continue
            for sig in vision.icon_signatures(rows, w, h, cell):
                blob += sig
            keys.append(key)
        _write_atomic(self.sigs_bin, bytes(blob))
        meta = {"cell": cell, "variants": len(vision.VARIANTS), "keys": keys}
        _write_atomic(self.sigs_meta, json.dumps(meta).encode("utf-8"))
        log(f"아이콘 서명 {len(keys)}개 계산 ({time.perf_counter() - started:.1f}초)")
