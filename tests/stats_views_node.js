/* 통계 화면의 메뉴 넷(요약, 기록, 옵션 비교, 정리할 것)을 브라우저 없이 node로 돌려 본다(tests/test_stats_views.py가 부른다).
 * 가짜 DOM(tests/fake_dom.js)에서 진짜 api.js·app.js·edit.js와 등록 화면들을 돌린다.
 * - static: stats가 만든 정적 화면 폴더(data.js, batch-<id>.js, options.js)를 그대로 읽는다(파일로 연 것과 같은 구현).
 * - http: 편집 서버 대신 가짜 fetch가 같은 폴더의 응답을 /api/... 로 내준다. 편집 요청은 적어 두고, 지운 묶음·판은 응답에서 뺀다.
 * 인자: web 폴더, 정적 화면 폴더, 닫힌 묶음 번호, 기록 중인 묶음 번호. 결과는 JSON 한 줄. */
"use strict";
const fs = require("fs"), vm = require("vm"), path = require("path");
const { boot } = require("./fake_dom.js");

const [WEB, SITE, BID, OPEN_BID] = [process.argv[2], process.argv[3], Number(process.argv[4]), Number(process.argv[5])];
const FILES = ["api.js", "edit.js", "options-view.js", "unknown-view.js", "glyphs-view.js", "answers-view.js", "regex-view.js", "deaths-view.js", "app.js"];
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

// 숫자를 익히지 않아 미룬 캡처가 있으면 요약의 맨 위에 큰 안내가 다른 수치보다 먼저. 묶음이 없어도. 기록에는 없다
async function learnRun(out) {
  const site = readSite(), cur = site.data.leagues.current, base = site.data.batches[cur];
  out.learn = {};
  const named = base.batches.map((b) => Object.assign({}, b, { name: `지어낸 이름 ${b.id}` }));      // 묶음 이름과 안내가 함께 있는 화면
  for (const [name, marks, batches] of [["waiting", { missing: [53], waiting: 7 }, named], ["empty", { missing: [53], waiting: 7 }, []],
    ["nothing", { missing: [53], waiting: 0 }, base.batches], ["made", { missing: [], waiting: 0 }, base.batches],
    ["more", { missing: [], waiting: 0, more: { cell: 53, digits: ["8", "9"] } }, named]]) {
    const fetch = async (url) => {
      const p = new URL(url).pathname;
      const body = p === "/api/leagues" ? Object.assign({}, site.data.leagues, { marks }) : p === "/api/batches" ? Object.assign({}, base, { batches })
        : p === "/api/options" ? site.options.leagues[cur] : /^\/api\/batches\//.test(p) ? Object.assign({}, site.batches[BID].batch, { runs: [] }) : null;
      return { ok: !!body, status: body ? 200 : 404, json: async () => JSON.parse(JSON.stringify(body || { error: "없음" })) };
    };
    const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: "#/" });
    await settle();
    const main = one(win, "#main"), card = one(win, ".learn-card");
    const got = { card: text(card), place: main.children.indexOf(card), href: card && card.querySelector("a").getAttribute("href"),
      best: text(one(win, ".card.is-best")), note: !one(win, "#marks-note").hidden };
    await go(win, "#/todo");
    out.learn[name] = Object.assign(got, { todoCard: !!one(win, ".learn-card"), todoNote: !one(win, "#marks-note").hidden });
  }
}

// [숫자 알려 주기]를 처음부터 끝까지. 서버의 답은 지어낸 것이다. 칸의 글자마다 모양 번호는 그 숫자다
async function teachRun(out) {
  const site = readSite(), t = out.teach = {};
  const texts = ["1", "1023", "4567", "89", "12", "4"];
  const cells = texts.map((s, i) => ({ capture_id: 1, row: 0, col: i, shapes: [...s].map(Number), box: [3, 4, 20, 15] }));
  const status = { setting_cell: 53, missing: [53], waiting: 7, without: [], pending: 0, more: null,
    cells: [{ cell: 53, captures: 7, waiting: 7, source: null, made_at: null, setting: true, without: false }] };
  const start = async (make, work, asked = cells, more = {}) => {
    const posts = [];
    const fetch = async (url, init) => {
      const p = new URL(url).pathname;
      let body = p === "/api/leagues" ? Object.assign({}, site.data.leagues, { marks: status }) : p === "/api/marks" ? status
        : p === "/api/marks/cells" ? { cell: 53, scanned: 1, unreadable: 0, cells: asked, wide: [], answers: [], learned: [], source: null, waiting: 7,
          captures: Object.fromEntries(asked.map((c) => [c.capture_id, { image_url: "/x.png", width: 400, height: 200, grid: { x: 0, y: 0, pitch: 53, cols: 6, rows: 1 } }])), ...more }
          : p === "/api/marks/work" ? work : p === "/api/batches" ? site.data.batches[site.data.leagues.current] : {};
      if (p === "/api/marks/make") { posts.push(JSON.parse(init.body)); body = make(posts.length); }
      return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(body)) };
    };
    const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: "#/glyphs" });
    await settle();
    return { win, posts, stage: () => text(one(win, ".teach")), press: (label) => press(button(one(win, ".teach"), label)) };
  };
  const shown = (win) => texts[Math.round(-parseFloat(one(win, ".teach .glyph-crop img").style.props.left) / 6 / 53)];
  const type = async (s, value) => { one(s.win, "#teach-input").value = value; await s.press("다음 (Enter)"); };
  const saved = { ok: true, saved: true, cell: 53, doubts: [], dropped: [], unusable: [], careful: true, missing: ["8", "9"], samples: {}, glyphs: { 1: ["#"] },
    answered: { same: 3, unknown: 0, wrong: 0, cells: [] }, others: { cells: [], read: 0, unknown: 0 } };
  const s = await start((n) => (n === 1 ? Object.assign({}, saved, { ok: false, saved: false, doubts: [{ capture_id: 1, row: 0, col: 2, answer: "4567", read: "4587" }] }) : saved),
    { state: "done", captures: 7, again: 0 });
  t.intro = s.stage();
  t.frame = !!one(s.win, ".teach .teach-frame");
  t.details = text(one(s.win, ".teach-more"));
  await s.press("시작하기");
  t.ask = s.stage();
  t.firstAsked = shown(s.win);
  await type(s, "IV");
  t.badInput = text(one(s.win, ".teach-hint"));
  await type(s, "1023");
  t.second = s.stage();
  t.known = all(s.win, ".teach-digits .is-known").map(text);
  await s.press("이전 칸");
  t.back = one(s.win, "#teach-input").value;
  t.asked = 0;
  for (; one(s.win, "#teach-input") && !s.posts.length && t.asked < 9; t.asked += 1) await type(s, shown(s.win));
  t.doubt = s.stage();
  t.buttons = one(s.win, ".teach-form").querySelectorAll("button").map(text).slice(0, 2);
  await s.press("4567이 맞아요");
  t.done = s.stage();
  t.see = [one(s.win, ".teach a.btn-primary").getAttribute("href"), !one(s.win, ".teach a.btn-primary").hidden];
  t.posts = s.posts;
  const m = await start(() => saved, { state: "map", captures: 0 });
  await m.press("시작하기");
  await type(m, "1023");
  await m.press("여기까지만 하고 계산하기");
  t.early = m.posts[0].answers;
  t.inMap = m.stage();

  // 전에 저장한 답을 되묻는다: 캡처 5는 이번에 찾은 칸에 없고(테두리 없음), 캡처 1의 칸은 있다. 마지막은 이번에 친 칸
  const grid = { x: 0, y: 0, pitch: 53, cols: 6, rows: 1 };
  const old = await start((n) => (n === 1 ? Object.assign({}, saved, { ok: false, saved: false, doubts: [
    { capture_id: 5, row: 0, col: 3, answer: "41", read: "411" }, { capture_id: 1, row: 0, col: 3, answer: "89", read: "88" },
    { capture_id: 1, row: 0, col: 1, answer: "1023", read: "1028" }] }) : saved), { state: "done", captures: 0, again: 0 }, cells, {
    learned: ["1", "4", "8", "9"], source: "data",
    answers: [{ capture_id: 5, row: 0, col: 3, count: "41" }, { capture_id: 1, row: 0, col: 3, count: "89" }, { capture_id: 5, row: 0, col: 4, count: "12", sure: true }],
    captures: { 1: { image_url: "/x.png", width: 400, height: 200, grid }, 5: { image_url: "/old.png", width: 400, height: 200, grid } } });
  await old.press("시작하기");
  await type(old, shown(old.win));
  await old.press("여기까지만 하고 계산하기");
  t.old = [];
  for (let i = 0; i < 3; i += 1) {
    const img = one(old.win, ".teach .glyph-crop img");
    await old.press("고칠게요");
    t.old.push({ q: all(old.win, ".teach .teach-q").map(text), src: img && img.getAttribute("src"), frame: !!one(old.win, ".teach .teach-frame") });
    await type(old, ["411", "89", "1023"][i]);
  }
  t.oldPosts = old.posts;

  // 자릿수가 달라 되묻는다(읽은 값 없음)
  const odd = (seen) => Object.assign({}, saved, { ok: false, saved: false, doubts: [{ capture_id: 1, row: 0, col: 1, answer: "1023", read: null, seen }] });
  const few = await start((n) => (n < 3 ? odd(n === 1 ? 3 : 0) : Object.assign({}, saved, { unusable: [{ capture_id: 1, row: 0, col: 1, count: "1023", why: "x" }] })),
    { state: "done", captures: 0, again: 0 });
  await few.press("시작하기");
  await type(few, "1023");
  await few.press("여기까지만 하고 계산하기");
  t.short = [text(one(few.win, ".teach .teach-q"))];
  await few.press("1023이 맞아요");
  t.short.push(text(one(few.win, ".teach .teach-q")));
  await few.press("1023이 맞아요");
  t.shortDone = few.stage();

  // 되묻는 문장의 여섯 가지(전에 저장한 답·이번에 친 답 x 읽은 값·자릿수·더 많음): 저마다 span 둘(문장 하나씩)
  const looks = [{ read: "1028", seen: null }, { read: null, seen: 3 }, { read: null, seen: 0 }];
  const six = await start((n) => (n === 1 ? Object.assign({}, saved, { ok: false, saved: false, doubts: [5, 1].flatMap((capture_id) => looks.map((x) =>
    Object.assign({ capture_id, row: 0, col: capture_id === 5 ? 3 : 1, answer: "1023" }, x))) }) : saved), { state: "done", captures: 0, again: 0 }, cells, {
    answers: [{ capture_id: 5, row: 0, col: 3, count: "1023" }],
    captures: { 1: { image_url: "/x.png", width: 400, height: 200, grid }, 5: { image_url: "/old.png", width: 400, height: 200, grid } } });
  await six.press("시작하기");
  await type(six, "1023");
  await six.press("여기까지만 하고 계산하기");
  t.six = [];
  for (let i = 0; i < 6; i += 1) {
    t.six.push(one(six.win, ".teach .teach-q").querySelectorAll("span").map(text));
    await six.press("1023이 맞아요");
  }

  // 411을 41로 치고 맞다고 했다: 4도 1도 배운 것으로 치지 않고, 끝난 뒤에도 1이 든 다른 칸(14, 31)을 더 알려 줄 수 있다
  const typo = ["411", "20", "34", "14", "31"].map((s, i) => ({ capture_id: 1, row: 0, col: i, shapes: [...s].map(Number), box: [3, 4, 20, 15] }));
  const lost = { capture_id: 1, row: 0, col: 0 };
  const none1 = Object.assign({}, saved, { missing: ["1", "5", "6", "7", "8", "9"], unusable: [Object.assign({ count: "41", why: "x" }, lost)] });
  const one1 = await start((n) => (n === 1 ? Object.assign({}, none1, { ok: false, saved: false, doubts: [Object.assign({ answer: "41", read: null, seen: 3 }, lost)] })
    : n === 2 ? none1 : Object.assign({}, none1, { missing: ["5", "6", "7", "8", "9"] })), { state: "done", captures: 0, again: 0 }, typo);
  const col = () => Math.round(-parseFloat(one(one1.win, ".teach .glyph-crop img").style.props.left) / 6 / 53);
  await one1.press("시작하기");
  t.typo = { cols: [] };
  while (one1.stage().includes("번째 칸") && t.typo.cols.length < 3) {        // 셋만 답하고 그만둔다
    const c = col();
    t.typo.cols.push(c);
    await type(one1, ["41", "20", "34", "14", "31"][c]);
    if (t.typo.cols.length === 1) t.typo.known = all(one1.win, ".teach-digits .is-known").map(text);
  }
  await one1.press("여기까지만 하고 계산하기");
  await one1.press("41이 맞아요");
  t.typo.done = one1.stage();
  await one1.press("숫자 더 알려 주기");
  t.typo.more = [];
  while (one(one1.win, "#teach-input") && t.typo.more.length < 5) { const c = col(); t.typo.more.push(c); await type(one1, ["41", "20", "34", "14", "31"][c]); }
  t.typo.sent = one1.posts[one1.posts.length - 1].answers.map((a) => [a.count, a.sure]);
  t.typo.end = one1.stage();

  // 7이 캡처에 없고, 한 자리에만 나온 이름 없는 모양(숫자가 아닌 조각)이 많다. 21과 22는 같은 아이템이 캡처마다 같은 자리에 있는 것
  const words = ["1023", "4568", "91", "9", "4568", "1023"];
  const noisy = words.map((s, i) => ({ capture_id: 1, row: 0, col: i, shapes: [...s].map(Number), box: [3, 4, 20, 15] }))
    .concat([...Array(9).keys()].map((i) => ({ capture_id: 1 + i, row: 1, col: Math.min(i, 5), shapes: [20 + Math.min(i, 5)], box: [3, 4, 9, 15] })));
  const no7 = await start(() => Object.assign({}, saved, { missing: ["7"] }), { state: "done", captures: 7, again: 0 }, noisy);
  t.promised = no7.stage();
  await no7.press("시작하기");
  t.noisy = [];
  while (one(no7.win, "#teach-input") && !no7.posts.length && t.noisy.length < 30) {
    const img = one(no7.win, ".teach .glyph-crop img").style.props;
    const row = Math.round(-parseFloat(img.top) / 6 / 53), col = Math.round(-parseFloat(img.left) / 6 / 53);
    t.noisy.push(row ? "-" : words[col]);
    if (row) await no7.press("숫자가 없거나 잘 안 보여요"); else await type(no7, words[col]);
  }
  t.noisyDone = no7.stage();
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

// 시세: 받은 때가 분류마다 다를 때와 아직 받지 않은 분류가 있을 때
async function priceRun(out) {
  const site = readSite(), cur = site.data.leagues.current;
  const old = site.data.batches[cur].prices, cats = [...new Set(site.batches[BID].batch.items.map((i) => i.category))];
  const at = (from, to, more) => Object.assign({}, old, { from, to }, more);
  const cases = {
    same: at("2026-12-25 00:19:40", "2026-12-25 00:20:10"),
    hours: at("2026-12-25 09:10:00", "2026-12-25 14:20:00"),
    days: at("2026-12-23 21:10:00", "2026-12-25 00:20:00"),
    missing: at("2026-12-25 00:20:00", "2026-12-25 00:20:00", { missing_categories: [cats[0]] }),
    failed: at("2026-12-25 00:20:00", "2026-12-25 00:20:00", { missing_categories: [cats[0]], error: "network down" }),
    none: at(null, null, { state: "none", missing_categories: cats }),
  };
  out.prices = {};
  for (const [name, prices] of Object.entries(cases)) {
    const lost = (i) => prices.missing_categories.includes(i.category);
    const fetch = async (url) => {
      const p = new URL(url).pathname, d = site.batches[BID].batch;
      const body = p === "/api/leagues" ? site.data.leagues : p === "/api/batches" ? Object.assign({}, site.data.batches[cur], { prices })
        : /^\/api\/batches\//.test(p) ? Object.assign({}, d, { prices, items: d.items.map((i) => (lost(i) ? Object.assign({}, i, { unit_divine: null, unit_chaos: null, divine: null, chaos: null }) : i)) }) : null;
      return { ok: !!body, status: body ? 200 : 404, json: async () => JSON.parse(JSON.stringify(body || { error: "없음" })) };
    };
    const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: `#/batch/${BID}` });
    await settle();
    openFold(win, "items");
    out.prices[name] = { label: text(one(win, "#basis summary")), more: all(win, "#basis li").map(text), items: text(one(win, '[data-fold="items"]')),
      told: all(win, '[data-fold="items"] td span').filter((s) => text(s) === "시세 없음").map((s) => s.getAttribute("title")) };
  }
}

// 다른 리그: 기록이 있는 다른 리그가 있을 때만 요약 맨 아래에. 보기 전용 창(편집 기록)의 단추
async function leagueRun(out) {
  const site = readSite(), cur = site.data.leagues.current, base = site.data.batches[cur];
  const cases = { one: [{ name: cur, batches: 6 }], empty: [{ name: cur, batches: 6 }, { name: "빈 리그", batches: 0 }],
    two: [{ name: cur, batches: 6 }, { name: "지난 리그", batches: 2 }], fresh: [{ name: cur, batches: 0 }, { name: "지난 리그", batches: 2 }] };
  out.leagues = {};
  for (const [name, leagues] of Object.entries(cases)) {
    const asked = [];
    const fetch = async (url) => {
      const u = new URL(url), p = u.pathname, lg = u.searchParams.get("league") || cur;
      if (p === "/api/batches") asked.push(lg);
      const body = p === "/api/leagues" ? Object.assign({}, site.data.leagues, { leagues }) : p === "/api/batches" ? Object.assign({}, base, { league: lg, batches: name === "fresh" && lg === cur ? [] : base.batches })
        : p === "/api/options" ? site.options.leagues[cur] : p === "/api/edits" ? { edits: [{ id: 1, at: "2026-12-10 10:00:00", op: "run.delete", summary: "판 삭제", undone_at: null }] } : p === "/api/ping" ? { ok: true } : p === "/api/regexes" ? { items: [] } : null;
      return { ok: !!body, status: body ? 200 : 404, json: async () => JSON.parse(JSON.stringify(body || { error: "없음" })) };
    };
    const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: "#/" });
    await settle();
    const got = out.leagues[name] = { links: all(win, ".other-leagues a").map((a) => [text(a), a.getAttribute("href")]), last: one(win, "#main").lastChild.className || null,
      select: all(win, "header select").length, note: one(win, "#league-note").hidden, body: text(one(win, "#main")) };
    if (name !== "two") continue;
    await press(button(one(win, ".edit-foot"), "편집 기록"));
    got.log = all(win, "dialog .dialog-actions button").map(text);
    await press(button(one(win, "dialog"), "닫기"));
    got.closed = all(win, "dialog").length;
    await go(win, got.links[0][1]);
    got.there = { asked: asked[asked.length - 1], note: text(one(win, "#league-note")), hidden: one(win, "#league-note").hidden, menu: all(win, "#tabs a").map((a) => a.getAttribute("href")), links: all(win, ".other-leagues a").length };
    await go(win, all(win, "#tabs a").find((a) => a.getAttribute("data-view") === "regex").getAttribute("href"));
    got.regexNote = [win.location.hash, one(win, "#league-note").hidden];
    await go(win, "#/");
    got.back = one(win, "#league-note").hidden;
  }
}

// 정규식: 편집 서버와 읽기 전용. 클립보드는 가짜
async function regexRun(out) {
  const site = readSite(), cur = site.data.leagues.current;
  let items = [{ id: 1, kind: "tablet", name: "<b>이름</b> 가", text: '"가|나: [0-9]"' }, { id: 2, kind: "waystone", name: "이름 나", text: "다" }];
  const posts = [], copied = [];
  const fetch = async (url, init) => {
    const p = new URL(url).pathname;
    if (init && init.method === "POST" && p === "/api/regexes") { posts.push(JSON.parse(init.body)); if (posts[posts.length - 1].text === "틀림") return { ok: false, status: 409, json: async () => ({ error: "안 됩니다" }) }; }
    const body = p === "/api/leagues" ? site.data.leagues : p === "/api/batches" ? site.data.batches[cur] : p === "/api/regexes" ? { items, message: "했습니다." } : p === "/api/ping" ? { ok: true } : null;
    return { ok: !!body, status: body ? 200 : 404, json: async () => JSON.parse(JSON.stringify(body || { error: "없음" })) };
  };
  const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: "#/regex" });
  win.navigator = Object.assign({}, win.navigator, { clipboard: { writeText: async (t) => { copied.push(t); } } });
  await settle();
  const got = out.regex = { menu: menu(win), rows: all(win, ".rx-row").map(text), before: copied.length };
  await press(button(one(win, ".rx-row"), "복사"));
  got.copied = copied.slice();
  got.said = text(one(win, ".rx-said"));
  await press(button(one(win, ".rx-tools"), "추가"));
  one(win, "#edit-f-text").value = "틀림";
  await press(button(one(win, "dialog"), "추가"));
  got.error = text(one(win, "dialog .form-error"));
  one(win, "#edit-f-text").value = "라";
  await press(button(one(win, "dialog"), "추가"));
  got.closed = all(win, "dialog").length;
  await press(button(one(win, ".rx-tools"), "여러 줄 한꺼번에 넣기"));
  one(win, "#edit-f-lines").value = "가\t나";
  await press(button(one(win, "dialog"), "넣기"));
  await press(button(all(win, ".rx-row")[1], "▲"));
  await press(button(all(win, ".rx-row")[1], "삭제"));
  await press(button(one(win, "dialog"), "지우기"));
  got.posts = posts;
  items = [];
  await go(win, "#/");
  await go(win, "#/regex");
  got.empty = text(one(win, "#main"));
}

// 답한 그림: 편집 서버에서만
async function answersRun(out) {
  const site = readSite(), cur = site.data.leagues.current;
  let items = [{ id: 7, kind: "out", name: null, cells: 2, clash: false, image_url: "/api/answers/7/image" }, { id: 5, kind: "item", name: "<b>가짜</b>", cells: 1, clash: false, image_url: "/api/answers/5/image" }];
  const kept = items;
  let down = false;
  const posts = [];
  const fetch = async (url, init) => {
    const p = new URL(url).pathname;
    if (down) throw new Error("연결 못 함");
    if (p === "/api/answers/restore") { posts.push([p, JSON.parse(init.body)]); items = kept; }
    if (init && init.method === "POST" && p === "/api/answers/forget") { posts.push(JSON.parse(init.body)); items = items.filter((i) => i.id !== posts[posts.length - 1].id); }
    const body = p === "/api/leagues" ? site.data.leagues : p === "/api/batches" ? site.data.batches[cur] : p === "/api/answers" ? { items } : p === "/api/answers/forget" ? { message: "지웠습니다." } : p === "/api/answers/restore" ? { message: "되돌렸습니다." } : p === "/api/edits" ? { edits: [] } : p === "/api/ping" ? { ok: true, server: "aaaa", rev: 0 }
      : p === `/api/batches/${BID}` ? site.batches[BID].batch : null;
    return { ok: !!body, status: body ? 200 : 404, json: async () => JSON.parse(JSON.stringify(body || { error: "없음" })) };
  };
  const win = boot(WEB, FILES, { token: "t0k", server: "aaaa", fetch, origin: "http://127.0.0.1:9/", hash: "#/todo" });
  await settle();
  const got = out.answers = { card: text(one(win, '[data-card="answers"]')), menu: menu(win) };
  await go(win, "#/answers");
  got.rows = all(win, ".an-row").map(text);
  got.pic = one(win, ".an-pic").getAttribute("src");
  await press(button(one(win, ".an-row"), "지우기"));
  got.posts = posts;
  got.left = all(win, ".an-row").map(text);
  await press(button(one(win, ".edit-toast"), "되돌리기"));
  got.back = [all(win, ".an-row").length, text(one(win, ".edit-toast span"))];
  // 엇갈린 답 셋(3-1, 2-3)이 다른 그림 사이에 떨어져 있어도 한데 모이고, 까닭과 할 일이 글로 보인다
  const some = (id, name, clash) => ({ id, kind: name ? "item" : "out", name, cells: 1, clash: !!clash, clash_with: clash || null, image_url: `/api/answers/${id}/image` });
  items = [some(9, "가"), some(3, "나", 1), some(8, "다"), some(2, null, 3), some(1, "라", 3)];
  await go(win, "#/todo");
  await go(win, "#/answers");
  got.order = all(win, ".an-row").map((r) => Number(r.dataset.answer));
  got.clash = all(win, ".an-clash").map((c) => [text(c.querySelector("p")), c.querySelectorAll(".an-row").length]);
  // 서버가 꺼짐: 보던 화면의 단추가 잠기고, 어느 화면으로 가도 같은 안내만 나온다. 다시 닿으면 화면을 다시 읽는다
  await go(win, `#/batch/${BID}`);
  const names = ["이름 바꾸기", "묶음 추가", "편집 기록", "편집 끝내기"];
  const locked = () => names.map((n) => { const b = all(win, "button").find((x) => text(x) === n); return b ? b.disabled : null; });
  got.before = locked();
  down = true;
  win.fire("focus");
  await settle();
  got.locked = locked();
  got.said = [one(win, ".edit-toast").hidden, !!one(win, "#main .server-off")];
  got.open = all(win, "[data-edit]").filter((b) => !b.disabled).length;
  got.off = [];
  for (const to of ["#/options", "#/unknown", "#/glyphs", "#/deaths", "#/regex", "#/answers"]) {
    await go(win, to);
    got.off.push([text(one(win, "#main .notice")), !!button(one(win, "#main"), "다시 불러오기")]);
    got.twice = (got.twice || []).concat(all(win, ".edit-toast").filter((x) => !x.hidden).length);
  }
  got.foot = one(win, ".edit-foot-note").hidden;
  got.reloads = win.reloads;
  down = false;
  win.fire("focus");
  await settle();
  got.reloads = [got.reloads, win.reloads];
  items = [];
  const fresh = boot(WEB, FILES, { token: "t0k", server: "aaaa", fetch, origin: "http://127.0.0.1:9/", hash: "#/answers" });
  await settle();
  got.empty = text(one(fresh, "#main"));
}

// 사망: 정적 화면과 편집 서버
async function deathsRun(out) {
  const stat = boot(SITE, ["data.js", ...FILES.filter((f) => fs.existsSync(path.join(SITE, f)))], { hash: "#/deaths" });
  await settle();
  out.deaths = { menu: menu(stat), text: text(one(stat, "#main")), rows: all(stat, ".death").map(text) };
  const site = readSite(), cur = site.data.leagues.current;
  const stone = { tier: 3, rarity: "가짜", name: null, summary: [["가", "1"]], mods: ["<b>나</b> 5%"] };
  const base = { batch_id: 1, batch_name: null, area: "MapQ", area_name: "예시", level: 80, started_at: "2026-12-25 10:00:00", ended_at: "2026-12-25 10:03:00", seconds: 180, master: null, source: null, tablets: ["서판 가"] };
  const count = (runs, died) => ({ runs, died, revived: 1, rate: died / runs, few: runs < 10 });
  const body = { league: cur, min_runs: 10, old_runs: 7, masters: [], all: count(20, 2), waystone: count(12, 1), no_waystone: count(8, 1),
    options: [Object.assign(count(12, 1), { label: "나 #%", ranges: [[5, 9]] }), Object.assign(count(2, 1), { label: "다", ranges: [] })],
    deaths: [Object.assign({}, base, { id: 9, number: 2, batch_open: false, waystone_info: stone, old: false, state: "counted" }), Object.assign({}, base, { id: 8, number: 1, batch_open: true, waystone_info: null, old: true, state: "unanalyzed" })] };
  const posts = [];
  const fetch = async (url, init) => {
    const p = new URL(url).pathname;
    if (init && init.method === "POST" && p === "/api/edit") posts.push(JSON.parse(init.body));
    const res = p === "/api/leagues" ? site.data.leagues : p === "/api/batches" ? site.data.batches[cur] : p === "/api/deaths" ? body : p === "/api/ping" ? { ok: true } : p === "/api/edit" ? { edit: 1, message: "했습니다.", batches: [1] } : null;
    return { ok: !!res, status: res ? 200 : 404, json: async () => JSON.parse(JSON.stringify(res || { error: "없음" })) };
  };
  const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: "#/deaths" });
  await settle();
  out.deathsEdit = { text: text(one(win, "#main")), rows: all(win, ".death").map(text) };
  await press(button(one(win, ".death"), "사망 표시 지우기"));
  await press(button(one(win, ".death"), "삭제"));
  out.deathsEdit.asked = text(one(win, "dialog"));
  await press(button(one(win, "dialog"), "지우기"));
  out.deathsEdit.posts = posts;
}

// 묶음 이름: 이름을 붙인 묶음이 보이는 곳마다. 이름은 글자로만 들어가야 한다(꺾쇠를 넣어 본다)
async function nameRun(out) {
  const site = readSite(), cur = site.data.leagues.current;
  const NAME = "<img src=x> 이름", posts = [];
  const give = (b) => (b.id === BID ? Object.assign(b, { name: NAME }) : b);
  const fetch = async (url, init) => {
    const u = new URL(url);
    if (init && init.method === "POST") posts.push(JSON.parse(init.body));
    let body = null, m;
    if (u.pathname === "/api/leagues") body = site.data.leagues;
    else if (u.pathname === "/api/batches") body = site.data.batches[cur];
    else if (u.pathname === "/api/edit") body = { edit: 8, message: "했습니다.", batches: [] };
    else if (u.pathname === "/api/options") body = Object.assign({ settings: site.options.settings }, site.options.leagues[cur]);
    else if (u.pathname === "/api/unknown") {
      body = { league: cur, cells: 1, no_image: 0, locked: 2, locked_batches: [OPEN_BID, BID], batch_names: { [BID]: NAME }, captures: {},
        groups: [{ key: "c1", kind: "count", name: "가짜 아이템", batches: 1, cells: [{ id: 11, capture_id: 1, run_id: 1, batch_id: BID, run: 2, row: 0, col: 0, count: null, guess: null, distance: 0 }] }] };
    } else if ((m = u.pathname.match(/^\/api\/batches\/(\d+)$/))) body = site.batches[m[1]].batch;
    else if ((m = u.pathname.match(/^\/api\/runs\/(\d+)$/))) body = Object.assign({ rewards: [] }, site.batches[site.data.run_batch[m[1]]].runs[m[1]]);
    body = body && JSON.parse(JSON.stringify(body));
    if (body && Array.isArray(body.batches)) body.batches.forEach((b) => (b && typeof b === "object" ? give(b) : b));
    if (body && body.batch) give(body.batch);
    if (body && body.combos) body.combos.forEach((c) => { c.batch_names = c.batch_ids.map((id) => (id === BID ? NAME : null)); });
    return { ok: !!body, status: body ? 200 : 404, json: async () => body || { error: "없음" } };
  };
  const win = boot(WEB, FILES, { token: "t0k", fetch, origin: "http://127.0.0.1:9/", hash: "#/", title: "통계" });
  await settle();
  const col = one(win, `.flow-col[data-batch="${BID}"]`);
  const got = { bar: [text(col.querySelector(".flow-name")), col.getAttribute("aria-label")], home: text(one(win, "#main")) };
  await go(win, `#/batch/${BID}`);
  Object.assign(got, { h2: text(one(win, "#main h2")), title: win.document.title, small: text(one(win, "#main h2 .bnum")),
    card: text(one(win, `.bcard[data-batch="${BID}"] .bcard-name b`)), other: text(one(win, `.bcard[data-batch="1"] .bcard-name b`)) });
  const search = one(win, "#batch-search");
  search.value = "SRC=X> 이";
  search.dispatchEvent(new win.Event("input"));
  await tick(150);
  got.search = all(win, ".bcard").map((c) => Number(c.dataset.batch));
  got.rename = !!button(one(win, ".rec-head"), "이름 바꾸기");
  await go(win, `#/batch/${OPEN_BID}`);
  got.renameOpen = !!button(one(win, ".rec-head"), "이름 바꾸기");
  await go(win, "#/options");
  got.combos = all(win, '[data-table="combos"] tbody span').map((s) => s.getAttribute("title")).filter(Boolean).join(" / ");
  await go(win, "#/unknown");
  got.unknown = text(one(win, "#main"));
  got.imgs = all(win, "img").filter((i) => i.getAttribute("src") === "x").length;
  out.names = got;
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
  await nameRun(out);
  await priceRun(out);
  await leagueRun(out);
  await regexRun(out);
  await answersRun(out);
  await deathsRun(out);
  await learnRun(out);
  await teachRun(out);
  console.log(JSON.stringify(out));
  process.exit(0);
})().catch((err) => { console.error(err && err.stack || err); process.exit(1); });
