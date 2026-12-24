/* 모의 데이터. 실제 기록이 아니다.
 *
 * DB(`data/runs.sqlite`)의 표와 같은 모양의 행을 만들어 둔다. 응답 모양으로 바꾸는 계산은 api.js의 모의 구현이
 * 한다(파이썬 쪽 tracker/report.py의 collect와 같은 규칙). file://로 열어도 돌아가야 해서 JSON 파일을 fetch하지
 * 않고 스크립트로 넣는다.
 *
 * - 아이템 이름과 id는 자리 표시다("모의 화폐 A", mock-currency-a). 게임의 아이템 이름은 쓰지 않는다
 *   (docs/decisions.md 2026-12-09: 게임에서 나온 데이터를 프로그램에 넣어 나눠 주지 않기 위해).
 *   분류(category)만 poe.ninja의 분류 이름을 써서 화면의 분류별 글자색을 확인할 수 있게 했다. 단가는 모의 값이다.
 * - 맵 지역 ID도 자리 표시다(MapSample...).
 * - 서판·경로석 원문은 견본이 없어 자리 표시 문구만 넣었다. 실제 게임 문구가 아니다.
 * - 같은 결과가 나오도록 고정된 씨앗의 난수를 쓴다.
 */
(function () {
  "use strict";

  function rng(seed) {
    return function () {
      seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // 모의 아이템: id(poe.ninja 시세 항목 id), 분류, 한국어 이름, 칸 하나에 쌓이는 개수 범위, 뽑힐 무게
  const ITEMS = {
    "mock-currency-a": { category: "Currency", name: "모의 화폐 A", max: 6, weight: 20 },
    "mock-currency-b": { category: "Currency", name: "모의 화폐 B", max: 4, weight: 14 },
    "mock-currency-c": { category: "Currency", name: "모의 화폐 C", max: 2, weight: 6 },
    "mock-currency-d": { category: "Currency", name: "모의 화폐 D", max: 2, weight: 5 },
    "mock-currency-e": { category: "Currency", name: "모의 화폐 E", max: 3, weight: 8 },
    "mock-currency-f": { category: "Currency", name: "모의 화폐 F", max: 5, weight: 18 },
    "mock-currency-g": { category: "Currency", name: "모의 화폐 G", max: 2, weight: 9 },
    "mock-currency-h": { category: "Currency", name: "모의 화폐 H", max: 3, weight: 6 },
    "mock-material-a": { category: "Verisium", name: "모의 재료 A", max: 4, weight: 6 },
    "mock-currency-i": { category: "Currency", name: "모의 화폐 I", max: 1, weight: 1 },
    "mock-currency-j": { category: "Currency", name: "모의 화폐 J", max: 1, weight: 0 },
    "mock-currency-k": { category: "Currency", name: "모의 화폐 K", max: 1, weight: 0 },
  };

  // 모의 단가(디바인). 실제 시세가 아니다.
  const UNIT_DIVINE = {
    "Currency": {
      "mock-currency-a": 0.0005, "mock-currency-b": 0.0005, "mock-currency-c": 0.002,
      "mock-currency-d": 0.003, "mock-currency-e": 0.0025, "mock-currency-f": 0.0007, "mock-currency-g": 0.17,
      "mock-currency-h": 0.0001, "mock-currency-i": 0.85, "mock-currency-j": 1, "mock-currency-k": 0.5,
    },
    "Verisium": { "mock-material-a": 0.18 },
  };
  const CHAOS_PER_DIVINE = 6.0;

  const PLACEHOLDER_TABLETS = "(견본 텍스트 없음, 자리 표시)\n(복사한 서판 원문이 줄바꿈까지 그대로 여기에 보입니다)";
  const PLACEHOLDER_WAYSTONE = "(견본 텍스트 없음, 자리 표시)";
  // 캡처 격자(DB의 captures.grid와 같은 모양: 화면 좌표의 첫 칸 x, y, 칸 간격, 열·행 수, 복사한 영역의 left, top)
  const GRID_10 = { x: 1271, y: 590, pitch: 52.64, cols: 10, rows: 5, left: 1263, top: 582 };
  const GRID_12 = { x: 1271, y: 590, pitch: 52.62, cols: 12, rows: 5, left: 1263, top: 582 };
  const MARGIN = 8;   // tracker/capture.py의 MARGIN과 같게(칸 둘레 8픽셀)
  const AREAS = ["MapSampleE", "MapSampleA", "MapSampleB", "MapSampleC", "MapSampleD"];
  const AREA_NAMES = { MapSampleA: "예시 맵 가", MapSampleB: "예시 맵 나", MapSampleC: "예시 맵 다" };   // 나머지는 이름을 모르는 맵

  // 묶음 계획. skip: 캡처를 깜빡해 뺀 판(순번), big: 큰 드롭이 있는 판, multi: 캡처가 둘인 판(다시 들어갔다 옴),
  // died: 죽어서 끝난 판, unanalyzed: 아직 분석하지 않은 판, pending: 마지막 판이 끝났지만 아직 캡처 없음(열린 묶음),
  // masters: 대가를 [대가, 판 수] 순서로(나머지 판은 모름)
  const PLAN = [
    { id: 1, start: "2026-12-05 20:10:00", runs: 10, tablets: true, unknownRate: 0.3 },
    { id: 2, start: "2026-12-06 21:02:00", runs: 11, skip: [4], unknownRate: 0.2, deaths: [6], died: [4, 9] },
    { id: 3, start: "2026-12-07 19:45:00", runs: 10, big: [6], multi: [2], tablets: true, waystones: [1, 2, 3], unknownRate: 0.4, masters: [["doryani", 6], ["jado", 4]] },
    { id: 4, start: "2026-12-08 22:15:00", runs: 10, skip: [7], unknownRate: 0.1, masters: [["jado", 10]] },
    { id: 5, start: "2026-12-09 20:30:00", runs: 5, open: true, unanalyzed: [4], pending: true, unknownRate: 0.3, masters: [["hilda", 2]] },
  ];
  // 고를 수 있는 대가(설정 atlas_masters와 같은 모양)
  const MASTERS = [{ id: "doryani", name: "도리아니" }, { id: "jado", name: "자도" }, { id: "hilda", name: "힐다" }];

  function parse(ts) {
    const [d, t] = ts.split(" ");
    const [y, mo, da] = d.split("-").map(Number);
    const [h, mi, s] = t.split(":").map(Number);
    return new Date(y, mo - 1, da, h, mi, s);
  }

  function fmt(date) {
    const p = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())} `
      + `${p(date.getHours())}:${p(date.getMinutes())}:${p(date.getSeconds())}`;
  }

  function addSeconds(ts, s) {
    return fmt(new Date(parse(ts).getTime() + Math.round(s) * 1000));
  }

  function pickItem(r) {
    const ids = Object.keys(ITEMS).filter((id) => ITEMS[id].weight > 0);
    const total = ids.reduce((a, id) => a + ITEMS[id].weight, 0);
    let x = r() * total;
    for (const id of ids) {
      x -= ITEMS[id].weight;
      if (x < 0) return id;
    }
    return ids[0];
  }

  function build() {
    const r = rng(20261209);
    const batches = [], runs = [], captures = [], rewards = [];
    let runId = 0, capId = 0, rewardId = 0;

    function addRewards(cid, opts) {
      const cells = [];
      const n = 4 + Math.floor(r() * 10);
      for (let i = 0; i < n; i++) {
        const id = pickItem(r);
        cells.push({ item_id: id, count: 1 + Math.floor(r() * ITEMS[id].max) });
      }
      if (opts.big) {
        cells.push({ item_id: "mock-currency-j", count: 2 }, { item_id: "mock-currency-j", count: 3 },
          { item_id: "mock-currency-k", count: 1 });
      }
      let unknown = 0;
      if (r() < opts.unknownRate) {
        const kinds = [
          { guess: "모의 화폐 A 외 2종", count: 3 },        // 아이콘은 알았지만 등급 표시를 못 읽음
          { guess: null, count: null },                       // 시세 항목이 아닌 것(레어 장비 등)
          { known: "mock-currency-g", count: null },                    // 아이템은 알았지만 개수를 못 읽음
          { guess: "모의 화폐 F 외 2종", count: 1 },
        ];
        const k = 1 + Math.floor(r() * 3);
        for (let i = 0; i < k; i++) cells.push(Object.assign({ unknown: true }, kinds[Math.floor(r() * kinds.length)]));
      }
      cells.forEach((c, i) => {
        const row = Math.floor(i / 10), col = i % 10;
        rewardId += 1;
        if (c.unknown) {
          unknown += 1;
          const item = c.known ? ITEMS[c.known] : null;
          rewards.push({
            id: rewardId, capture_id: cid, row, col,
            item_id: c.known || null, category: item ? item.category : null, name: item ? item.name : null,
            count: c.count, guess: c.guess || null,
          });
        } else {
          const item = ITEMS[c.item_id];
          rewards.push({
            id: rewardId, capture_id: cid, row, col, item_id: c.item_id, category: item.category,
            name: item.name, count: c.count, guess: null,
          });
        }
      });
      return unknown;
    }

    for (const p of PLAN) {
      batches.push({
        id: p.id, name: p.id === 2 ? "모의 이름 가" : null, league: "Standard", started_at: p.start, closed_at: null,
        tablets: p.tablets ? PLACEHOLDER_TABLETS : null,
      });
      const masters = (p.masters || []).flatMap(([id, n]) => Array(n).fill(id));
      let at = p.start;
      for (let n = 1; n <= p.runs; n++) {
        runId += 1;
        const seconds = 140 + Math.floor(r() * 190);
        const last = n === p.runs;
        const run = {
          id: runId, batch_id: p.id, area: AREAS[Math.floor(r() * AREAS.length)],
          seed: Math.floor(r() * 4294967295), level: 79 + Math.floor(r() * 4),
          started_at: at, ended_at: addSeconds(at, seconds), seconds,
          deaths: (p.deaths || []).includes(n) || (p.died || []).includes(n) ? 1 : 0, died: (p.died || []).includes(n), status: "completed",
          waystone: (p.waystones || []).includes(n) ? PLACEHOLDER_WAYSTONE : null, master: masters[n - 1] || null,
        };
        run.area_name = AREA_NAMES[run.area] || null;
        runs.push(run);
        if ((p.skip || []).includes(n)) {
          run.status = "skipped";
        } else if (!(p.pending && last)) {
          const shots = (p.multi || []).includes(n) ? 2 : 1;
          for (let s = 0; s < shots; s++) {
            capId += 1;
            const taken = addSeconds(run.ended_at, 15 + s * 240);
            const analyzed = !(p.unanalyzed || []).includes(n);
            // 두 번째 캡처는 설정을 바꾼 뒤(12열) 찍은 것으로 둔다: 캡처마다 격자가 다를 수 있다
            const grid = s === 1 ? GRID_12 : GRID_10;
            const cap = {
              id: capId, run_id: run.id, taken_at: taken, grid, image: `run${run.id}_${s + 1}.png`,
              analyzed_at: analyzed ? addSeconds(p.open ? "2026-12-09 22:05:00" : run.ended_at, p.open ? 0 : 3600) : null,
              unknown: null, excluded: null,
            };
            captures.push(cap);
            if (analyzed) {
              // 뺀 경로석·서판(captures.excluded): 캡처 셋 중 하나에 맨 아랫줄 세 칸과 장비(2x3칸) 하나
              cap.excluded = capId % 3 ? [] : ["waystone", "tablet", "jewel"].map((kind, i) => ({ row: grid.rows - 1, col: i, kind }))
                .concat({ row: grid.rows - 3, col: grid.cols - 2, kind: "large", rows: 3, cols: 2 });
              cap.unknown = addRewards(cap.id, {
                big: (p.big || []).includes(n) && s === 0,
                unknownRate: s === 1 ? 1 : p.unknownRate,   // 캡처가 둘인 판의 두 번째 캡처에는 모름 칸을 꼭 둔다(화면 확인용)
              });
            }
          }
          if (shots > 1) {    // 캡처 뒤 같은 맵에 다시 들어갔다 옴: 맵 안 시간이 늘고 끝난 시각이 늦어진다
            run.seconds += 70;
            run.ended_at = addSeconds(run.ended_at, 240);
          }
        }
        at = addSeconds(run.ended_at, 40 + Math.floor(r() * 80));
      }
      if (!p.open) batches[batches.length - 1].closed_at = addSeconds(at, 30);
    }
    return { batches, runs, captures, rewards };
  }

  function table(unitDivine) {
    const out = {};
    for (const id of Object.keys(unitDivine)) out[id] = [unitDivine[id], unitDivine[id] * CHAOS_PER_DIVINE];
    return out;
  }

  // 시세 상태. pricing.PriceBasis와 같은 내용(리그마다): times {분류: 기준 시각}, stale [분류], missing [분류], error
  function basis(scenario) {
    const fresh = "2026-12-09 22:06:41";
    const old = "2026-12-08 23:10:05";
    const offline = "<urlopen error [WinError 10061] 대상 컴퓨터에서 연결을 거부했으므로 연결하지 못했습니다>";
    const prices = { Currency: table(UNIT_DIVINE.Currency), Verisium: table(UNIT_DIVINE.Verisium) };
    if (scenario === "none") {
      return { Standard: { times: {}, stale: [], missing: ["Currency", "Verisium"], error: `Standard Currency: ${offline}`, prices: {} } };
    }
    if (scenario === "stale") {
      return {
        Standard: {
          times: { Currency: old, Verisium: "2026-12-08 23:10:07" }, stale: ["Currency", "Verisium"], missing: [],
          error: `Standard Currency: ${offline}`, prices,
        },
      };
    }
    if (scenario === "partial") {
      return {
        Standard: {
          times: { Currency: fresh }, stale: [], missing: ["Verisium"],
          error: "Standard Verisium: HTTP Error 503: Service Unavailable", prices: { Currency: prices.Currency },
        },
      };
    }
    return { Standard: { times: { Currency: fresh, Verisium: "2026-12-09 22:06:43" }, stale: [], missing: [], error: null, prices } };
  }

  /* 모의 캡처 이미지. 게임 화면이 아니라 격자 선과 "모의 캡처" 글자만 있는 자리 표시 SVG다.
     아이템이 있는 칸은 무늬 없는 회색 네모로만 표시한다(아이콘을 흉내 내지 않는다).
     크기는 실제 캡처처럼 격자와 둘레 MARGIN픽셀이다. 서버가 PNG 머리에서 읽어 줄 width, height를 흉내 낸다. */
  function captureImage(cap, cells) {
    const g = cap.grid;
    const cell = Math.round(g.pitch);
    const at = (i, o, start) => Math.round(start + i * g.pitch) - o;
    const width = at(g.cols - 1, g.left, g.x) + cell + MARGIN;
    const height = at(g.rows - 1, g.top, g.y) + cell + MARGIN;
    const parts = [`<rect width="${width}" height="${height}" fill="#121316"/>`];
    for (const c of cells.concat(cap.excluded || [])) {
      const x = at(c.col, g.left, g.x), y = at(c.row, g.top, g.y);
      parts.push(`<rect x="${x + 7}" y="${y + 7}" width="${at(c.col + (c.cols || 1) - 1, g.left, g.x) + cell - 14 - x}" height="${at(c.row + (c.rows || 1) - 1, g.top, g.y) + cell - 14 - y}" rx="3" fill="#2b2d33"/>`);
    }
    const x0 = at(0, g.left, g.x), y0 = at(0, g.top, g.y);
    const x1 = at(g.cols - 1, g.left, g.x) + cell, y1 = at(g.rows - 1, g.top, g.y) + cell;
    for (let c = 0; c <= g.cols; c++) {
      const x = c === g.cols ? x1 : at(c, g.left, g.x);
      parts.push(`<line x1="${x + 0.5}" y1="${y0}" x2="${x + 0.5}" y2="${y1}" stroke="#3c3f46"/>`);
    }
    for (let r = 0; r <= g.rows; r++) {
      const y = r === g.rows ? y1 : at(r, g.top, g.y);
      parts.push(`<line x1="${x0}" y1="${y + 0.5}" x2="${x1}" y2="${y + 0.5}" stroke="#3c3f46"/>`);
    }
    parts.push(`<text x="${width / 2}" y="${height / 2 - 6}" text-anchor="middle" font-family="sans-serif" font-size="26" fill="#8a8d95" fill-opacity="0.55">모의 캡처 #${cap.id}</text>`,
      `<text x="${width / 2}" y="${height / 2 + 20}" text-anchor="middle" font-family="sans-serif" font-size="13" fill="#8a8d95" fill-opacity="0.55">자리 표시 그림 · 실제 화면이 아님 · ${g.cols}x${g.rows}칸</text>`);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">${parts.join("")}</svg>`;
    return { url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`, width, height };
  }

  window.TrackerMock = {
    captureImage,
    scenarios: {
      fresh: "시세 최신",
      stale: "새로 받지 못함",
      partial: "일부 분류 시세 없음",
      none: "시세 없음",
      empty: "빈 리그",
      error: "서버 오류",
    },
    data(scenario) {
      const db = build();
      if (scenario === "empty") return { current: "Hardcore", masters: MASTERS, db, basis: basis("fresh"), min_unit_divine: 0 };
      return { current: "Standard", masters: MASTERS, db, basis: basis(scenario), min_unit_divine: 0 };
    },
  };
})();
