/* 통계 화면의 메뉴 넷(요약, 기록, 옵션 비교, 정리할 것)을 브라우저 없이 node로 돌려 본다(tests/test_stats_views.py가 부른다).
 * 가짜 DOM(tests/fake_dom.js)에서 진짜 api.js·app.js·edit.js와 등록 화면들을 돌린다.
 * - static: stats가 만든 정적 화면 폴더(data.js, batch-<id>.js, options.js)를 그대로 읽는다(파일로 연 것과 같은 구현).
 * - http: 편집 서버 대신 가짜 fetch가 같은 폴더의 응답을 /api/... 로 내준다. 편집 요청은 적어 두고, 지운 묶음·판은 응답에서 뺀다.
 * 인자: web 폴더, 정적 화면 폴더, 닫힌 묶음 번호, 기록 중인 묶음 번호. 결과는 JSON 한 줄. */
"use strict";
const fs = require("fs"), vm = require("vm"), path = require("path");
const { boot } = require("./fake_dom.js");

const [WEB, SITE, BID, OPEN_BID] = [process.argv[2], process.argv[3], Number(process.argv[4]), Number(process.argv[5])];
const FILES = ["api.js", "edit.js", "options-view.js", "unknown-view.js", "glyphs-view.js", "app.js"];
const tick = (n) => new Promise((r) => setTimeout(r, n || 0));
async function settle() { for (let i = 0; i < 15; i++) await tick(); }

const text = (el) => (el ? el.textContent.replace(/\s+/g, " ").trim() : null);
const all = (win, sel) => win.document.querySelectorAll(sel);
const one = (win, sel) => win.document.querySelector(sel);
const button = (root, label) => root.querySelectorAll("button").find((b) => text(b) === label);
async function go(win, hash) { win.location.hash = hash; await settle(); }
async function press(el) { el.click(); await settle(); }
function openFold(win, name) {
  const d = one(win, `details[data-fold="${name}"]`);
  d.open = true;
  d.dispatchEvent(new win.Event("toggle"));
  return d;
}
const menu = (win) => text(all(win, "#tabs a").find((a) => a.getAttribute("aria-current") === "page"));
// 지금 보이는 것: 메뉴, 제목, 고른 카드, 고른 판 줄, 판 상자의 제목
const where = (win) => ({ hash: win.location.hash, menu: menu(win), title: text(one(win, "#main h2")),
  card: all(win, ".bcard.is-picked").map((c) => Number(c.dataset.batch)), run: all(win, "tr.is-picked").map((r) => Number(r.dataset.row)),
  box: text(one(win, ".runbox h3")) });

function readSite() {
  const ctx = vm.createContext({ window: {} });
  vm.runInContext("var window = this.window;", ctx);
  for (const f of ["data.js", "options.js", ...fs.readdirSync(SITE).filter((x) => /^batch-\d+\.js$/.test(x))]) {
    vm.runInContext(fs.readFileSync(path.join(SITE, f), "utf8"), ctx);
  }
  return { data: ctx.window.TRACKER_DATA, batches: ctx.window.TRACKER_BATCHES, options: ctx.window.TRACKER_OPTIONS };
}

async function staticRun(out) {
  // options.js를 늦게 준다: 요약의 본문은 그 전에 다 그려져 있어야 한다
  const dir = fs.mkdtempSync(path.join(path.dirname(SITE), "web-"));
  for (const f of FILES) fs.copyFileSync(path.join(WEB, f), path.join(dir, f));
  for (const f of fs.readdirSync(SITE).filter((x) => /\.js$/.test(x) && !FILES.includes(x))) fs.copyFileSync(path.join(SITE, f), path.join(dir, f));
  const win = boot(dir, ["data.js", ...FILES], {});
  for (let i = 0; i < 50 && !one(win, ".league-card"); i++) await tick();
  out.homeEarly = { card: !!one(win, ".league-card"), waiting: all(win, '[data-card="opt-value"] [role="status"]').length };
  await settle();
  out.home = Object.assign(where(win), {
    big: text(one(win, ".big")), bars: all(win, ".flow-col").map((c) => [Number(c.dataset.batch), c.getAttribute("href"), c.className, c.getAttribute("aria-label")]),
    best: text(one(win, ".card.is-best")), worst: text(one(win, ".card.is-worst")),
    value: all(win, '[data-card="opt-value"] li').map(text), time: all(win, '[data-card="opt-time"] li').map(text), todo: text(one(win, '[data-card="todo"]')),
    badge: text(one(win, "#tabs .badge")), badgeTitle: one(win, "#tabs .badge").getAttribute("title"), price: text(one(win, "#basis summary")),
    menus: all(win, "#tabs li").filter((l) => !l.hidden).map((l) => text(l).replace(/\d+$/, "")),
  });

  // 막대 -> 기록의 그 묶음
  await press(one(win, `.flow-col[data-batch="${BID}"]`));
  out.fromBar = where(win);
  out.cards = all(win, ".bcard").map(text);
  out.figs = all(win, ".fig").map(text);
  out.maps = all(win, `[data-table="runs-${BID}"] .map-cell`).map((c) => [text(c.children[0]), c.children[0].getAttribute("title")]);
  out.runHeads = all(win, `[data-table="runs-${BID}"] thead th`).map(text);
  out.runRows = [all(win, "tr.row-pick").length, text(one(win, ".more-runs"))];

  // 다른 카드: 목록은 그대로 두고 오른쪽만
  const root = one(win, ".records"), card = one(win, `.bcard[data-batch="1"]`);
  await press(card.querySelector("a"));
  out.pickCard = Object.assign(where(win), { sameList: one(win, ".records") === root && card.isConnected });

  // 판 줄의 다른 칸을 눌러도 고른다. 끌어서 글을 고르는 중이면 그대로
  const rows = all(win, "tr.row-pick");
  win.setSelection("MapSample");
  await press(rows[2].querySelectorAll("td")[0]);
  out.selecting = win.location.hash;
  win.setSelection("");
  await press(rows[2].querySelectorAll("td")[0]);
  out.pickRun = Object.assign(where(win), { row: Number(rows[2].dataset.row), sameList: card.isConnected, chips: all(win, ".got li").length });
  // ] 다음 판, 묶음 주소에서는 [ ] 가 앞뒤 묶음
  const key = async (k) => { win.document.body.dispatchEvent(new win.Event("keydown", { key: k })); await settle(); };
  await key("]");
  out.nextRun = where(win).run;
  await go(win, "#/batch/2");
  await key("]");
  out.nextBatch = win.location.hash;
  await key("/");
  out.slash = win.document.activeElement.id;

  // 나머지 판 더 보기
  await press(one(win, ".more-runs"));
  out.moreRuns = [all(win, "tr.row-pick").length, one(win, ".more-runs") === null];

  // 뒤쪽 판의 주소로 바로 와도 그 줄이 보인다
  const site = readSite();
  const far = site.batches[BID].batch.runs[8].id;
  await go(win, `#/run/${far}`);
  out.farRun = Object.assign(where(win), { want: far });

  // 접힌 영역: 펼친 이름은 다른 판·묶음을 골라도 남는다
  openFold(win, "run"); openFold(win, "numbers"); openFold(win, "items");
  out.runMore = text(one(win, '[data-fold="run"]'));
  out.numbers = text(one(win, '[data-fold="numbers"]'));
  out.itemRows = all(win, `[data-table="items-${BID}"] tbody tr`).length;
  out.excluded = { line: text(one(win, ".got-out")), marks: all(win, ".shot .mark-out").length, note: text(one(win, '[data-fold="run"]')) };
  await go(win, "#/batch/1");
  out.excluded.none = [text(one(win, ".got-out")), all(win, ".mark-out").length, text(one(win, '[data-fold="run"]')).includes("점선")];
  out.foldsKept = all(win, "details[data-fold]").filter((d) => d.open).map((d) => d.dataset.fold);

  // 찾기와 거르기
  const search = one(win, "#batch-search");
  search.value = "묶음 4";
  search.dispatchEvent(new win.Event("input"));
  await tick(150);
  out.search = all(win, ".bcard").map((c) => Number(c.dataset.batch));
  await press(button(one(win, ".blist"), "조건 지우기"));
  const status = one(win, "#batch-status");
  status.value = "open"; status.dispatchEvent(new win.Event("change"));
  out.openOnly = all(win, ".bcard").map((c) => Number(c.dataset.batch));
  status.value = ""; status.dispatchEvent(new win.Event("change"));
  const sort = one(win, "#batch-sort");
  sort.value = "high"; sort.dispatchEvent(new win.Event("change"));
  out.high = all(win, ".bcard").map((c) => Number(c.dataset.batch));
  sort.value = ""; sort.dispatchEvent(new win.Event("change"));

  // 주소마다 어느 화면으로 가는지(예전 화면의 주소 포함)
  out.routes = {};
  for (const h of ["#/", "#/league/Standard", "#/records", "#/records/Standard", `#/batch/${OPEN_BID}`, `#/run/${far}`, "#/options", "#/options/Standard",
    "#/unknown", "#/unknown/Standard", "#/glyphs", "#/todo", "#/batch/abc", "#/run/99999", "#/%E0%A4%A", "#/nowhere"]) {
    await go(win, h);
    out.routes[h] = [menu(win), text(one(win, "#main h2")), all(win, ".bcard.is-picked").map((c) => Number(c.dataset.batch))[0] || null];
  }

  // 옵션 비교: 다섯 칸, 점, 자세한 수치
  await go(win, "#/options");
  const heads = () => all(win, '[data-table="options"] thead th').map((t) => text(t).replace(/[▲▼]/g, ""));
  out.optionHeads = heads();
  out.comboHeads = all(win, '[data-table="combos"] thead th').map((t) => text(t).replace(/[▲▼]/g, ""));
  out.dots = all(win, '[data-table="options"] tbody tr').map((tr) => [tr.querySelector(".opt-open").dataset.option, tr.querySelectorAll(".dots .dot-on").length,
    tr.querySelector(".dots").getAttribute("title")]);
  await press(one(win, "#opt-more"));
  out.optionMore = heads();
  await press(one(win, ".opt-open"));
  out.optionDetail = text(one(win, ".opt-detail h3"));

  // 정리할 것(보기만)
  await go(win, "#/todo");
  out.todoStatic = all(win, "#main .card").map(text);
  out.loaded = win.loaded;
}

// 최고·최저와 평균: 묶음 목록만 바꿔 가며 요약과 기록을 본다. rates: [묶음 번호, 시간당 div(null이면 판 없음), 기록 중]
async function rankRun(out) {
  const site = readSite(), cur = site.data.leagues.current, base = site.data.batches[cur];
  const cases = {
    openHigh: [[1, 30], [2, 40], [3, 90, true]], openLow: [[1, 30], [2, 40], [3, 5, true]], openMiddle: [[1, 30], [2, 40], [3, 35, true]],
    oneClosed: [[1, 30]], onlyOpen: [[1, 30, true]], openEmpty: [[1, 30], [2, null, true]], onlyOpenEmpty: [[1, null, true]],
    dense: [...Array(11).keys()].map((i) => [i + 1, 20 + i, i === 10]),
  };
  out.ranks = {};
  for (const [name, rates] of Object.entries(cases)) {
    const batches = rates.map(([id, v, open]) => Object.assign({}, base.batches[0], { id, status: open ? "open" : "done", closed_at: open ? null : "2026-12-02 00:00:00",
      run_count: v === null ? 0 : 10, seconds: v === null ? 0 : 1800 * id, divine: v === null ? 0 : v * id / 2, divine_per_hour: v }));
    const fetch = async (url) => {
      const p = new URL(url).pathname;
      const body = p === "/api/leagues" ? site.data.leagues : p === "/api/batches" ? Object.assign({}, base, { batches }) : p === "/api/options" ? site.options.leagues[cur]
        : /^\/api\/batches\//.test(p) ? Object.assign({}, site.batches[BID].batch, { runs: [] }) : null;
      return { ok: !!body, status: body ? 200 : 404, json: async () => JSON.parse(JSON.stringify(body || { error: "없음" })) };
    };
    const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: "#/" });
    await settle();
    const got = { best: text(one(win, ".card.is-best")), worst: text(one(win, ".card.is-worst")), avg: text(one(win, ".flow-avg-label b")), big: text(one(win, ".big")),
      bars: all(win, ".flow-col").map((c) => [c.className, c.getAttribute("aria-label"), all(win, ".flow-col").length ? text(c) : null]) };
    await go(win, "#/records");
    got.cards = all(win, ".bcard").map(text);
    out.ranks[name] = got;
  }
}

async function httpRun(out) {
  const site = readSite();
  const cur = site.data.leagues.current;
  const deleted = { runs: new Set(), batches: new Set() };
  let bonus = 0;
  const requests = [], posts = [];
  const copy = (x) => JSON.parse(JSON.stringify(x));
  const json = (status, body) => ({ ok: status < 400, status, json: async () => copy(body) });
  const target = site.batches[BID].batch.runs[2];
  const fetch = async (url, init) => {
    const u = new URL(url);
    if (init && init.method === "POST") {
      const body = JSON.parse(init.body);
      posts.push(body);
      if (body.op === "run.delete") deleted.runs.add(body.run);
      if (body.op === "batch.delete") deleted.batches.add(body.batch);
      if (body.op === "rewards.count") bonus = 5;
      if (body.op === "undo") { deleted.runs.clear(); deleted.batches.clear(); }
      return json(200, { edit: 7, message: "했습니다.", batches: [] });
    }
    requests.push(u.pathname + u.search);
    if (u.pathname === "/api/leagues") return json(200, site.data.leagues);
    if (u.pathname === "/api/batches") {
      const list = copy(site.data.batches[u.searchParams.get("league") || cur]);
      list.batches = list.batches.filter((b) => !deleted.batches.has(b.id));
      return json(200, list);
    }
    let m = u.pathname.match(/^\/api\/batches\/(\d+)$/);
    if (m) {
      if (deleted.batches.has(Number(m[1]))) return json(404, { error: "없음" });
      const b = copy(site.batches[m[1]].batch);
      b.runs = b.runs.filter((r) => !deleted.runs.has(r.id));
      for (const r of b.runs) if (r.id === target.id) r.divine += bonus;
      return json(200, b);
    }
    m = u.pathname.match(/^\/api\/runs\/(\d+)$/);
    if (m) {
      const r = copy(site.batches[site.data.run_batch[m[1]]].runs[m[1]]);
      return json(200, Object.assign(r, { rewards: [{ id: 1, item_id: null, name: null, guess: null, count: null, row: 0, col: 0, source: null }] }));
    }
    if (u.pathname === "/api/options") return json(200, site.options.leagues ? site.options.leagues[cur] : site.options[cur]);
    if (u.pathname === "/api/unknown") {
      return json(200, { league: cur, cells: 1, no_image: 0, locked: 0, locked_batches: [], captures: {},
        groups: [{ key: "c1", kind: "count", name: "가짜 아이템", batches: 1,
          cells: [{ id: 11, capture_id: 1, run_id: target.id, batch_id: BID, run: target.number, row: 0, col: 0, count: null, guess: null, distance: 0 }] }] });
    }
    if (u.pathname === "/api/edits") return json(200, { edits: [{ id: 7, at: "2026-12-22 10:00:00", summary: "가짜 편집", undone_at: null },
      { id: 3, op: "batch.phase", at: "2026-12-12 10:00:00", summary: "묶음 1 단계 초반 → 후반", undone_at: null }] });   // 뺀 기능의 옛 편집
    return json(u.pathname === "/api/ping" ? 200 : 404, { error: "없음" });
  };
  const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: `#/batch/${BID}` });
  await settle();
  const count = (p) => requests.filter((x) => x === p).length;
  out.httpFirst = Object.assign(where(win), { edit: !!one(win, '[data-fold="edit"]') });

  // 읽은 묶음은 다시 고를 때 또 읽지 않는다
  await go(win, "#/batch/1");
  await go(win, `#/batch/${BID}`);
  out.readOnce = count(`/api/batches/${BID}`);

  // 고치기 단추가 다 있는지
  openFold(win, "edit"); openFold(win, "run");
  out.editButtons = all(win, "#main button").filter((b) => b.closest(".edit-bar") || b.closest(".edit-rewards") || b.closest(".edit-add") || b.closest(".blist-add")).map(text);
  out.cardDel = all(win, ".bcard").filter((c) => c.querySelector(".row-del")).map((c) => Number(c.dataset.batch));

  // [삭제]를 눌러도 그 묶음을 고르지 않는다(대화 상자만)
  const dialog = () => all(win, "dialog").find((d) => d.open);
  await press(one(win, '.bcard[data-batch="1"] .row-del'));
  out.delOnly = [win.location.hash, text(dialog().querySelector("h3"))];
  await press(button(dialog(), "취소"));

  // 고른 판을 줄에서 지우면 그 묶음으로, 다시 읽은 목록으로
  const victim = site.batches[BID].batch.runs[3].id;
  await go(win, `#/run/${victim}`);
  await press(one(win, `tr[data-row="${victim}"] .row-del`));
  await press(button(dialog(), "지우기"));
  out.runDeleted = Object.assign(where(win), { gone: !one(win, `tr[data-row="${victim}"]`), reread: count(`/api/batches/${BID}`),
    folds: all(win, "details[data-fold]").filter((d) => d.open).map((d) => d.dataset.fold) });
  await press(button(one(win, ".edit-toast"), "되돌리기"));
  out.runUndone = !!one(win, `tr[data-row="${victim}"]`);

  // 고른 묶음을 지우면 기록의 첫 묶음으로
  await press(one(win, `.bcard[data-batch="${BID}"] .row-del`));
  await press(button(dialog(), "다음"));
  const input = dialog().querySelector("input");
  input.value = String(BID); dialog().querySelector("form").dispatchEvent(new win.Event("input"));
  await press(button(dialog(), "지우기"));
  out.batchDeleted = Object.assign(where(win), { cards: all(win, ".bcard").map((c) => Number(c.dataset.batch)) });
  await press(button(one(win, ".edit-toast"), "되돌리기"));

  // 다른 화면(알아보지 못한 칸)에서 고친 뒤 돌아오면 새로 읽은 값
  const value = () => text(one(win, `tr[data-row="${target.id}"] .worth-num`));
  await go(win, `#/run/${target.id}`);
  const before = value();
  await go(win, "#/unknown");
  one(win, "input.uk-count").value = "7";
  await press(button(one(win, "section.uk-group"), "개수 저장"));
  const op = posts[posts.length - 1].op;
  await go(win, `#/run/${target.id}`);
  out.unknownEdit = { op, before: Number(before), after: Number(value()) };

  // 정리할 것: 최근에 고친 것과 되돌리기
  await go(win, "#/todo");
  out.todoEdits = text(one(win, '[data-card="edits"]'));
  await press(button(one(win, ".edit-recent"), "되돌리기"));
  out.todoUndo = posts[posts.length - 1].op;
}

(async () => {
  const out = {};
  await staticRun(out);
  await httpRun(out);
  await rankRun(out);
  console.log(JSON.stringify(out));
  process.exit(0);
})().catch((err) => { console.error(err && err.stack || err); process.exit(1); });
