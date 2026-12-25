/* 통계 화면이 데이터를 얻는 유일한 통로. 화면 코드(app.js)는 window.TrackerAPI의 함수만 부른다.
 *
 * 구현이 셋 있다.
 * - "static": `python -m tracker stats`가 미리 만들어 둔 응답을 돌려준다(서버 없음). 목록은 data.js
 *   (window.TRACKER_DATA)에 있고, 묶음 상세와 판 상세는 묶음마다 batch-<id>.js에 있어서 그 묶음을 처음 열 때
 *   같은 폴더의 <script>로 붙여 읽는다. 파일로 열어도(file://) 돌아간다. stats가 만든 화면은 늘 이 구현이다.
 * - "mock": mock-data.js의 모의 데이터로 응답을 만든다. 파일로 열어도(file://) 돌아간다.
 * - "http": 같은 출처의 /api/...를 부른다. stats가 띄우는 편집 서버(tracker/editserver.py, 이 PC 안에서만 열림)가
 *   응답한다. 그 서버가 준 index.html에는 <meta name="tracker-edit-token">이 있고, 그때만 이 구현을 쓴다.
 *   기록을 고치는 요청(edit)은 이 구현에만 있다(docs/web-api.md "편집").
 * 응답 모양은 docs/web-api.md에 있다. 두 구현은 같은 모양을 돌려준다.
 *
 * 모의 구현의 계산은 tracker/report.py의 collect와 같은 규칙이다(판은 캡처가 있는 완료 판만 세고, 가치는
 * 개수 x 지금 시세, 단가가 min_unit_divine 미만이면 뺀다). 파이썬 쪽을 만들 때 참고할 수 있다.
 */
(function () {
  "use strict";

  // 편집 서버가 준 화면(토큰 <meta>가 있다)은 "http", stats가 만든 파일(data.js가 window.TRACKER_DATA를 둔다)은
  // "static", 그 밖(web/를 그대로 열었을 때)은 "mock"(모의 데이터)
  const tokenMeta = typeof document.querySelector === "function" ? document.querySelector('meta[name="tracker-edit-token"]') : null;
  const EDIT_TOKEN = tokenMeta ? tokenMeta.getAttribute("content") : null;
  const API_MODE = EDIT_TOKEN ? "http" : window.TRACKER_DATA ? "static" : "mock";

  class ApiError extends Error {
    constructor(message, status) {
      super(message);
      this.name = "ApiError";
      this.status = status || 0;    // HTTP 상태. 연결하지 못했으면 0
    }
  }

  // ---- HTTP 구현 (편집 서버)

  // 서버에 닿지 못했을 때 어느 화면에서나 같은 안내. lostHooks: 그때 부를 함수들(TrackerAPI.onLost로 단다)
  const SERVER_OFF = "편집 서버가 꺼졌습니다. 오버레이의 [통계]로 다시 여세요.";
  const lostHooks = [];
  function lost() {
    for (const fn of lostHooks) fn();
    return new ApiError(SERVER_OFF, 0);
  }

  async function get(path, params) {
    const url = new URL(path, window.location.href);
    for (const [k, v] of Object.entries(params || {})) {
      if (v !== undefined && v !== null) url.searchParams.set(k, v);
    }
    let res;
    try {
      res = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store", credentials: "same-origin" });
    } catch (err) {
      throw lost();
    }
    let body = null;
    try {
      body = await res.json();
    } catch (err) {
      body = null;
    }
    if (!res.ok) {
      throw new ApiError((body && body.error) || `통계 서버가 오류를 돌려줬습니다(HTTP ${res.status}).`, res.status);
    }
    if (body === null) throw new ApiError("통계 서버의 응답을 읽지 못했습니다.", res.status);
    return body;
  }

  // 쓰는 요청을 보낸 뒤 부를 함수들(TrackerAPI.afterWrite로 단다). 화면이 읽어 둔 응답을 버리게 한다.
  // 어느 화면에서 고쳤든(edit.js, 모름 칸, 글자 모양 등) 이 한 곳을 지나므로 화면마다 챙기지 않아도 된다.
  // 실패해도 부른다: 연결이 끊겨 실패로 보여도 서버에서는 바뀌었을 수 있고, 버리는 값은 다시 읽으면 그만이다
  const writeHooks = [];
  function wrote() {
    for (const fn of writeHooks) {
      try {
        fn();
      } catch (err) {
        // 한 곳이 실패해도 나머지는 부른다
      }
    }
  }

  // 쓰는 요청: 같은 출처로만, 켤 때마다 바뀌는 토큰을 머리에 싣는다(서버가 Origin과 토큰을 확인한다)
  async function post(path, body) {
    let res = null;
    try {
      res = await fetch(new URL(path, window.location.href), {
        method: "POST", cache: "no-store", credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json", "X-Tracker-Token": EDIT_TOKEN },
        body: JSON.stringify(body || {}),
      });
    } catch (err) {
      res = null;
    }
    wrote();     // 응답을 받기 전에 서버는 고치기를 마쳤다. 그 뒤 화면이 다시 그리면 새 값을 읽는다
    if (!res) throw lost();
    let out = null;
    try {
      out = await res.json();
    } catch (err) {
      out = null;
    }
    if (!res.ok) throw new ApiError((out && out.error) || `편집 서버가 오류를 돌려줬습니다(HTTP ${res.status}).`, res.status);
    return out || {};
  }

  const http = {
    leagues: () => get("/api/leagues"),
    batches: (league) => get("/api/batches", { league }),
    batch: (id) => get(`/api/batches/${encodeURIComponent(id)}`),
    run: (id) => get(`/api/runs/${encodeURIComponent(id)}`),
    options: (league) => get("/api/options", { league }),
    unknown: (league) => get("/api/unknown", { league }),
    deaths: (league) => get("/api/deaths", { league }),
    marks: () => get("/api/marks"),
    regexes: () => get("/api/regexes"),
  };
  const editing = API_MODE !== "http" ? null : Object.freeze({
    /** 편집 하나. op와 값은 docs/web-api.md "편집". {edit(되돌리기 번호), message, batches} */
    edit: (op, args) => post("/api/edit", Object.assign({ op }, args)),
    undo: (editId) => post("/api/edit", { op: "undo", edit: editId }),
    /** 시세 항목에서 이름으로 찾기 */
    items: (q) => get("/api/items", { q }),
    /** 이 리그에서 등록한 적 있는 서판 */
    tablets: (league) => get("/api/tablets", { league }),
    /** 편집 기록(최근 것부터) */
    edits: () => get("/api/edits"),
    /** 화면이 열려 있다고 알림. 응답의 server가 이 화면을 준 서버와 다르면 새 서버로 바뀐 것이다.
     *  look이면 기록이 바뀌었는지도 보고, 바뀌었으면 rev가 는다(edit.js) */
    ping: (page, server, look) => get("/api/ping", { page, server, look: look ? "1" : "0" }),
    /** 화면이 닫힌다고 알림. 창이 닫히는 중에도 보내지게 keepalive로, 응답은 기다리지 않는다 */
    bye: (page) => {
      fetch(new URL("/api/bye", window.location.href), {
        method: "POST", keepalive: true, cache: "no-store", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Tracker-Token": EDIT_TOKEN }, body: JSON.stringify({ page }),
      }).catch(() => {});
    },
    shutdown: () => post("/api/shutdown", {}),
    /** 숫자 알려 주기: 물어볼 칸(캡처를 읽어 찾는다, 처음 몇 초), 익히기(되물을 칸이 없으면 저장하고 계산을 띄운다), 계산 진행, 지우기 */
    marksCells: (cell) => get("/api/marks/cells", { cell }),
    marksMake: (cell, answers, fresh) => post("/api/marks/make", { cell, answers, fresh }),
    /** 답한 그림: 기억한 답들과 지우기(다음 분석부터 다시 묻는다) */
    answers: () => get("/api/answers"),
    answersForget: (id) => post("/api/answers/forget", { id }),
    answersRestore: (id) => post("/api/answers/restore", { id }),      // 방금 지운 것을 되돌리기
    /** 정규식 목록 고치기: {op: add | lines | update | delete | move, ...} -> {items, message} */
    regex: (body) => post("/api/regexes", body),
    marksWork: () => get("/api/marks/work"),
    marksDelete: (cell) => post("/api/marks/delete", { cell }),
    marksWithout: (cell, on) => post("/api/marks/without", { cell, on }),   // '모양 없이 분석' 켜고 끄기
  });

  // ---- 옵션 분석·모름 칸 (static·모의 공통): 그 화면의 파일을 화면이 처음 열 때 <script>로 붙여 읽는다(한 번만)
  // static은 stats가 만든 options.js(window.TRACKER_OPTIONS)와 unknown.js(window.TRACKER_UNKNOWN),
  // 모의는 mock-options.js(window.TrackerMockOptions). 모의의 모름 칸은 mock-data.js에서 만든다

  const scriptOnce = new Map();
  function loadScript(src, ready, what) {
    if (!scriptOnce.has(src)) {
      scriptOnce.set(src, new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = src;
        script.onload = () => {
          const got = ready();
          if (got) resolve(got);
          else reject(new ApiError(`${src} 파일이 비어 있습니다. stats를 다시 실행하세요.`, 404));
        };
        script.onerror = () => {
          scriptOnce.delete(src);
          reject(new ApiError(`${what || "옵션 분석 파일"}(${src})을 읽지 못했습니다. stats를 다시 실행하세요.`, 404));
        };
        document.head.append(script);
      }));
    }
    return scriptOnce.get(src);
  }

  // 옵션 분석 응답(docs/web-api.md "옵션 분석"). 그 리그의 기록이 없으면 빈 응답.
  function optionsResponse(file, league, prices) {
    const own = (obj, key) => !!obj && Object.prototype.hasOwnProperty.call(obj, key);
    const body = own(file.leagues, league) ? file.leagues[league] : {
      league, prices, priced: false, unanalyzed_runs: 0, options: [], combos: [], by_master: [], all: null, waystone_registered: null,
    };
    return JSON.parse(JSON.stringify(Object.assign({ settings: file.settings, generated_at: file.generated_at, masters: file.masters || [] }, body)));
  }

  // 모름 칸 몰아 보기 응답(docs/web-api.md "모름 칸 몰아 보기"). 그 리그의 기록이 없으면 빈 응답
  function emptyUnknown(league) {
    return { league, cells: 0, groups: [], locked: 0, locked_batches: [], batch_names: {}, no_image: 0, captures: {}, settings: {} };
  }

  // 사망한 판 응답(docs/web-api.md "사망한 판"). 그 리그의 기록이 없으면 빈 응답
  function emptyDeaths(league) {
    const none = { runs: 0, died: 0, revived: 0, rate: null, few: true };
    return { league, min_runs: 10, old_runs: 0, all: none, waystone: none, no_waystone: none, options: [], deaths: [] };
  }

  function deathsResponse(file, league) {
    const own = Object.prototype.hasOwnProperty.call(file.leagues, league);
    return JSON.parse(JSON.stringify(Object.assign({ generated_at: file.generated_at, masters: file.masters || [] }, own ? file.leagues[league] : emptyDeaths(league))));
  }

  function unknownResponse(file, league) {
    const own = Object.prototype.hasOwnProperty.call(file.leagues, league);
    return JSON.parse(JSON.stringify(Object.assign({ generated_at: file.generated_at }, own ? file.leagues[league] : emptyUnknown(league))));
  }

  // ---- static 구현 (stats가 만든 data.js)

  function staticApi(data) {
    const notFound = (what) => new ApiError(`${what}을(를) 찾지 못했습니다.`, 404);
    const copy = (value) => JSON.parse(JSON.stringify(value));   // 화면이 고쳐도 원본이 바뀌지 않게
    const own = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
    const batchIds = new Set();
    for (const list of Object.values(data.batches)) for (const b of list.batches) batchIds.add(b.id);
    const loading = new Map();     // 묶음 id -> 그 묶음 파일을 읽는 Promise(한 번만 읽는다)

    // 묶음 파일(batch-<id>.js)을 <script>로 붙여 읽는다. 목록에 있는 묶음 번호만(파일 이름을 주소에서 받지 않는다)
    function loadBatch(id) {
      if (!loading.has(id)) {
        loading.set(id, new Promise((resolve, reject) => {
          const script = document.createElement("script");
          script.src = `batch-${id}.js`;
          script.onload = () => {
            const got = window.TRACKER_BATCHES && window.TRACKER_BATCHES[id];
            if (got) resolve(got);
            else reject(new ApiError(`묶음 ${id}의 파일이 비어 있습니다. stats를 다시 실행하세요.`, 404));
          };
          script.onerror = () => {
            loading.delete(id);
            reject(new ApiError(`묶음 ${id}의 파일을 읽지 못했습니다. stats를 다시 실행하세요.`, 404));
          };
          document.head.append(script);
        }));
      }
      return loading.get(id);
    }

    const asInt = (id) => (/^[0-9]+$/.test(String(id)) ? Number(id) : null);
    return {
      leagues: async () => copy(data.leagues),
      batches: async (league) => {
        if (league === undefined || league === null) league = data.leagues.current;
        return copy(own(data.batches, league) ? data.batches[league]
          : { league, prices: data.empty_prices, masters: [], batches: [] });
      },
      batch: async (id) => {
        const n = asInt(id);
        if (n === null || !batchIds.has(n)) throw notFound(`묶음 ${id}`);
        return copy((await loadBatch(n)).batch);
      },
      run: async (id) => {
        const n = asInt(id);
        if (n === null || !own(data.run_batch, String(n))) throw notFound(`판 ${id}`);
        const file = await loadBatch(data.run_batch[String(n)]);
        if (!own(file.runs, String(n))) throw notFound(`판 ${id}`);
        return copy(file.runs[String(n)]);
      },
      options: async (league) => {
        if (league === undefined || league === null) league = data.leagues.current;
        const file = await loadScript("options.js", () => window.TRACKER_OPTIONS);
        return optionsResponse(file, league, data.empty_prices);
      },
      deaths: async (league) => {
        if (league === undefined || league === null) league = data.leagues.current;
        return deathsResponse(await loadScript("deaths.js", () => window.TRACKER_DEATHS, "사망한 판 파일"), league);
      },
      unknown: async (league) => {
        if (league === undefined || league === null) league = data.leagues.current;
        return unknownResponse(await loadScript("unknown.js", () => window.TRACKER_UNKNOWN, "알아보지 못한 칸 파일"), league);
      },
      // 글자 모양의 상태: stats가 화면을 만든 때의 것(data.js). 만들기는 편집 서버에서만
      marks: async () => copy(data.leagues.marks || null),
      regexes: async () => ({ items: copy(data.regexes || []) }),
    };
  }

  // ---- 모의 구현

  function mockScenario() {
    const q = new URLSearchParams(window.location.search);
    const s = q.get("mock");
    return s && window.TrackerMock && window.TrackerMock.scenarios[s] ? s : "fresh";
  }

  function mockDelay() {
    const ms = Number(new URLSearchParams(window.location.search).get("delay"));
    return Number.isFinite(ms) && ms > 0 ? Math.min(ms, 10000) : 0;
  }

  function createMock(source, scenario) {
    const src = source.data(scenario);
    const db = src.db;
    const minUnit = src.min_unit_divine;

    function leagueBasis(league) {
      return src.basis[league] || { times: {}, stale: [], missing: [], error: null, prices: {} };
    }

    function priced(league) {
      return Object.keys(leagueBasis(league).times).length > 0;
    }

    // report.basis_lines와 같은 내용을 상태 하나와 목록으로
    function pricesBlock(league) {
      const b = leagueBasis(league);
      const times = Object.values(b.times).sort();
      const stale = b.stale.filter((c) => c in b.times);
      return {
        state: times.length === 0 ? "none" : stale.length ? "stale" : "fresh",
        source: "poe.ninja",
        from: times.length ? times[0] : null,
        to: times.length ? times[times.length - 1] : null,
        stale_categories: stale,
        missing_categories: b.missing.slice(),
        error: b.error,
        min_unit_divine: minUnit,
      };
    }

    function unitPrice(league, category, itemId) {
      const t = leagueBasis(league).prices[category];
      return t && t[itemId] ? t[itemId] : null;
    }

    const batchById = new Map(db.batches.map((b) => [b.id, b]));
    const capsByRun = new Map();
    for (const c of db.captures) {
      if (!capsByRun.has(c.run_id)) capsByRun.set(c.run_id, []);
      capsByRun.get(c.run_id).push(c);
    }
    const rewardsByCap = new Map();
    for (const w of db.rewards) {
      if (!rewardsByCap.has(w.capture_id)) rewardsByCap.set(w.capture_id, []);
      rewardsByCap.get(w.capture_id).push(w);
    }

    function runRewards(run) {
      return (capsByRun.get(run.id) || []).flatMap((c) => rewardsByCap.get(c.id) || []);
    }

    // 아이템별 합계. rewards에서 아이템과 개수를 아는 칸만
    function itemTotals(league, rewards) {
      const isPriced = priced(league);
      const map = new Map();
      for (const w of rewards) {
        if (w.item_id === null || w.count === null) continue;
        const key = `${w.category}\u0000${w.item_id}`;
        if (!map.has(key)) {
          const unit = isPriced ? unitPrice(league, w.category, w.item_id) : null;
          map.set(key, {
            item_id: w.item_id, category: w.category, name: w.name, count: 0,
            unit_divine: unit ? unit[0] : null, unit_chaos: unit ? unit[1] : null,
            divine: null, chaos: null, excluded: !!(unit && unit[0] < minUnit),
          });
        }
        map.get(key).count += w.count;
      }
      const out = [...map.values()];
      for (const it of out) {
        if (it.unit_divine !== null && !it.excluded) {
          it.divine = it.count * it.unit_divine;
          it.chaos = it.count * (it.unit_chaos || 0);
        }
      }
      out.sort((a, b) => (b.divine ?? -1) - (a.divine ?? -1) || b.count - a.count || a.name.localeCompare(b.name, "ko"));
      return out;
    }

    const countKinds = (list) => list.reduce((a, k) => { for (const n of Object.keys(k)) a[n] = (a[n] || 0) + k[n]; return a; }, {});

    function runStatus(run) {
      const caps = capsByRun.get(run.id) || [];
      if (run.status === "completed") return caps.length ? "completed" : "pending";
      return run.status;   // skipped, active
    }

    function runSummary(run, number) {
      const league = batchById.get(run.batch_id).league;
      const status = runStatus(run);
      const caps = capsByRun.get(run.id) || [];
      const counted = status === "completed";
      const isPriced = priced(league);
      let divine = null, chaos = null, unpriced = null;
      if (counted && isPriced) {
        divine = 0; chaos = 0; unpriced = 0;
        for (const w of runRewards(run)) {
          if (w.item_id === null || w.count === null) continue;
          const unit = unitPrice(league, w.category, w.item_id);
          if (unit === null) unpriced += 1;
          else if (unit[0] >= minUnit) {
            divine += w.count * unit[0];
            chaos += w.count * (unit[1] || 0);
          }
        }
      }
      return {
        id: run.id, batch_id: run.batch_id, number, area: run.area, area_name: run.area_name || null, level: run.level, seed: run.seed,
        started_at: run.started_at, ended_at: run.ended_at, seconds: run.seconds, deaths: run.deaths, died: !!run.died && status !== "active",
        status, captures: caps.length,
        last_capture_at: caps.length ? caps.map((c) => c.taken_at).sort().pop() : null,
        analyzed: caps.length > 0 && caps.every((c) => c.analyzed_at !== null),
        unknown_cells: caps.reduce((a, c) => a + (c.unknown || 0), 0),
        excluded_cells: caps.reduce((a, c) => a + (c.excluded || []).filter((x) => x.kind !== "large").length, 0),
        excluded_kinds: countKinds(caps.flatMap((c) => (c.excluded || []).map((x) => ({ [x.kind]: 1 })))),
        unpriced_cells: unpriced, divine, chaos,
        waystone: run.waystone,
        waystone_info: run.waystone_info || null,   // 모의 데이터에는 해석 결과가 없다(게임 문구를 넣지 않음)
        master: run.master || null,                 // 대가 id. 없으면 모름
      };
    }

    function batchRuns(batch) {
      return db.runs
        .filter((r) => r.batch_id === batch.id && ["completed", "skipped", "active"].includes(r.status))
        .sort((a, b) => a.started_at.localeCompare(b.started_at) || a.id - b.id)
        .map((r, i) => runSummary(r, i + 1));
    }

    function perHour(value, seconds) {
      return value !== null && seconds ? value / (seconds / 3600) : null;
    }

    // 묶음 합계에 들어가는 판: 캡처가 있는 완료 판 중 캡처를 모두 분석한 판.
    // 분석 전 캡처가 있는 판은 시간과 가치 모두 뺀다(사용자 결정 2026-12-09). 분석이 끝나면 들어간다
    const inTotals = (r) => r.status === "completed" && r.analyzed;

    // 합계에 든 판 중 경로석을 등록한 판 수와 등급 범위(webdata.batch_summary와 같다)
    function waystoneRange(counted) {
      const tiers = counted.map((r) => r.waystone_info && r.waystone_info.tier).filter((t) => t !== null && t !== undefined);
      return {
        registered: counted.filter((r) => r.waystone_info).length, runs: counted.length,
        tier_min: tiers.length ? Math.min(...tiers) : null, tier_max: tiers.length ? Math.max(...tiers) : null,
      };
    }

    // 합계에 든 판의 대가별 판 수(webdata.batch_summary와 같다: 많은 순, 모름은 맨 뒤)
    function masterCounts(counted) {
      const by = new Map();
      for (const r of counted) by.set(r.master, (by.get(r.master) || 0) + 1);
      return [...by].map(([id, runs]) => ({ id, runs }))
        .sort((a, b) => (a.id === null) - (b.id === null) || b.runs - a.runs || (a.id < b.id ? -1 : 1));
    }

    function batchSummary(batch, runs) {
      runs = runs || batchRuns(batch);
      const counted = runs.filter(inTotals);
      const isPriced = priced(batch.league);
      const seconds = counted.reduce((a, r) => a + r.seconds, 0);
      const divine = isPriced ? counted.reduce((a, r) => a + (r.divine || 0), 0) : null;
      const chaos = isPriced ? counted.reduce((a, r) => a + (r.chaos || 0), 0) : null;
      const unanalyzed = runs.filter((r) => r.status === "completed" && !r.analyzed).length;
      return {
        id: batch.id, name: batch.name || null, league: batch.league, started_at: batch.started_at, closed_at: batch.closed_at,
        status: batch.closed_at === null ? "open" : unanalyzed ? "unanalyzed" : "done",
        run_count: counted.length, died_count: counted.filter((r) => r.died).length,
        skipped_count: runs.filter((r) => r.status === "skipped").length,
        seconds, divine, chaos,
        divine_per_hour: perHour(divine, seconds), chaos_per_hour: perHour(chaos, seconds),
        unknown_cells: counted.reduce((a, r) => a + r.unknown_cells, 0),
        excluded_cells: counted.reduce((a, r) => a + r.excluded_cells, 0),
        excluded_kinds: countKinds(counted.map((r) => r.excluded_kinds)),
        unpriced_cells: isPriced ? counted.reduce((a, r) => a + r.unpriced_cells, 0) : null,
        unanalyzed_runs: unanalyzed,
        tablets: batch.tablets,
        tablet_list: batch.tablet_list || [],
        waystones: waystoneRange(counted),
        masters: masterCounts(counted),
      };
    }

    function notFound(what) {
      return new ApiError(`${what}을(를) 찾지 못했습니다.`, 404);
    }

    const leagueName = (b) => b.league || "";

    return {
      leagues() {
        const counts = new Map();
        for (const b of db.batches) counts.set(leagueName(b), (counts.get(leagueName(b)) || 0) + 1);
        if (!counts.has(src.current)) counts.set(src.current, 0);
        return {
          current: src.current,
          leagues: [...counts.entries()].map(([name, batches]) => ({ name, batches })),
        };
      },
      batches(league) {
        if (league === undefined || league === null) league = src.current;
        const list = db.batches.filter((b) => leagueName(b) === league).map((b) => batchSummary(b));
        return { league, prices: pricesBlock(league), masters: src.masters, batches: list };
      },
      batch(id) {
        const batch = batchById.get(Number(id));
        if (!batch) throw notFound(`묶음 ${id}`);
        const runs = batchRuns(batch);
        const counted = runs.filter(inTotals).map((r) => db.runs.find((x) => x.id === r.id));
        return {
          league: leagueName(batch), prices: pricesBlock(batch.league), masters: src.masters,
          batch: batchSummary(batch, runs), runs,
          items: itemTotals(batch.league, counted.flatMap(runRewards)),
        };
      },
      run(id) {
        const run = db.runs.find((r) => r.id === Number(id));
        if (!run || !["completed", "skipped", "active"].includes(run.status)) throw notFound(`판 ${id}`);
        const batch = batchById.get(run.batch_id);
        const summary = batchRuns(batch).find((r) => r.id === run.id);
        const caps = (capsByRun.get(run.id) || []).slice().sort((a, b) => a.id - b.id);
        const unknown = [];
        caps.forEach((c) => {
          for (const w of (rewardsByCap.get(c.id) || [])) {
            if (w.item_id === null || w.count === null) {
              unknown.push({
                id: w.id, capture_id: c.id, row: w.row, col: w.col, rows: w.rows || 1, cols: w.cols || 1,
                kind: w.item_id === null ? "item" : "count", name: w.name, guess: w.guess, count: w.count,
              });
            }
          }
        });
        return {
          league: leagueName(batch), prices: pricesBlock(batch.league), masters: src.masters,
          run: summary,
          // 이미지 주소는 HTTP 구현이면 /api/captures/<id>/image. 모의 구현은 자리 표시 SVG 데이터 주소를 준다
          captures: caps.map((c) => {
            const img = source.captureImage(c, rewardsByCap.get(c.id) || []);
            const g = c.grid;
            return {
              id: c.id, taken_at: c.taken_at, analyzed_at: c.analyzed_at, unknown_cells: c.unknown,
              image_url: img.url, width: img.width, height: img.height,
              grid: { x: g.x - (g.left || 0), y: g.y - (g.top || 0), pitch: g.pitch, cols: g.cols, rows: g.rows },
            };
          }),
          items: itemTotals(batch.league, runRewards(run)),
          unknown,
          excluded: caps.flatMap((c) => (c.excluded || []).map((x) => Object.assign({ capture_id: c.id, rows: 1, cols: 1 }, x))),
        };
      },
      // 사망한 판(모의): 모의 기록의 경로석에는 해석 결과가 없어 옵션별 표는 비어 있다. 실제 계산은 tracker/deaths_report.py
      deaths(league) {
        if (league === undefined || league === null) league = src.current;
        const out = Object.assign(emptyDeaths(league), { masters: src.masters });
        const runs = [];
        for (const b of db.batches.filter((x) => leagueName(x) === league)) {
          for (const r of batchRuns(b)) if (r.status !== "active") runs.push([b, r]);
        }
        const died = runs.filter(([, r]) => r.died);
        out.all = out.no_waystone = { runs: runs.length, died: died.length, revived: runs.filter(([, r]) => !r.died && r.deaths > 0).length, rate: runs.length ? died.length / runs.length : null, few: runs.length < out.min_runs };
        out.deaths = died.map(([b, r]) => ({ id: r.id, batch_id: b.id, batch_name: b.name || null, batch_open: b.closed_at === null, number: r.number,
          area: r.area, area_name: r.area_name, level: r.level, started_at: r.started_at, ended_at: r.ended_at, seconds: r.seconds, master: r.master,
          source: null, waystone_info: r.waystone_info, old: false, state: r.status === "completed" ? (r.analyzed ? "counted" : "unanalyzed") : r.status, tablets: [] })).reverse();
        return out;
      },
      // 모름 칸 몰아 보기(모의): 그림 서명이 없으므로 아이템을 모르는 칸은 1순위 후보 글로, 개수만 모르는 칸은 아이템으로 묶는다.
      // 실제 묶기(그림 비교)는 tracker/unknown_cells.py가 한다
      unknown(league) {
        if (league === undefined || league === null) league = src.current;
        const open = new Set();
        const lastOpen = new Map();
        for (const b of db.batches) if (b.closed_at === null) lastOpen.set(leagueName(b), Math.max(lastOpen.get(leagueName(b)) || 0, b.id));
        for (const id of lastOpen.values()) open.add(id);
        const out = emptyUnknown(league);
        const groups = new Map();
        const numbers = new Map();
        for (const b of db.batches.filter((x) => leagueName(x) === league)) {
          batchRuns(b).forEach((r) => numbers.set(r.id, r.number));
        }
        const runs = db.runs.filter((r) => r.status === "completed" && leagueName(batchById.get(r.batch_id)) === league)
          .sort((a, b) => a.batch_id - b.batch_id || a.started_at.localeCompare(b.started_at) || a.id - b.id);
        for (const run of runs) {
          for (const c of (capsByRun.get(run.id) || []).slice().sort((a, b) => a.id - b.id)) {
            if (c.analyzed_at === null) continue;
            for (const w of (rewardsByCap.get(c.id) || [])) {
              if (w.item_id !== null && w.count !== null) continue;
              if (open.has(run.batch_id)) { out.locked += 1; if (!out.locked_batches.includes(run.batch_id)) out.locked_batches.push(run.batch_id); continue; }
              out.cells += 1;
              if (!out.captures[String(c.id)]) {
                const img = source.captureImage(c, rewardsByCap.get(c.id) || []);
                const g = c.grid;
                out.captures[String(c.id)] = { id: c.id, taken_at: c.taken_at, analyzed_at: c.analyzed_at, unknown_cells: c.unknown,
                  image_url: img.url, width: img.width, height: img.height,
                  grid: { x: g.x - (g.left || 0), y: g.y - (g.top || 0), pitch: g.pitch, cols: g.cols, rows: g.rows } };
              }
              const key = w.item_id === null ? `i:${w.guess || w.id}` : `c:${w.category}|${w.item_id}`;
              if (!groups.has(key)) {
                groups.set(key, { key, kind: w.item_id === null ? "item" : "count", image: true, size: 0, guess: w.guess,
                  name: w.item_id === null ? null : w.name, category: w.item_id === null ? null : w.category,
                  item_id: w.item_id, batches: 0, cells: [], _batches: new Set() });
              }
              const g = groups.get(key);
              g.cells.push({ id: w.id, capture_id: c.id, row: w.row, col: w.col, rows: w.rows || 1, cols: w.cols || 1, batch_id: run.batch_id, run_id: run.id,
                run: numbers.get(run.id) || null, count: w.count, guess: w.guess, image: true, distance: g.cells.length ? null : 0 });
              g._batches.add(run.batch_id);
            }
          }
        }
        out.groups = [...groups.values()].map((g) => {
          const { _batches, ...rest } = g;
          return Object.assign(rest, { size: g.cells.length, batches: _batches.size });
        }).sort((a, b) => b.size - a.size);
        return out;
      },
    };
  }

  function mockApi() {
    const scenario = mockScenario();
    const impl = createMock(window.TrackerMock, scenario);
    const delay = mockDelay();
    // 실제 통로처럼 비동기로 돌려주고, 응답은 매번 새 객체(화면이 고쳐도 원본이 바뀌지 않게)
    const wrap = (fn) => (...args) => new Promise((resolve, reject) => {
      setTimeout(() => {
        try {
          if (scenario === "error") throw new ApiError("모의 오류: 프로그램의 통계 서버에 연결하지 못했습니다.", 0);
          resolve(JSON.parse(JSON.stringify(fn(...args))));
        } catch (err) {
          reject(err);
        }
      }, delay);
    });
    // 옵션 분석: 모의 DB에는 서판·경로석 해석이 없어서, 파이썬(tracker/options_report.py)으로 모의 기록을 계산해 둔
    // mock-options.js를 읽는다(tests/test_options_report.py가 만든다). 시세 상태는 모의 상태를 따른다
    const options = async (league) => {
      const file = await loadScript("mock-options.js", () => window.TrackerMockOptions);
      const pick = scenario === "none" ? file.unpriced : file.priced;
      return wrap((lg) => {
        if (lg === undefined || lg === null) lg = impl.leagues().current;
        const prices = impl.batches(lg).prices;
        return Object.assign(optionsResponse(pick, lg, prices), { prices });
      })(league);
    };
    return {
      leagues: wrap(impl.leagues), batches: wrap(impl.batches), batch: wrap(impl.batch), run: wrap(impl.run), options,
      unknown: wrap(impl.unknown),
      deaths: wrap(impl.deaths),
      marks: wrap(() => null),      // 모의 데이터에는 글자 모양 상태가 없다
      regexes: wrap(() => ({ items: [{ id: 1, kind: "tablet", name: "모의 정규식 가", text: "\"가가|나나\"" }, { id: 2, kind: "waystone", name: "모의 정규식 나", text: "다다.*[0-9]" }] })),
    };
  }

  const impl = API_MODE === "http" ? http : API_MODE === "static" ? staticApi(window.TRACKER_DATA) : mockApi();

  // ---- 창(docs/web-api.md "여는 방법")

  const BASE_TITLE = document.title || "poe2-tracker 통계";

  // 프로그램 창(tracker/statswindow.py가 ?window=app을 붙인다)으로 처음 열면 크기를 정한다. 그 뒤는 Edge가 기억하는 크기를
  // 쓰도록 다시 바꾸지 않는다. 보통 탭에서는 브라우저가 resizeTo를 무시한다
  function firstSize() {
    if (new URLSearchParams(window.location.search || "").get("window") !== "app") return;
    try {
      if (window.localStorage.getItem("tracker.window.sized")) return;
      window.localStorage.setItem("tracker.window.sized", "1");
    } catch (err) {
      return;       // 기억하지 못하면 열 때마다 사용자가 바꾼 크기를 덮게 되므로 두지 않는다
    }
    window.resizeTo(Math.min(1280, window.screen.availWidth), Math.min(800, window.screen.availHeight));
  }
  firstSize();

  // 읽기 전용 화면: 창이 앞으로 올 때 data.js를 다시 읽어, stats가 그 사이 새로 만들었으면 화면을 다시 연다
  if (API_MODE === "static") {
    const made = window.TRACKER_DATA.generated_at;
    window.addEventListener("focus", () => {
      const script = document.createElement("script");
      script.src = `data.js?${Date.now()}`;
      script.onload = () => { script.remove(); if (window.TRACKER_DATA.generated_at !== made) window.location.reload(); };
      script.onerror = () => script.remove();
      document.head.append(script);
    });
  }

  window.TrackerAPI = Object.freeze({
    /** 창 제목: "글 · poe2-tracker 통계". 프로그램이 떠 있는 통계 창을 이 끝으로 찾는다(tracker/statswindow.py) */
    title: (text) => { document.title = `${text} · ${BASE_TITLE}`; },
    /** 묶음을 가리키는 글: 이름이 있으면 "이름 · 묶음 3", 없으면 "묶음 3". 화면에는 글자로만 넣는다 */
    batchLabel: (id, name) => (name ? `${name} · 묶음 ${id}` : `묶음 ${id}`),
    mode: API_MODE,
    /** static 구현: stats가 이 화면을 만든 시각. 그 밖은 null */
    generatedAt: API_MODE === "static" ? window.TRACKER_DATA.generated_at : null,
    mockScenario: API_MODE === "mock" ? mockScenario() : null,
    mockScenarios: API_MODE === "mock" ? window.TrackerMock.scenarios : null,
    /** 편집 서버로 열었을 때만: 기록 고치기(edit.js가 쓴다). 그 밖은 null */
    editing,
    /** 쓰는 요청(편집 서버로 고치기)을 보낸 뒤마다 fn()을 부른다. 화면이 읽어 둔 응답을 버리는 데 쓴다 */
    afterWrite: (fn) => { if (typeof fn === "function") writeHooks.push(fn); },
    /** 편집 서버에 닿지 못했을 때마다 fn()을 부른다(edit.js가 서버가 꺼졌는지 확인한다) */
    onLost: (fn) => { if (typeof fn === "function") lostHooks.push(fn); },
    SERVER_OFF,
    ApiError,
    /** 리그 목록과 지금 설정된 리그 */
    leagues: () => impl.leagues(),
    /** 리그의 묶음 목록과 시세 상태. league를 빼면 지금 설정된 리그 */
    batches: (league) => impl.batches(league),
    /** 묶음 하나: 묶음 요약, 판 목록, 아이템 합계 */
    batch: (id) => impl.batch(id),
    /** 판 하나: 판 요약, 캡처, 아이템, 모름 칸 */
    run: (id) => impl.run(id),
    /** 리그의 옵션 분석: 옵션별 있는/없는 판 비교와 서판 조합 비교. league를 빼면 지금 설정된 리그 */
    options: (league) => impl.options(league),
    /** 리그의 모름 칸 몰아 보기: 같아 보이는 칸끼리 묶은 모름 칸. league를 빼면 지금 설정된 리그 */
    unknown: (league) => impl.unknown(league),
    /** 사망한 판과 경로석 옵션별 사망률 */
    deaths: (league) => impl.deaths(league),
    /** 글자 기준 모양의 상태(칸 크기마다 있는지, 미룬 캡처 수). 없으면 null */
    marks: () => impl.marks(),
    /** 게임 검색창에 붙여 넣을 정규식 {items: [{id, kind, name, text}]}. 리그와 상관없다 */
    regexes: () => impl.regexes(),
  });
})();
