"""통계 화면을 고칠 수 있게 여는 작은 서버(docs/web-api.md "편집 서버").

- 이 PC 안에서만 열린다: 127.0.0.1에만 묶고, 포트는 운영체제가 고른 빈 포트다. 표준 라이브러리 http.server.
- 화면 파일(web/의 index.html, style.css, api.js, app.js, edit.js)과 /api/...를 내준다. 응답 모양은 webdata.Builder가
  만드는 정적 화면과 같고, 판 상세에 보상 줄(rewards)이 더 있다.
- 막는 것(docs/web-api.md "API를 붙일 때 파이썬 쪽에서 할 일" 1)
  - 모든 요청: Host가 127.0.0.1:<포트>나 localhost:<포트>가 아니면 403(DNS 재바인딩).
  - GET이 아닌 요청: Origin이 자기 출처이거나(없으면 Sec-Fetch-Site: same-origin), X-Tracker-Token이 켤 때마다 바뀌는
    토큰과 같아야 한다. 아니면 403. 토큰은 index.html의 <meta>에만 심는다(다른 사이트는 HTML을 읽지 못한다).
  - CORS 헤더를 붙이지 않는다. 화면은 다른 사이트의 틀(frame) 안에 들어가지 않는다(frame-ancestors 'none').
- [숫자 알려 주기](docs/recognition.md "기준 모양 만들기"): GET /api/marks(상태), /api/marks/cells(물어볼 칸), /api/marks/work(계산 진행),
  POST /api/marks/make(답으로 만들고 문제가 없으면 데이터 폴더 marks/에 저장), /api/marks/delete,
  /api/marks/without(그 칸 크기를 '모양 없이 분석'으로 고르거나 끔. settings.json에 남고 분석은 다음 stats가 한다).
  기록(DB)은 읽기만 한다.
- 밖으로 요청을 보내지 않는다. 시세는 stats가 받아 둔 파일만 쓴다(통계를 만든 그 시세).
- 저절로 꺼진다: 화면은 닫힐 때 /api/bye를 보낸다. 열린 화면이 더 없고 LEAVE_SECONDS 동안 요청도 없으면 끈다(새로 고침이면 곧
  요청이 온다). 닫힌 것을 듣지 못한 때를 위해 화면은 1분마다 /api/ping을 보내고, 요청이 idle_seconds(기본 10분) 동안 없으면 끈다.
  다만 닫힌다고 알리지 않은 화면이 있고 통계 창이 떠 있으면 끄지 않는다(오래 가려진 창은 브라우저가 멈춰 ping이 끊길 수 있다).
- 창을 열어 둔 채 게임을 하면 watch가 새 판과 캡처를 적는다. 보이는 화면의 ping 때만 DB가 바뀌었는지 보고(PRAGMA data_version),
  바뀐 묶음만 다시 읽어 rev를 올린다. 화면은 rev가 바뀌면 다시 그린다. 캡처 분석과 시세 받기는 하지 않는다(stats만 한다).
  화면의 [편집 끝내기]나 콘솔의 Ctrl+C로도 끈다. 할 일이 없을 때는 30초마다 한 번 깨어 시간만 본다.
- 요청은 한 번에 하나씩 처리한다. 연결마다 읽기·쓰기 시간 제한(request_timeout, 기본 5초)을 둬서, 연결만 하고 요청을
  보내다 멈춘 연결은 끊고 다음 요청과 저절로 꺼짐으로 넘어간다. 연결 하나에 요청 하나(HTTP/1.0, keep-alive 없음).
- watch가 같은 DB에 쓰고 있을 수 있다. 편집 하나는 짧은 트랜잭션 하나이고 busy timeout(10초)으로 기다린다(edits.py).
"""
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from . import regexes, webdata
from .edits import EditError, Editor

# 내주는 화면 파일: 정적 화면이 복사하는 파일(webdata.WEB_FILES) 모두와 편집 화면(edit.js). 정적 화면에 파일이 늘면
# 여기도 따라 는다(리뷰 #36: 옵션 분석 파일이 빠졌던 것)
PAGES = dict({"/": "index.html", "/index.html": "index.html", "/edit.js": "edit.js"},
             **{f"/{name}": name for name in webdata.WEB_FILES})
ICON = "/icon.png"       # 창·탭의 아이콘. 파일이 아니라 트레이와 같은 그림을 그려서 준다
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".png": "image/png"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self';"
       " base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MAX_BODY = 64 * 1024
IDLE_SECONDS = 600
LEAVE_SECONDS = 15      # 마지막 화면이 닫힌 뒤 새로 고침을 기다리는 시간
MAX_PAGES = 50          # 기억하는 열린 화면 수
# 연결 하나에서 다음 데이터가 올 때까지(받기), 응답을 다 보낼 때까지(보내기) 기다리는 시간(초). 넘으면 응답 없이 끊는다.
# 잰 것(docs/web-api.md "멈춘 연결"): 브라우저의 정상 요청은 연결 뒤 16ms 안에 요청 줄이, 머리와 본문은 1ms 안에 왔다
# (CPU를 코어 수의 두 배로 바쁘게 한 때 포함). 느린 PC와 잠깐 멈추는 때를 넉넉히 보고 5초. 멈춘 연결 하나가 다음 요청을
# 늦추는 것도 이만큼이다
REQUEST_TIMEOUT = 5.0
OPS = {     # 화면이 보내는 op -> (Editor 메서드, 받는 값)
    "batch.add": ("batch_add", ("league", "started_at", "closed_at")),
    "batch.name": ("batch_name", ("batch", "name")),            # 묶음 이름(None이나 빈 글이면 지움)
    "batch.delete": ("batch_delete", ("batch",)),
    "tablet.attach": ("tablet_attach", ("batch", "tablet", "text")),
    "tablet.detach": ("tablet_detach", ("tablet",)),
    "run.add": ("run_add", ("batch", "area", "started_at", "seconds", "died")),
    "run.delete": ("run_delete", ("run",)),
    "run.move": ("run_move", ("run", "batch")),
    "run.seconds": ("run_seconds", ("run", "seconds")),
    "run.died": ("run_died", ("run", "died")),                 # 사망 표시(true/false)
    "run.master": ("run_master", ("run", "master")),            # 판의 대가(None이면 모름)
    "runs.master": ("runs_master", ("batch", "master")),        # 묶음의 판 모두의 대가
    "reward.add": ("reward_add", ("run", "category", "item_id", "count")),
    "reward.count": ("reward_count", ("reward", "count")),
    "reward.item": ("reward_item", ("reward", "category", "item_id", "count")),
    "reward.delete": ("reward_delete", ("reward",)),
    # 모름 칸 몰아 정리('모름 칸' 탭): 여러 줄을 편집 하나로
    "rewards.item": ("rewards_item", ("rewards", "category", "item_id", "count")),
    "rewards.count": ("rewards_count", ("counts",)),
    "rewards.delete": ("rewards_delete", ("rewards",)),
    "undo": ("undo", ("edit",)),
}


PAGE_ID = re.compile(r"[0-9a-z]{8,40}")


class BadRequest(Exception):
    """GET의 값이 틀렸다(400). 메시지는 화면에 그대로 보인다."""


class Builder(webdata.Builder):
    """캡처 이미지 주소를 /api/captures/<id>/image로(주소에서 파일 이름을 받지 않는다)."""

    def capture_view(self, c):
        view = super().capture_view(c)
        view["image_url"] = f"/api/captures/{c['id']}/image"
        return view


class Site:
    """화면에 줄 응답. 묶음 요약은 켤 때 한 번 모두 만들고, 편집한 묶음만 다시 만든다. 묶음·판 상세는 요청 때 그 묶음
    하나만 읽어 만든다."""

    def __init__(self, db, builder, generated_at, marks=None, received=None):
        """marks: [숫자 알려 주기] 화면의 일(marks_learn.Desk). 없으면 그 화면은 상태만 보인다.
        received: 받아 둔 시세(pricing.ReceivedPrices). 기록을 다시 읽을 때마다 바뀌었는지 본다. 없으면 builder의 시세 그대로."""
        self.db = db
        self.builder = builder
        self.generated_at = generated_at
        self.marks = marks
        self.received = received
        self.summaries = {}         # 묶음 id -> (리그, 요약)
        self.run_batch = {}         # 판 id(글) -> 묶음 id
        self._options = None        # 옵션 분석 {리그: 응답}. 처음 열 때 계산하고, 편집하면 버린다
        self._unknown = {}          # 모름 칸 몰아 보기(리그별). 옵션 분석과 같게 편집하면 버린다
        self._version = None        # DB를 마지막으로 본 때(PRAGMA data_version)와 그때의 묶음마다의 모습(_marks)
        self._marks_seen = {}
        self._sigs = {}             # 모름 칸의 그림 서명(unknown_cells). 편집해도 그대로 쓴다(그림은 바뀌지 않는다)
        self.catch_up()
        self.refresh()

    def _batch_marks(self):
        """묶음마다의 모습(판·캡처·서판의 수와 상태). 다르면 그 묶음이 바뀐 것이다."""
        out = {}
        for sql in (
                "SELECT id, closed_at, name FROM batches",
                "SELECT batch_id, MAX(id), TOTAL(seconds), GROUP_CONCAT(status || deaths || IFNULL(died, '') || IFNULL(master, '') || "
                "(waystone IS NULL)) FROM runs GROUP BY batch_id",
                "SELECT r.batch_id, COUNT(*), MAX(c.taken_at), TOTAL(c.analyzed_at IS NOT NULL), TOTAL(c.unknown)"
                " FROM captures c JOIN runs r ON r.id = c.run_id GROUP BY r.batch_id",
                "SELECT batch_id, COUNT(*), MAX(id) FROM tablets WHERE batch_id IS NOT NULL GROUP BY batch_id"):
            for bid, *rest in self.db.execute(sql):
                out.setdefault(bid, []).append(rest)
        return out

    def catch_up(self):
        """다른 프로세스(watch)가 DB를 바꿨으면 바뀐 묶음만 다시 읽는다. 화면에 보일 것이 바뀌었으면 True.
        이 서버의 편집은 data_version을 바꾸지 않고, 편집한 묶음은 이미 다시 만들었다."""
        version = self.db.execute("PRAGMA data_version").fetchone()[0]
        if version == self._version:
            return False
        marks = self._batch_marks()
        changed = {bid for bid in marks.keys() | self._marks_seen.keys() if marks.get(bid) != self._marks_seen.get(bid)}
        first, self._version, self._marks_seen = self._version is None, version, marks
        if first or not changed:
            return False
        self.refresh(changed)
        return True

    def refresh(self, bids=None):
        """bids: 다시 만들 묶음 id들. None이면 모두. 옵션 분석과 모름 칸은 리그 전체를 보는 계산이라 통째로 버린다.
        새 분류의 보상이 생겼거나 시세 파일이 바뀌었으면 시세를 다시 읽고 모두 다시 만든다(요약에 가치가 들어 있다)."""
        self._options = None
        self._unknown = {}
        basis = self.received.changed() if self.received is not None else None
        if basis is not None:
            self.builder.use_basis(basis)
            bids = None
        if bids is None:        # 모두: 판 번호를 한 번만 훑어 묶음마다 넘긴다(webdata.write_site와 같은 방법)
            self.summaries.clear()
            self.run_batch.clear()
            ids = dict(self.builder.run_ids_by_batch())
            for batch in self.builder.batches():
                self._put(batch, ids.get(batch["id"], []))
            return
        else:
            wanted = {int(b) for b in bids if b is not None}
            for bid in wanted:
                self.summaries.pop(bid, None)
            self.run_batch = {k: v for k, v in self.run_batch.items() if v not in wanted}
            heads = [b for b in self.builder.batches() if b["id"] in wanted]
        for batch in heads:
            self._put(batch)

    def _put(self, batch, run_ids=None):
        summary, _, runs = self.builder.batch_files(batch, run_ids)
        self.summaries[batch["id"]] = (batch["league"], summary)
        for rid in runs:
            self.run_batch[rid] = batch["id"]

    def index(self):
        lists = {}
        for bid in sorted(self.summaries):
            league, summary = self.summaries[bid]
            lists.setdefault(league or "", (league, []))[1].append(summary)
        return self.builder.index(lists, self.run_batch)

    def leagues(self):
        out = dict(self.index()["leagues"], generated_at=self.generated_at)
        if self.marks is not None:      # 기준 모양을 만들거나 지우면 바뀌므로 그때그때(캡처 표의 격자만 훑는다)
            out["marks"] = self.marks.status()
        return out

    def batches(self, league):
        data = self.index()
        if league is None:
            league = data["leagues"]["current"]
        return data["batches"].get(league) or {"league": league, "prices": data["empty_prices"], "batches": [],
                                                "masters": self.builder.masters}

    def _head(self, bid):
        return next((b for b in self.builder.batches() if b["id"] == bid), None)

    def batch(self, bid):
        head = self._head(bid)
        return self.builder.batch_files(head)[1] if head else None

    def run(self, rid):
        bid = self.run_batch.get(str(rid))
        head = self._head(bid) if bid is not None else None
        return self.builder.batch_files(head)[2].get(str(rid)) if head else None

    def options(self, league):
        """옵션 분석(docs/web-api.md "옵션 분석"). 정적 화면의 options.js 한 리그 몫과 같은 모양
        (webdata.write_options, api.js의 optionsResponse). 처음 요청할 때 계산해 두고 편집하면 버린다."""
        from . import options_report
        if self._options is None:
            b = self.builder
            self._options = {name: dict(rep, league=name, prices=b.prices(name or None))
                             for name, rep in options_report.build(b.db, b.basis, b.min_unit).items()}
        data = self.index()
        if league is None:
            league = data["leagues"]["current"]
        body = self._options.get(league) or {
            "league": league, "prices": data["empty_prices"], "priced": False, "unanalyzed_runs": 0, "options": [],
            "combos": [], "by_master": [], "all": None, "waystone_registered": None}
        return dict(body, settings=options_report.settings(), generated_at=self.generated_at,
                    masters=self.builder.masters)

    def unknown(self, league):
        """모름 칸 몰아 보기(docs/web-api.md "모름 칸 몰아 보기"). 정적 화면의 unknown.js 한 리그 몫과 같은 모양.
        그림 서명은 stats가 남긴 캐시(cell_sigs 표)를 읽기만 하고, 없는 것은 메모리에서만 낸다(GET은 쓰지 않는다)."""
        from . import unknown_cells
        if league is None:
            league = self.builder.current
        if league not in self._unknown:
            b = self.builder
            self._unknown[league] = unknown_cells.build(self.db, league, b.capture_view, b.captures_dir, self._sigs)
        return dict(self._unknown[league], generated_at=self.generated_at)

    def deaths(self, league):
        """사망한 판과 경로석 옵션별 사망률(docs/web-api.md "사망한 판"). 정적 화면의 deaths.js 한 리그 몫과 같은 모양."""
        from . import deaths_report
        if league is None:
            league = self.builder.current
        got = deaths_report.build(self.db, league).get(league) or deaths_report.empty(league)
        return dict(got, generated_at=self.generated_at, masters=self.builder.masters)

    def tablets(self, league):
        """이 리그에서 등록한 적 있는 서판(같은 서판은 하나만, 최근 것부터). 묶음에 붙이기에서 고른다."""
        out, seen = [], set()
        for tid, bid, key, info in self.db.execute(
                "SELECT id, batch_id, same_key, info FROM tablets WHERE league IS ? ORDER BY id DESC",
                (league or None,)):
            if key in seen:
                continue
            seen.add(key)
            name = self.summaries[bid][1]["name"] if bid in self.summaries else None
            out.append(dict(webdata.tablet_view(webdata._info(info), tid), batch_id=bid, batch_name=name))
            if len(out) >= 100:
                break
        return out


class Server(HTTPServer):
    allow_reuse_address = False

    def __init__(self, site, editor, web_dir, captures_dir, token=None, idle_seconds=IDLE_SECONDS, clock=time.monotonic,
                 log=print, request_timeout=REQUEST_TIMEOUT, port=None, view="", leave_seconds=LEAVE_SECONDS,
                 window_open=lambda: False, regexes=None, answers=None):
        """port: 전에 쓰던 포트. 비어 있으면 다시 쓰고(떠 있는 통계 창이 새 서버를 그대로 쓴다), 아니면 빈 포트를 새로 고른다.
        view: 전 서버의 화면이 이 서버로 넘어오며 옮겨 갈 화면. window_open(): 통계 창이 떠 있는지(끄기 직전에만 부른다).
        regexes: 정규식 목록(regexes.Book). 없으면 그 화면은 비어 있다.
        answers: 사용자가 답한 그림들(remember.Book). 없으면 그 화면은 비어 있다."""
        port = port if type(port) is int and 1024 <= port <= 65535 else 0
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError:
            if not port:
                raise
            super().__init__(("127.0.0.1", 0), Handler)
        self.id = secrets.token_hex(8)      # 화면이 서버가 바뀐 것을 알아보는 표시. 비밀이 아니다
        self.view = view
        self.leave_seconds = leave_seconds
        self.window_open = window_open
        self.regexes = regexes      # regexes.Book 또는 None(모듈 이름과 같으므로 이 안에서는 모듈을 쓰지 않는다)
        self.answers = answers
        self.rev = 0                        # 다른 프로세스가 기록을 바꿔 다시 읽은 횟수
        self.pages = {}                     # 열린 화면의 표시 -> 마지막으로 들은 때
        self._icon = None
        self.site = site
        self.editor = editor
        self.web_dir = web_dir
        self.captures_dir = captures_dir
        self.token = token or secrets.token_urlsafe(24)
        self.idle_seconds = idle_seconds
        self.request_timeout = request_timeout      # 시험에서 줄인다
        self.clock = clock
        self.log = log
        self.last_seen = clock()
        self.requests = 0       # 받은 요청 수. 시계는 눈금이 굵어(15ms) 잇따른 요청을 가르지 못한다
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.port = self.server_address[1]
        self.hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        self.origins = {f"http://{h}" for h in self.hosts}

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/"

    def page(self):
        """index.html: 모의 데이터 줄 대신 토큰과 edit.js."""
        self.look()         # 새로 고침(F5)이면 그 사이의 기록까지 보인다
        with open(os.path.join(self.web_dir, "index.html"), encoding="utf-8") as f:
            page = f.read()
        return webdata.fill_slot(page, f'<meta name="tracker-edit-token" content="{self.token}">\n'
                                       f'<meta name="tracker-server" content="{self.id}">\n'
                                       f'<meta name="tracker-rev" content="{self.rev}">\n'
                                       '<script src="edit.js"></script>')

    def heard(self):
        self.last_seen = self.clock()
        self.requests += 1

    def icon(self):
        if self._icon is None:
            self._icon = webdata.icon_png()
        return self._icon

    def look(self):
        if self.site.catch_up():
            self.rev += 1

    def ping(self, page, server, look):
        """화면이 살아 있다고 알림. look: 화면이 보이는 중이라 기록이 바뀌었는지도 본다(가려진 동안에는 보지 않는다). 전 서버의 화면(server가 다름)은 곧 다시 읽으므로 세지 않는다."""
        if server == self.id and PAGE_ID.fullmatch(page) and (page in self.pages or len(self.pages) < MAX_PAGES):
            self.pages[page] = self.clock()
        if look:
            self.look()
        return {"ok": True, "server": self.id, "view": self.view, "rev": self.rev}

    def _hidden_window(self):
        """닫힌다고 알리지 않은 화면이 있고 통계 창이 떠 있는지."""
        try:
            return bool(self.pages) and bool(self.window_open())
        except OSError:
            return False

    def bye(self, page):
        """화면이 닫힘(새로 고침도 같다). 남은 화면이 없으면 leave_seconds 뒤에 한 번 보고 끈다."""
        self.pages.pop(page, None)
        timer = threading.Timer(self.leave_seconds, self._left, (self.requests,))
        timer.daemon = True
        timer.start()

    def _left(self, requests):
        with self.lock:
            now = self.clock()
            quiet = self.requests == requests and not any(now - t <= self.idle_seconds for t in self.pages.values())
        if quiet and not self.stopped.is_set() and not self._hidden_window():
            self.log("[편집 서버] 통계 화면이 닫혀 끕니다.")
            self.stop()

    def watch_idle(self, every=30):
        """요청이 idle_seconds 동안 없으면 끈다. every초마다 한 번 깨어 시간만 본다(따로 스레드에서)."""
        while not self.stopped.wait(every):
            if self.clock() - self.last_seen > self.idle_seconds:
                if self._hidden_window():
                    self.last_seen = self.clock()       # 다음은 또 idle_seconds 뒤에 본다
                    continue
                self.log(f"[편집 서버] {self.idle_seconds // 60}분 동안 화면에서 요청이 없어 끕니다.")
                self.stop()

    def stop(self):
        if not self.stopped.is_set():
            self.stopped.set()
            threading.Thread(target=self.shutdown, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server_version = "poe2-tracker"
    sys_version = ""

    def setup(self):
        """연결마다 시간 제한(Server.request_timeout)을 건다. 연결만 하고 아무것도 보내지 않거나, 머리나 본문을 보내다
        멈추면 그 연결을 기다리느라 서버 전체(다음 요청, 저절로 꺼짐)가 묶였다. 받기는 recv 한 번마다, 보내기는 응답
        전체에 걸린다. 넘으면 BaseHTTPRequestHandler.handle_one_request가 TimeoutError를 받아 응답 없이 연결을 닫고
        다음 연결로 넘어간다. 정상 요청의 처리와 응답은 그대로다."""
        self.timeout = self.server.request_timeout
        super().setup()

    def log_message(self, fmt, *args):     # 요청마다 줄을 찍지 않는다
        pass

    # ---- 응답

    def _send(self, status, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status, message):
        self._send(status, {"error": message})

    def _host_ok(self):
        return self.headers.get("Host", "") in self.server.hosts

    def _write_ok(self):
        origin = self.headers.get("Origin")
        same = origin in self.server.origins if origin else self.headers.get("Sec-Fetch-Site") == "same-origin"
        token = self.headers.get("X-Tracker-Token", "")
        return same and hmac.compare_digest(token.encode("utf-8"), self.server.token.encode("utf-8"))

    # ---- GET

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._host_ok():
            return self._error(403, "허용하지 않는 주소입니다.")
        self.server.heard()
        url = urlsplit(self.path)
        path, query = url.path, parse_qs(url.query, keep_blank_values=True)   # 리그가 없는 기록은 league=""
        try:
            with self.server.lock:
                return self._get(path, query)
        except BadRequest as err:
            return self._error(400, str(err))
        except (sqlite3.Error, OSError, ValueError) as err:
            self.server.log(f"[편집 서버] {path}: {err}")
            return self._error(500, f"기록을 읽지 못했습니다: {err}")

    def _get(self, path, query):
        site = self.server.site
        if path in PAGES:
            name = PAGES[path]
            if name == "index.html":
                return self._send(200, self.server.page(), TYPES[".html"])
            with open(os.path.join(self.server.web_dir, name), "rb") as f:
                return self._send(200, f.read(), TYPES[os.path.splitext(name)[1]])
        if path == ICON:
            return self._send(200, self.server.icon(), TYPES[".png"])
        if path == "/api/ping":
            return self._send(200, self.server.ping(query.get("page", [""])[0], query.get("server", [""])[0],
                                                    query.get("look") == ["1"]))
        if path == "/api/leagues":
            return self._send(200, site.leagues())
        if path == "/api/batches":
            return self._send(200, site.batches(query["league"][0] if "league" in query else None))
        if path == "/api/options":
            return self._send(200, site.options(query["league"][0] if "league" in query else None))
        if path == "/api/deaths":
            return self._send(200, site.deaths(query["league"][0] if "league" in query else None))
        if path == "/api/unknown":
            return self._send(200, site.unknown(query["league"][0] if "league" in query else None))
        if path == "/api/tablets":
            return self._send(200, {"tablets": site.tablets(query.get("league", [""])[0])})
        if path in ("/api/marks", "/api/marks/cells", "/api/marks/work"):
            if site.marks is None:
                return self._error(404, "이 서버에서는 숫자를 익힐 수 없습니다.")
            if path == "/api/marks":
                return self._send(200, site.marks.status())
            if path == "/api/marks/work":
                return self._send(200, self._work(site))
            cell = query.get("cell", [""])[0]
            if cell and not re.fullmatch(r"[1-9][0-9]{0,2}", cell):
                return self._error(400, "칸 크기를 읽지 못했습니다.")
            return self._send(200, site.marks.cells(int(cell) if cell else None))
        if path == "/api/items":
            try:
                return self._send(200, {"items": self.server.editor.search_items(query.get("q", [""])[0][:50])})
            except EditError as err:
                return self._error(409, str(err))
        if path == "/api/regexes":
            try:
                return self._send(200, {"items": self.server.regexes.items() if self.server.regexes else []})
            except regexes.RegexError as err:
                return self._error(500, str(err))
        if path == "/api/answers":
            return self._send(200, {"items": self.server.answers.items() if self.server.answers else []})
        m = re.fullmatch(r"/api/answers/([1-9][0-9]{0,15})/image", path)
        if m:
            image = self.server.answers.image(int(m.group(1))) if self.server.answers else None
            return self._send(200, image, TYPES[".png"]) if image else self._error(404, "그 그림이 없습니다.")
        if path == "/api/edits":
            return self._send(200, {"edits": self.server.editor.list_edits()})
        m = re.fullmatch(r"/api/(batches|runs)/([1-9][0-9]{0,15})", path)
        if m:
            got = site.batch(int(m.group(2))) if m.group(1) == "batches" else site.run(int(m.group(2)))
            if got is None:
                return self._error(404, f"{'묶음' if m.group(1) == 'batches' else '판'} {m.group(2)}을(를) 찾지 못했습니다.")
            return self._send(200, got)
        m = re.fullmatch(r"/api/captures/([1-9][0-9]{0,15})/image", path)
        if m:
            return self._image(int(m.group(1)))
        return self._error(404, "없는 주소입니다.")

    @staticmethod
    def _work(site):
        """숫자를 익힌 뒤의 계산(learnwork.Work). 끝났으면 묶음을 새로 만든다(새 분류의 보상이 생겼으면 시세도 다시 읽는다)."""
        work = site.marks.work
        if work is None:
            return {"state": "idle", "done": 0, "total": 0}
        view = work.view()
        if view["state"] != "running" and work.fresh:
            work.fresh = False
            site.refresh()
        return view

    def _image(self, cid):
        """기록에 있는 캡처 id로만, 캡처 폴더 안의 파일만."""
        row = self.server.site.db.execute("SELECT image FROM captures WHERE id=? AND source IS NULL", (cid,)).fetchone()
        name = os.path.basename(row[0] or "") if row else ""
        base = os.path.realpath(self.server.captures_dir)
        full = os.path.realpath(os.path.join(base, name)) if name else ""
        if not name or os.path.dirname(full) != base or not os.path.isfile(full):
            return self._error(404, "캡처 이미지가 없습니다.")
        with open(full, "rb") as f:
            return self._send(200, f.read(), TYPES[".png"])

    # ---- POST

    def _read_body(self):
        """요청 본문(Content-Length만큼). 크기가 없거나 숫자가 아니거나 0이거나 MAX_BODY(정규식은 regexes.MAX_BODY)를 넘으면 읽지 않고 None.

        어떤 응답을 하든 답하기 전에 부른다. 읽지 않은 본문을 남기고 연결을 닫으면(또는 본문이 닫은 뒤에 오면)
        Windows가 RST를 보내고, 받는 쪽은 이미 받은 응답까지 잃는다(ConnectionAbortedError, WinError 10053).
        http.client와 브라우저는 머리와 본문을 따로 보낼 수 있어, 403·404·415나 끄기 응답이 가끔 사라졌다
        (화면의 [편집 끝내기]는 "연결하지 못했습니다"를 보일 수 있었다).
        본문이 Content-Length보다 적게 오고 멈추면 request_timeout 뒤에 끊는다(setup)."""
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if not 0 < size <= (regexes.MAX_BODY if urlsplit(self.path).path == "/api/regexes" else MAX_BODY):
            return None
        return self.rfile.read(size)

    def do_POST(self):
        raw = self._read_body()
        if not self._host_ok() or not self._write_ok():
            return self._error(403, "허용하지 않는 요청입니다.")
        self.server.heard()
        path = urlsplit(self.path).path
        if path == "/api/shutdown":
            self.server.log("[편집 서버] 끄기를 부탁받아 끕니다(화면의 [편집 끝내기], 새 통계, 프로그램 끝내기).")
            self.server.stop()      # 답보다 먼저: 끝나는 watch는 답을 오래 기다리지 않아, 답을 쓰다 끊겨도 꺼져야 한다
            return self._send(200, {"ok": True, "message": "편집 서버를 껐습니다. 이 창은 닫아도 됩니다."})
        if path not in ("/api/edit", "/api/bye", "/api/marks/make", "/api/marks/delete", "/api/marks/without", "/api/regexes",
                        "/api/answers/forget", "/api/answers/restore"):
            return self._error(404, "없는 주소입니다.")
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._error(415, "JSON으로 보내세요.")
        if raw is None:
            return self._error(413, "한 번에 보낸 글이 너무 큽니다. 나눠서 넣으세요." if path == "/api/regexes" else "요청이 너무 큽니다.")
        try:
            body = json.loads(raw)
        except ValueError:
            return self._error(400, "요청을 읽지 못했습니다.")
        if path == "/api/bye":
            with self.server.lock:
                self.server.bye(str(body.get("page")) if isinstance(body, dict) else "")
            return self._send(200, {"ok": True})
        if path == "/api/regexes":
            return self._regexes(body)
        if path in ("/api/answers/forget", "/api/answers/restore"):
            return self._forget(body, path.endswith("restore"))
        if path != "/api/edit":
            return self._marks(path, body)
        if not isinstance(body, dict) or body.get("op") not in OPS:
            return self._error(400, "모르는 편집입니다.")
        method, names = OPS[body["op"]]
        if "master" in names and "master" not in body:      # null은 '모름으로'라는 뜻이라 빠진 것과 가른다
            return self._error(400, "대가(master)가 없습니다.")
        if "name" in names and "name" not in body:          # 같은 까닭: null은 '이름 지우기'
            return self._error(400, "이름(name)이 없습니다.")
        args = {n: body.get(n) for n in names}
        rename = {"batch": "bid", "run": "run_id", "reward": "reward_id", "tablet": "tablet_id", "edit": "edit_id"}
        args = {rename.get(k, k): v for k, v in args.items()}
        if method == "tablet_attach" and args.get("tablet_id") in (None, ""):
            args["tablet_id"] = None
        try:
            with self.server.lock:
                started = time.perf_counter()
                result = getattr(self.server.editor, method)(**args)
                self.server.site.refresh(result.get("batches") or [])
                result["ms"] = round((time.perf_counter() - started) * 1000, 1)
        except EditError as err:
            return self._error(409, str(err))
        except sqlite3.OperationalError as err:     # watch가 오래 쓰는 중(busy timeout 넘김) 등
            return self._error(503, f"기록을 고치지 못했습니다(잠시 뒤 다시): {err}")
        self.server.log(f"[편집] {body['op']}: {result['message']} ({result['ms']}ms)")
        return self._send(200, result)

    def _forget(self, body, back=False):
        """[답한 그림] 지우기와 방금 지운 것 되돌리기(back). 기록(보상 줄)은 고치지 않는다: 다음 분석부터 그 그림을 다시 묻는다."""
        which = body.get("id") if isinstance(body, dict) else None
        if type(which) is not int or which < 1 or self.server.answers is None:
            return self._error(400, "지울 그림을 읽지 못했습니다.")
        try:
            with self.server.lock:
                done = self.server.answers.restore(which) if back else self.server.answers.forget(which)
        except sqlite3.Error as err:
            return self._error(503, f"{'되돌리지' if back else '지우지'} 못했습니다(잠시 뒤 다시): {err}")
        if back:
            return self._send(200, {"message": "되돌렸습니다. 지우기 전과 같습니다."}) if done else self._error(
                409, "되돌리지 못했습니다. 그 사이 답한 그림이 바뀌었습니다. 그 그림이 다시 나오면 다시 답하세요.")
        if not done:
            return self._error(409, "이미 지운 그림입니다. 화면을 다시 불러오세요.")
        return self._send(200, {"message": "지웠습니다. 다음 분석부터 이 그림을 다시 묻습니다."})

    def _regexes(self, body):
        """[정규식] 고치기. 데이터 폴더의 목록 파일만 바꾼다. 기록(DB)과 상관없고 편집 기록에 남지 않는다."""
        if self.server.regexes is None:
            return self._error(404, "이 서버에서는 정규식을 고칠 수 없습니다.")
        try:
            with self.server.lock:
                return self._send(200, regexes.run(self.server.regexes, body))
        except regexes.RegexError as err:
            return self._error(409, str(err))
        except OSError as err:
            self.server.log(f"[정규식] {err}")
            return self._error(500, f"정규식 목록을 저장하지 못했습니다: {err}")

    def _marks(self, path, body):
        """[숫자 알려 주기]: 익히기(문제가 없으면 데이터 폴더에 저장)와 지우기. 기록(DB)은 고치지 않는다(되돌리기 없음)."""
        desk = self.server.site.marks
        if desk is None:
            return self._error(404, "이 서버에서는 숫자를 익힐 수 없습니다.")
        if not isinstance(body, dict):
            return self._error(400, "요청을 읽지 못했습니다.")
        try:
            with self.server.lock:
                if path == "/api/marks/make":
                    return self._send(200, desk.make(body.get("cell"), body.get("answers"), body.get("fresh")))
                if path == "/api/marks/without":
                    return self._send(200, desk.set_without(body.get("cell"), body.get("on")))
                done = desk.delete(body.get("cell"))
                return self._send(200, {"deleted": done, "message": "이 PC에서 익힌 숫자를 지웠습니다." if done
                                        else "이 PC에서 익힌 숫자가 없습니다."})
        except ValueError as err:
            return self._error(400, str(err))
        except (OSError, sqlite3.Error) as err:
            self.server.log(f"[숫자 알려 주기] {path}: {err}")
            return self._error(500, f"숫자를 익히지 못했습니다: {err}")

