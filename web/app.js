/* 통계 화면. 데이터는 window.TrackerAPI(api.js)로만 얻는다. 고치기는 edit.js(편집 서버로 열었을 때만).
 *
 * 메뉴는 목적별 넷(사용자 결정 2026-12-22, docs/web-api.md "화면 구성 (2026-12-22)"): 요약 / 기록 / 옵션 비교 / 정리할 것.
 * 주소의 # 뒤로 화면을 고른다(파일로 열어도 되게). <리그>가 없으면 지금 설정된 리그:
 *   #/, #/league/<리그>      요약(첫 화면): 리그 전체의 흐름
 *   #/records[/<리그>]       기록: 왼쪽 묶음 목록, 오른쪽에 고른 묶음(처음에는 목록의 첫 묶음)
 *   #/batch/<id>             기록에서 그 묶음을 고른 것
 *   #/run/<id>               기록에서 그 판까지 고른 것(판에서 얻은 것이 판 표 아래에)
 *   #/todo[/<리그>]          정리할 것: 알아보지 못한 칸, 아직 분석 안 된 판, 최근에 고친 것
 *   #/<이름>[/<리그>]        window.TrackerViews에 등록된 화면: options(옵션 비교), deaths(사망), regex(정규식), unknown·glyphs(정리할 것의 아래 화면)
 * 예전 화면의 주소(#/, #/league, #/batch, #/run, #/options, #/unknown, #/glyphs)는 모두 위의 맞는 자리로 간다.
 * 화면에 넣는 글자는 모두 textContent로 넣는다(서판·경로석 원문은 사용자가 복사한 글이라 HTML로 해석하지 않는다).
 *
 * 다른 화면 붙이기: app.js보다 먼저 부르는 파일에서
 *   window.TrackerViews = window.TrackerViews || {};
 *   window.TrackerViews.options = { label: "옵션 비교", render: async (ctx) => { ... } };
 * 를 두면 메뉴(index.html의 data-slot="options" 자리, 없으면 끝에 새로)가 보이고 #/options, #/options/<리그>가 render를 부른다.
 * menu: "todo"를 주면 메뉴를 늘리지 않고 그 메뉴 아래 화면이 된다. ctx: {main, league, api, h, alive()(false면 다른 화면으로
 * 넘어간 것이니 그리지 말 것), showBasis(prices, hasBatches), showLeague(name), leagueLabel(name), todoLink()(← 정리할 것), fmt,
 * parts {sortTable, tile, emptyState, getSort, setSort}}. render 안의 오류(api.ApiError)는 오류 화면으로 보인다.
 *
 * 키보드: 기록에서 / 는 찾기 칸으로, [ ] 는 앞뒤 묶음(판을 고른 주소면 앞뒤 판)으로. 링크는 Enter와 Space 모두 듣는다.
 * 정렬과 거르기는 이 브라우저의 localStorage에 남긴다(다음에 열어도 같게). 저장하지 못하면 그냥 넘어간다.
 * 읽은 응답은 메모리에 두고, 쓰는 요청을 보내면 모두 버린다(api.afterWrite).
 */
(function () {
  "use strict";

  const api = window.TrackerAPI;
  const $main = document.getElementById("main");
  const $basis = document.getElementById("basis");
  const $leagueNote = document.getElementById("league-note");
  const $foot = document.getElementById("foot");
  const $tabs = document.getElementById("tabs");
  const $marksNote = document.getElementById("marks-note");
  const views = window.TrackerViews || {};

  const NO_LEAGUE = "(리그 기록 없음)";
  let leagues = null;         // api.leagues() 결과
  let renderToken = 0;        // 늦게 온 응답이 새 화면을 덮지 않게

  // 정렬·필터 상태. 이 브라우저에 남긴다(file://에서도 Chrome·Edge는 localStorage를 쓴다). 못 쓰면 이 창에서만
  const PREFS_KEY = "poe2-tracker.stats.v1";
  const prefs = (() => {
    try {
      const got = JSON.parse(window.localStorage.getItem(PREFS_KEY));
      return got && typeof got === "object" ? got : {};
    } catch (err) {
      return {};
    }
  })();
  function savePrefs() {
    try {
      window.localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch (err) {
      // 저장하지 못해도 화면은 그대로 쓴다
    }
  }
  if (!prefs.sorts || typeof prefs.sorts !== "object") prefs.sorts = {};
  if (!prefs.filter || typeof prefs.filter !== "object") prefs.filter = {};
  const sorts = prefs.sorts;  // 표마다 정렬 상태 {key, dir}

  // 읽어 둔 응답: 리그의 묶음 목록, 묶음, 판, 옵션 비교(요약 화면의 카드). 편집 서버에 쓰는 요청을 보낼 때마다(어느 화면에서
  // 고쳤든) 버린다. editCtx의 reload·forget과 [다시 불러오기]도 버린다. 못 읽은 것은 남기지 않는다
  const listData = new Map();
  const batchData = new Map();
  const runData = new Map();
  const optionData = new Map();
  let rec = null;             // 지금 그려진 [기록] 화면(buildRecords)
  function forgetData() {
    for (const m of [listData, batchData, runData, optionData]) m.clear();
    if (rec) rec.stale = true;
  }
  if (typeof api.afterWrite === "function") api.afterWrite(forgetData);
  function cached(map, id, load) {
    let got = map.get(id);
    if (!got) {
      got = load();
      map.set(id, got);
      got.catch(() => { if (map.get(id) === got) map.delete(id); });
    }
    return got;
  }
  const loadList = (league) => cached(listData, league, () => api.batches(league));
  const loadBatch = (id) => cached(batchData, Number(id), () => api.batch(id));
  const loadRun = (id) => cached(runData, Number(id), () => api.run(id));

  // ---- DOM 도우미

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  // 화면 안 이동 링크. 단추처럼 Space로도 눌리게(Enter는 링크가 스스로 듣는다)
  function goLink(attrs, ...kids) {
    const a = h("a", attrs, ...kids);
    a.addEventListener("keydown", (e) => { if (e.key === " " && e.target === a) { e.preventDefault(); a.click(); } });
    return a;
  }

  // ---- 숫자와 시각

  const nf = (digits) => new Intl.NumberFormat("ko-KR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const NF0 = nf(0), NF2 = nf(2);

  function fmtTime(seconds) {
    if (seconds === null || seconds === undefined) return "-";
    let s = Math.floor(seconds);
    const hh = Math.floor(s / 3600); s -= hh * 3600;
    const mm = Math.floor(s / 60); s -= mm * 60;
    const p = (n) => String(n).padStart(2, "0");
    return hh ? `${hh}:${p(mm)}:${p(s)}` : `${mm}:${p(s)}`;
  }

  // 읽기 쉬운 시간: "2시간 47분", "3분 54초", "40초"
  function fmtSpan(seconds) {
    if (seconds === null || seconds === undefined) return "-";
    const s = Math.floor(seconds), hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
    if (hh) return mm ? `${hh}시간 ${mm}분` : `${hh}시간`;
    if (mm) return ss ? `${mm}분 ${ss}초` : `${mm}분`;
    return `${ss}초`;
  }

  const fmtDiv = (v) => (v === null || v === undefined ? "-" : NF2.format(v));
  const fmtChaos = (v) => (v === null || v === undefined ? "-" : NF0.format(v));
  const fmtInt = (v) => (v === null || v === undefined ? "-" : NF0.format(v));

  // 단가: 보통은 소수 digits자리. 그보다 작으면 "< 0.01" 대신 유효 숫자 두 자리(0.0025)로 보인다(싼 화폐의 단가 비교)
  function fmtUnit(v, digits) {
    if (v === null || v === undefined) return "-";
    const min = Math.pow(10, -digits);
    return v > 0 && v < min ? String(Number(v.toPrecision(2))) : nf(digits).format(v);
  }

  // "2026-12-09 22:06:41" -> "12-09 22:06"
  const fmtShort = (ts) => (ts ? ts.slice(5, 16) : "-");
  const fmtStamp = (ts) => (ts ? ts.slice(0, 16) : "-");

  // ---- 시세 상태 (머리줄 오른쪽에 작게. 누르면 자세한 내용)

  const NOT_YET = "이 분류의 시세를 아직 받지 않았습니다. 은신처에서 [통계]를 누르면 받습니다.";
  const notYet = (prices, category) => !prices.error && prices.missing_categories.includes(category);

  // 분류마다 받은 때가 한 시간 넘게 다르면(받아 둔 것을 함께 씀) 가장 늦은 때만 보이지 않고 범위로
  const spread = (prices) => !!prices.from && Date.parse(prices.to.replace(" ", "T")) - Date.parse(prices.from.replace(" ", "T")) > 3600000;
  function priceWhen(prices) {
    const from = fmtShort(prices.from), to = fmtShort(prices.to);
    if (!spread(prices)) return to;
    return prices.from.slice(0, 10) === prices.to.slice(0, 10) ? `${from} ~ ${to.slice(6)}` : `${from.slice(0, 5)} ~ ${to.slice(0, 5)}`;
  }

  function renderBasis(prices, hasBatches) {
    $basis.replaceChildren();
    if (!prices) return;
    const from = fmtStamp(prices.from), to = fmtStamp(prices.to);
    const missing = prices.missing_categories, lines = [];
    let kind, label;
    if (prices.state === "none" && !missing.length && !prices.error) {
      // 받을 분류가 없어 시세를 받지 않은 것(오류가 아니다). 시세는 아이템을 알아본 보상의 분류만 받는다(stats의 price_basis)
      kind = "idle"; label = "시세 받지 않음";
      lines.push(hasBatches ? "아이템을 알아본 보상이 아직 없어 시세를 받지 않았습니다. 캡처를 분석한 뒤 통계를 다시 열면 받습니다."
        : "기록된 보상이 없어 시세를 받지 않았습니다.");
    } else if (prices.state === "none") {
      kind = "crit"; label = "시세 없음";
      lines.push("시세를 받지 못해 가치 없이 아이템 개수만 보여 줍니다.");
    } else {
      const when = `기준 시각 ${from === to ? from : `${from} ~ ${to}`} · ${prices.source}`;
      if (prices.state === "stale") { kind = "warn"; label = `지난 시세 ${priceWhen(prices)}`; lines.push(`새로 받지 못해 받아 둔 시세로 계산했습니다. ${when}`); }
      else if (missing.length) { kind = "warn"; label = `일부 시세 없음 ${priceWhen(prices)}`; lines.push(when); }
      else { kind = "good"; label = `시세 ${priceWhen(prices)}`; lines.push(`가치는 이 시세로 계산했습니다. ${when}`); }
      if (prices.stale_categories.length) lines.push(`새로 받지 못한 분류: ${prices.stale_categories.join(", ")}`);
      else if (spread(prices)) lines.push("분류마다 시세를 받은 때가 다릅니다. 은신처에서 [통계]를 누르면 새로 받습니다.");
      if (prices.min_unit_divine) lines.push(`단가 ${prices.min_unit_divine} 디바인 미만 아이템은 뺐습니다.`);
    }
    if (missing.length) {
      lines.push(`시세가 없어 가치에 넣지 않은 분류: ${missing.join(", ")}`);
      if (!prices.error) lines.push(NOT_YET);
    }
    if (prices.error) lines.push(`받지 못한 까닭: ${prices.error}`);
    $basis.append(h("details", { class: `price ${kind}` },
      h("summary", { title: "누르면 시세 자세히" }, h("span", { class: "price-dot", "aria-hidden": "true" }), label),
      h("ul", { class: "price-more" }, lines.map((t) => h("li", { text: t })))));
  }
  // 펼친 시세 설명은 바깥을 누르거나 Esc로 닫는다
  document.addEventListener("click", (e) => {
    const box = $basis.querySelector("details");
    if (box && box.open && !box.contains(e.target)) box.open = false;
  });

  const leagueHref = (name) => `#/league/${encodeURIComponent(name)}`;
  const leagueLabel = (name) => (name === "" ? NO_LEAGUE : name);
  const isCurrent = (league) => league === undefined || league === null || (leagues && league === leagues.current);
  // 메뉴 이름과 리그로 주소를. 지금 설정된 리그면 리그를 붙이지 않는다
  function viewHref(name, league) {
    if (name === "home") return isCurrent(league) ? "#/" : leagueHref(league);
    return `#/${encodeURIComponent(name)}${isCurrent(league) ? "" : `/${encodeURIComponent(league)}`}`;
  }

  // ---- 다른 리그: 평소에는 지금 리그만 보인다. 기록이 있는 다른 리그가 있을 때만 요약의 맨 아래에서 고른다(사용자 결정 2026-12-25)

  const otherLeagues = (shown) => leagues.leagues.filter((lg) => lg.batches && lg.name !== shown && !isCurrent(lg.name));

  function leaguePicker(shown) {
    const others = otherLeagues(shown);
    return others.length ? h("details", { class: "other-leagues" }, h("summary", { text: "다른 리그 기록 보기" }),
      h("ul", null, others.map((lg) => h("li", null, goLink({ class: "link", href: leagueHref(lg.name), text: `${leagueLabel(lg.name)} (묶음 ${fmtInt(lg.batches)}개)` }))))) : null;
  }

  function renderLeagueNote(shown) {
    if (!$leagueNote) return;
    $leagueNote.hidden = isCurrent(shown);
    $leagueNote.replaceChildren(...($leagueNote.hidden ? [] : [h("span", { text: `다른 리그의 기록을 보고 있습니다: ${leagueLabel(shown)}` }),
      goLink({ class: "link", href: "#/", text: "지금 리그로 돌아가기" })]));
  }

  // ---- 정렬되는 표

  /* columns: [{key, label, num, value(row) -> 정렬 값, cell(row) -> 글자나 노드, title, cls}]
     opts.persist: 정렬 상태를 남길 이름(같은 종류의 표끼리 같이 쓴다).
     opts.limit: 정렬한 뒤 앞의 몇 줄만 그린다(wrap.sortedRows에는 모두 있다)
     칸에 value가 없으면 그 칸으로는 정렬하지 않는다(모든 칸에 없으면 받은 순서 그대로, 정렬 단추 없음)
     opts.pick: 줄을 고르는 표 {href(row), key(row), isOn(row)}. 첫 칸이 링크가 되고, 줄의 다른 곳을 눌러도 그 링크로 간다
       (줄 안의 다른 단추·링크·끌어서 글 고르기는 그대로). 고른 줄은 is-picked와 aria-current */
  function sortTable(id, columns, rows, opts) {
    opts = opts || {};
    const name = opts.persist || id;
    let state = sorts[name];
    // 남겨 둔 상태가 이 표에 없는 칸이면(시세 없음 등) 이 표만 기본값으로(남겨 둔 것은 지우지 않는다)
    if (!state || !columns.some((c) => c.key === state.key && c.value) || (state.dir !== "asc" && state.dir !== "desc")) {
      state = { key: opts.sortKey || columns[0].key, dir: opts.sortDir || "asc" };
    }
    const col = columns.find((c) => c.key === state.key) || columns[0];
    const sorted = !col.value ? rows.slice() : rows.slice().sort((a, b) => {
      const va = col.value(a), vb = col.value(b);
      const na = va === null || va === undefined, nb = vb === null || vb === undefined;
      if (na || nb) return na === nb ? 0 : na ? 1 : -1;      // 값 없음은 방향과 상관없이 끝에
      const c = typeof va === "string" ? va.localeCompare(vb, "ko") : va - vb;
      return state.dir === "asc" ? c : -c;
    });

    const thead = h("thead", null, h("tr", null, columns.map((c) => {
      const active = c.key === state.key;
      const th = h("th", {
        scope: "col", class: [c.num ? "num" : "", c.cls || ""].join(" ").trim() || null,
        "aria-sort": active ? (state.dir === "asc" ? "ascending" : "descending") : null,
      });
      if (c.value) {
        th.append(h("button", {
          type: "button", class: "sort", title: c.title || null, "data-key": c.key,
          onclick: () => {
            if (state.key === c.key) state.dir = state.dir === "asc" ? "desc" : "asc";
            else { state.key = c.key; state.dir = c.num ? "desc" : "asc"; }
            sorts[name] = state;
            savePrefs();
            if (opts.onSort) opts.onSort();
            else wrap.replaceWith(sortTable(id, columns, rows, opts));
            // 다시 그린 표에서 같은 정렬 단추로 초점을 되돌린다
            const again = document.querySelector(`[data-table="${id}"] button[data-key="${c.key}"]`);
            if (again) again.focus();
          },
        }, c.label, h("span", { class: "arrow", "aria-hidden": "true", text: active ? (state.dir === "asc" ? "▲" : "▼") : "" })));
      } else {
        th.textContent = c.label;
      }
      return th;
    })));

    const shown = opts.limit && opts.limit < sorted.length ? sorted.slice(0, opts.limit) : sorted;
    const pick = opts.pick;
    const tbody = h("tbody", null, shown.map((row) => {
      let link = null;
      const tr = h("tr", Object.assign({ class: [opts.rowClass ? opts.rowClass(row) : "", pick ? "row-pick" : ""].join(" ").trim() || null,
        "data-row": pick ? String(pick.key(row)) : null }, opts.rowAttrs ? opts.rowAttrs(row) : {}),
      columns.map((c, i) => {
        let content = c.cell(row);
        if (i === 0 && pick) content = link = goLink({ href: pick.href(row), class: "row-link" }, content);
        const tag = i === 0 ? "th" : "td";
        return h(tag, { scope: i === 0 ? "row" : null, class: [c.num ? "num" : "", c.cls || ""].join(" ").trim() || null }, content);
      }));
      if (!pick) return tr;
      markPicked(tr, pick.isOn(row));
      tr.addEventListener("click", (e) => {
        if (e.target.closest("a, button, input, select, textarea, label, summary")) return;
        const sel = window.getSelection ? window.getSelection() : null;
        if (sel && !sel.isCollapsed && String(sel).trim()) return;
        link.click();
      });
      return tr;
    }));

    const table = h("table", { class: "data" }, opts.caption ? h("caption", { class: "sr", text: opts.caption }) : null, thead, tbody);
    const wrap = h("div", { class: "table-wrap", tabindex: "0", role: "region", "aria-label": opts.caption || null, "data-table": id }, table);
    wrap.sortedRows = sorted;
    return wrap;
  }

  // 고른 줄·카드 표시(.row-link, .bcard-link)
  function markPicked(el, on) {
    el.classList.toggle("is-picked", on);
    const a = el.querySelector("a");
    if (on) a.setAttribute("aria-current", "true");
    else a.removeAttribute("aria-current");
  }

  // ---- 공통 조각

  // 묶음을 가리키는 글 한 줄(글로만 쓰는 곳: 읽는 이름, 창 제목, 링크)과, 이름은 크게 번호는 작게 넣는 조각
  const batchLabel = (b) => window.TrackerAPI.batchLabel(b.id, b.name);
  const batchTitle = (b) => (b.name ? [h("span", { class: "bname", title: b.name, text: b.name }), " ", h("span", { class: "bnum", text: `묶음 ${b.id}` })] : [`묶음 ${b.id}`]);

  function statusPill(batch) {
    if (batch.status === "open") return h("span", { class: "tag open" }, h("span", { class: "dot", "aria-hidden": "true" }), "기록 중");
    if (batch.status === "unanalyzed") return h("span", { class: "tag warn", title: "아직 분석 안 된 판이 있는 묶음", text: "분석 안 된 판 있음" });
    return h("span", { class: "tag", text: "닫힘" });
  }

  // 아틀라스 대가(사용자 결정 2026-12-22): 판에 붙는다. masters는 응답의 대가 목록 [{id, name}]. 모름(null)이면 표시하지 않는다
  const masterName = (masters, id) => (id === null || id === undefined ? null : ((masters || []).find((m) => m.id === id) || { name: id }).name);
  function masterTag(name, title) {
    return name ? h("span", { class: "tag master", title: title || "대가: 이 판에 적힌 아틀라스 대가(맵 안에서 바꾸면 그 판부터 적힘)", text: name }) : null;
  }
  // 묶음 요약: 모두 같으면 이름만, 섞였으면 "도리아니 6 · 자도 4", 모두 모름이면 null
  function masterSummary(masters, b) {
    const got = b.masters || [];
    if (!got.some((m) => m.id !== null)) return null;
    return got.length === 1 ? masterName(masters, got[0].id) : got.map((m) => `${masterName(masters, m.id) || "모름"} ${fmtInt(m.runs)}`).join(" · ");
  }

  function tile(label, value, sub, warn) {
    return h("div", { class: "tile" }, h("div", { class: "tile-label", text: label, title: HELP[label] || null }),
      h("div", { class: "tile-value num" }, value), sub ? h("div", { class: "tile-sub num", text: sub }) : null,
      warn ? h("div", { class: "tile-warn" }, h("span", { class: "flag", "aria-hidden": "true", text: "!" }), warn) : null);
  }

  // 알아보지 못한 칸과 시세가 없는 칸은 다른 것이다(둘 다 가치에 넣지 않는다). 이름 위에 마우스를 올리면 보이는 설명
  const UNKNOWN = "알아보지 못한 칸", UNPRICED = "시세가 없는 칸";
  const HELP = {
    [UNKNOWN]: "캡처에서 무슨 아이템인지, 또는 몇 개인지 읽지 못한 칸. 가치에 넣지 않습니다. [정리할 것]에서 정합니다.",
    [UNPRICED]: "아이템은 알아봤지만 지금 받은 시세에 값이 없는 칸. 가치에 넣지 않습니다.",
  };

  // 분석하지 않은 캡처가 있는 판은 분석이 끝날 때까지 묶음의 판 수, 맵 시간, 가치, 시간당 가치에서 뺀다
  // (사용자 결정 2026-12-09, 계산은 서버가 한다). 화면은 빠진 판이 있다는 것을 알린다
  const inTotals = (r) => r.status === "completed" && r.analyzed;

  // ---- 서판·경로석: 해석한 이름과 옵션을 보이고, 원문은 접어 둔다(stats가 등록할 때 해석해 둔 것. 원문에서 다시 만든다)

  // 묶음의 서판을 한 줄로: "의식 서판 · 환영 서판 ×2". 해석이 없고 원문만 있으면 "원문만"
  function tabletSummary(b) {
    const names = (b.tablet_list || []).map((t) => t.name);
    if (!names.length) return b.tablets ? "원문만" : null;
    const counts = new Map();
    for (const n of names) counts.set(n, (counts.get(n) || 0) + 1);
    return [...counts].map(([n, c]) => (c > 1 ? `${n} ×${c}` : n)).join(" · ");
  }

  // 묶음의 경로석: "15–16등급 · 8/10판"(합계에 든 판 중 등록한 판). 없으면 null
  function waystoneRange(w) {
    if (!w || !w.registered) return null;
    const tier = w.tier_min === null ? "" : w.tier_min === w.tier_max ? `${w.tier_min}등급` : `${w.tier_min}–${w.tier_max}등급`;
    return `${tier ? `${tier} · ` : ""}${w.registered}/${w.runs}판`;
  }

  // 판의 경로석: "15등급 희귀"
  function waystoneShort(info) {
    if (!info) return null;
    return [info.tier !== null && info.tier !== undefined ? `${info.tier}등급` : null, info.rarity].filter(Boolean).join(" ") || "경로석";
  }

  const summaryText = (info) => (info && info.summary || []).map(([k, v]) => `${k} ${v}`).join(" · ");

  function rawDetails(text) {
    return h("details", { class: "raw-details" }, h("summary", { text: "원문 보기" }), h("pre", { class: "raw-text", text }));
  }

  // 아이템 한 장: 이름, 부제(희귀도 등), 요약 수치(칩), 옵션 줄
  function itemCard(title, sub, chips, lead, mods) {
    return h("article", { class: "item-card" },
      h("div", { class: "item-card-title", text: title }),
      sub ? h("div", { class: "item-card-sub", text: sub }) : null,
      chips && chips.length ? h("ul", { class: "chips" }, chips.map((c) => h("li", { class: "chip num", text: c }))) : null,
      lead ? h("p", { class: "item-card-lead", text: lead }) : null,
      mods.length ? h("ul", { class: "mods" }, mods.map((m) => h("li", { text: m.replace(/\n/g, " / ") })))
        : h("p", { class: "muted small", text: "옵션 없음" }));
  }

  function tabletCards(b) {
    const list = b.tablet_list || [];
    return [list.length ? h("div", { class: "cards" }, list.map((t) => itemCard(t.name,
      [t.item_name, t.rarity, t.uses !== null && t.uses !== undefined ? `잔여 ${t.uses}회` : null].filter(Boolean).join(" · "),
      null, t.type, t.mods || []))) : h("p", { class: "muted", text: "해석한 결과가 없어 원문만 보입니다." }),
    b.tablets ? rawDetails(b.tablets) : null];
  }

  function waystoneCards(r) {
    const w = r.waystone_info;
    return [w ? h("div", { class: "cards" }, itemCard(`경로석 ${waystoneShort(w)}`, w.name,
      (w.summary || []).map(([k, v]) => `${k} ${v}`), null, w.mods || [])) : h("p", { class: "muted", text: "해석한 결과가 없어 원문만 보입니다." }),
    r.waystone ? rawDetails(r.waystone) : null];
  }

  function emptyState(title, body) {
    return h("div", { class: "empty" }, h("p", { class: "empty-title", text: title }), body ? h("p", { class: "muted", text: body }) : null);
  }

  function shareBar(share) {
    if (share === null) return "-";
    const pct = Math.max(0, Math.min(1, share));
    const bar = h("span", { class: "share-bar", "aria-hidden": "true" }, h("span", { class: "share-fill" }));
    bar.firstChild.style.setProperty("width", `${(pct * 100).toFixed(1)}%`);
    return h("span", { class: "share" }, bar, h("span", { class: "share-num", text: `${(share * 100).toFixed(1)}%` }));
  }

  // 접힌 영역. 펼칠 때 build()로 채운다(접혀 있으면 이미지나 표를 만들지 않는다). 펼친 이름은 이 페이지가 열려 있는 동안
  // 기억해서, 다른 판을 고르거나 고친 뒤 다시 그려도 그대로다
  const openFolds = new Set();
  function fold(name, label, build, cls) {
    const body = h("div", { class: "fold-body" });
    const box = h("details", { class: `fold${cls ? ` ${cls}` : ""}`, "data-fold": name }, h("summary", { text: label }), body);
    let built = false;
    const sync = () => {
      if (box.open) openFolds.add(name); else openFolds.delete(name);
      if (box.open && !built) { built = true; body.append(...[build()].flat().filter(Boolean)); }
    };
    if (openFolds.has(name)) { box.open = true; sync(); }
    box.addEventListener("toggle", sync);
    return box;
  }

  // ---- 묶음끼리 비교하는 계산. 리그 평균은 묶음들의 합으로 낸 것이다. 규칙은 서버(webdata)가 정한 묶음 합계 그대로

  const pct = (v, avg) => (v === null || v === undefined || !avg ? null : (v / avg - 1) * 100);
  function fmtPct(p) {
    if (p === null) return "-";
    const r = Math.round(p);
    return r === 0 ? "±0%" : `${r > 0 ? "+" : "−"}${Math.abs(r)}%`;
  }
  // 평균 대비: 위·아래를 글자(▲▼)와 함께 보인다(색만으로 가리지 않는다). words: "평균보다 22% 낮음"
  function vsAvg(v, avg, words) {
    const p = pct(v, avg);
    if (p === null) return null;
    const r = Math.round(p);
    const text = !words ? `${Math.abs(r)}%` : r ? `평균보다 ${Math.abs(r)}% ${r > 0 ? "높음" : "낮음"}` : "평균과 같음";
    return h("span", { class: `vs ${r > 0 ? "up" : r < 0 ? "down" : ""}`.trim(), title: `리그 평균 시간당 가치보다 ${fmtPct(p)}` },
      h("span", { "aria-hidden": "true", text: r > 0 ? "▲ " : r < 0 ? "▼ " : "" }), text,
      words ? null : h("span", { class: "sr", text: r > 0 ? " 평균보다 높음" : r < 0 ? " 평균보다 낮음" : " 평균과 같음" }));
  }

  function totals(batches) {
    const t = { runs: 0, seconds: 0, divine: null, chaos: null, unknown: 0, skipped: 0, unanalyzed: 0 };
    for (const b of batches) {
      t.runs += b.run_count; t.seconds += b.seconds; t.unknown += b.unknown_cells; t.skipped += b.skipped_count;
      t.unanalyzed += b.unanalyzed_runs;
      if (b.divine !== null) t.divine = (t.divine || 0) + b.divine;
      if (b.chaos !== null) t.chaos = (t.chaos || 0) + b.chaos;
    }
    t.perHour = t.divine !== null && t.seconds ? t.divine / (t.seconds / 3600) : null;
    t.chaosPerHour = t.chaos !== null && t.seconds ? t.chaos / (t.seconds / 3600) : null;
    return t;
  }

  // 가장 높은·낮은 묶음: 리그 평균(totals)에 들어간 묶음 중에서 고른다. 기록 중인 묶음도 평균에 들어가므로 여기서도 뺄 수 없다.
  // 빼면 가장 높은 묶음이 평균보다 낮게 나올 수 있다(평균은 시간으로 무게를 준 것이라 늘 가장 낮은 값과 높은 값 사이다)
  function extremes(batches) {
    let best = null, worst = null;
    for (const b of batches) {
      if (b.divine_per_hour === null || !b.run_count) continue;
      if (!best || b.divine_per_hour > best.divine_per_hour) best = b;
      if (!worst || b.divine_per_hour < worst.divine_per_hour) worst = b;
    }
    return { best, worst };
  }

  // 리그 하나의 계산을 한 번에: 합계, 최고·최저(시세가 있을 때만)
  function leagueFacts(list) {
    const t = totals(list.batches), priced = list.prices.state !== "none";
    const { best, worst } = priced ? extremes(list.batches) : { best: null, worst: null };
    return { t, priced, avg: priced ? t.perHour : null, best, worst };
  }

  // ---- 정리할 것: 남은 일. 메뉴의 숫자는 일의 가짓수다(칸 수와 판 수는 더할 수 없는 단위라서)

  // 알아보지 못한 칸은 닫힌 묶음의 것만(기록 중인 묶음은 고칠 수 없다). 정리 화면(#/unknown)의 칸 수와 같은 기준
  function todoFacts(list) {
    let unknown = 0, locked = 0, unanalyzed = 0;
    for (const b of list.batches) {
      if (b.status === "open") locked += b.unknown_cells; else unknown += b.unknown_cells;
      unanalyzed += b.unanalyzed_runs;
    }
    const marks = (leagues && leagues.marks) || {};
    const missing = (marks.missing || []).length > 0;     // 숫자를 익히지 않아 분석을 미룬 칸 크기가 있다
    const jobs = [];
    if (unknown) jobs.push(`${UNKNOWN} ${fmtInt(unknown)}칸`);
    if (unanalyzed || missing) jobs.push(unanalyzed ? `아직 분석 안 된 판 ${fmtInt(unanalyzed)}판` : TEACH);
    return { unknown, locked, unanalyzed, missing, jobs };
  }

  function renderBadge(list) {
    const el = $tabs.querySelector(".badge");
    if (!el) return;
    const { jobs } = todoFacts(list);
    el.hidden = !jobs.length;
    el.textContent = String(jobs.length);
    el.setAttribute("title", `남은 일 ${jobs.length}가지: ${jobs.join(", ")}`);
    el.setAttribute("aria-label", `남은 일 ${jobs.length}가지`);
  }

  // 화면마다 머리줄: 메뉴, 다른 리그라는 표시, 시세, 남은 일 숫자
  function renderTop(menu, league, list) {
    renderLeagueNote(league);
    renderMenu(menu, league);
    if (list) {
      renderBasis(list.prices, list.batches.length > 0);
      renderBadge(list);
    }
  }

  // ---- 요약(첫 화면)

  // 막대 그래프는 묶음이 많으면 최근 것만 먼저(전체는 단추로, 막대 폭을 지키고 옆으로 민다)
  const FLOW_RECENT = 30;
  const FLOW_LABELS = 10;     // 이보다 많으면 값은 최고·최저·기록 중에만, 묶음 번호는 띄엄띄엄
  const FLOW_H = 170;         // 막대 자리 높이(px)
  let flowAll = false;

  // 묶음에 붙는 말: 최고·최저(견줄 묶음이 둘은 있어야), 기록 중. 기록 중인 묶음이 최고·최저이면 둘 다 붙는다
  const isAlone = (f) => !!f.best && f.best.id === f.worst.id;
  const rankOf = (b, f) => (isAlone(f) ? null : f.best && b.id === f.best.id ? "최고" : f.worst && b.id === f.worst.id ? "최저" : null);
  const rankClass = { "최고": "is-best", "최저": "is-worst" };

  // 막대에 마우스를 올리거나 초점이 갔을 때의 설명
  function batchTip(b) {
    const row = (k, v, cls) => [h("dt", { text: k }), h("dd", { class: cls || "num", text: v })];
    return [h("div", { class: "tip-title", text: `${batchLabel(b)}${b.status === "open" ? " · 기록 중" : ""}` }),
      h("dl", null, row("시간당", `${fmtDiv(b.divine_per_hour)} div`), row("판", `${b.run_count}판`), row("맵 시간", fmtSpan(b.seconds)),
        row("서판", tabletSummary(b) || "없음", "tip-text"),
        b.unanalyzed_runs ? row("분석 안 된 판", `${b.unanalyzed_runs}판(뺌)`, "tip-warn") : null)];
  }

  function flowChart(batches, f) {
    const order = batches.slice().sort((a, b) => a.id - b.id);
    const box = h("section", { class: "card flow", "aria-label": "묶음별 흐름" });
    const draw = () => {
      const shown = flowAll || order.length <= FLOW_RECENT ? order : order.slice(-FLOW_RECENT);
      const head = h("div", { class: "card-head" }, h("h3", null, "묶음별 흐름 ", h("span", { class: "note", text: "시간당 div · 막대를 누르면 그 묶음" })));
      if (order.length > FLOW_RECENT) {
        head.append(h("div", { class: "seg", role: "group", "aria-label": "보이는 묶음" },
          [[false, `최근 ${FLOW_RECENT}개`], [true, `전체 ${fmtInt(order.length)}개`]].map(([all, label]) => h("button", {
            type: "button", class: "seg-btn", "aria-pressed": flowAll === all ? "true" : "false", "data-all": String(all),
            onclick: () => { flowAll = all; draw(); box.querySelector(`[data-all="${all}"]`).focus(); } }, label))));
      }
      box.replaceChildren(head);
      const max = Math.max(f.avg || 0, ...shown.map((b) => b.divine_per_hour || 0));
      if (!f.priced || !max) {
        box.append(h("p", { class: "muted", text: f.priced ? "아직 가치를 낼 수 있는 묶음이 없습니다." : "시세가 없어 시간당 가치를 그릴 수 없습니다. 판 수와 맵 시간은 [기록]에서 볼 수 있습니다." }));
        return;
      }
      const dense = shown.length > FLOW_LABELS, every = dense ? Math.ceil(shown.length / FLOW_LABELS) : 1, last = shown.length - 1;
      const tip = h("div", { class: "tip", "aria-hidden": "true" });
      const plot = h("div", { class: "flow-plot" });
      if (dense) plot.style.setProperty("--n", String(shown.length));
      // 촘촘할 때 '기록 중' 글자는 최고·최저 글자와 겹칠 만큼 가까우면 넣지 않는다(빗금과 툴팁, 읽는 이름에는 그대로 있다)
      const marked = shown.map((b) => rankOf(b, f) || (b.status === "open" ? "기록 중" : null));
      const crowded = (i) => marked[i] === "기록 중" && marked.some((r, k) => r && k !== i && Math.abs(k - i) <= 3);
      shown.forEach((b, i) => {
        const v = b.divine_per_hour, rank = rankOf(b, f), open = b.status === "open", mark = marked[i];
        const words = [open ? "기록 중" : null, rank].filter(Boolean).join(" · ");
        const height = v === null ? 0 : Math.round((v / max) * FLOW_H);
        const bar = h("span", { class: "flow-bar" });
        bar.style.setProperty("height", `${height}px`);
        const top = h("span", { class: "flow-v num" }, dense ? (mark && v !== null && !crowded(i) ? [h("span", { class: "flow-rank", text: mark }), fmtDiv(v)] : null)
          : v === null ? "-" : fmtDiv(v));
        const name = !dense ? (b.name ? h("span", { class: "flow-name", text: b.name }) : `묶음 ${b.id}`) : i === last || (i % every === 0 && last - i >= every / 2) ? String(b.id) : "";
        plot.append(goLink({ class: `flow-col ${open ? "is-open" : ""} ${rankClass[rank] || ""} ${i === 0 ? "at-start" : i === last ? "at-end" : ""}`.replace(/ +/g, " ").trim(), href: `#/batch/${b.id}`, "data-batch": String(b.id),
          "aria-label": `${batchLabel(b)}${words ? `(${words})` : ""}, 시간당 ${v === null ? "값 없음" : `${fmtDiv(v)} div`}, ${b.run_count}판` },
        h("span", { class: "flow-area" }, top, bar),
        h("span", { class: "flow-x" }, name, !dense && words ? h("span", { class: "flow-rank", text: words }) : null)));
      });
      const line = h("div", { class: "flow-avg", "aria-hidden": "true" });
      const label = h("div", { class: "flow-avg-label" }, "평균", h("b", { class: "num", text: fmtDiv(f.avg) }));
      for (const el of [line, label]) el.style.setProperty("--at", `${Math.round((f.avg / max) * FLOW_H)}px`);
      plot.append(line);
      const scroll = h("div", { class: `flow-scroll${dense ? " is-dense" : ""}` }, plot);
      const frame = h("div", { class: "flow-box" }, scroll, label, tip);
      const show = (e) => {
        const col = e.target.closest && e.target.closest(".flow-col");
        const b = col && shown.find((x) => String(x.id) === col.dataset.batch);
        if (!b) { tip.classList.remove("on"); return; }
        tip.replaceChildren(...batchTip(b));
        tip.classList.add("on");
        const r = col.getBoundingClientRect(), o = frame.getBoundingClientRect();
        const left = r.right - o.left + 8;
        tip.style.setProperty("left", `${Math.max(0, left + 220 > o.width ? r.left - o.left - 228 : left)}px`);
      };
      const hide = () => tip.classList.remove("on");
      frame.addEventListener("mouseover", show);
      frame.addEventListener("mouseleave", hide);
      frame.addEventListener("focusin", show);
      frame.addEventListener("focusout", hide);
      box.append(frame);
      scroll.scrollLeft = scroll.scrollWidth || 0;       // 넘치면 최근 쪽부터
    };
    draw();
    box.afterInsert = () => { const s = box.querySelector(".flow-scroll"); if (s) s.scrollLeft = s.scrollWidth || 0; };
    return box;
  }

  function bestCard(title, b, f, cls, none) {
    const card = h("section", { class: `card ${cls}` }, h("h3", { text: title }));
    if (!b) { card.append(h("p", { class: "muted", text: none })); return card; }
    card.append(goLink({ class: "best-link", href: `#/batch/${b.id}` },
      h("span", { class: "best-name" }, h("b", null, batchTitle(b)), b.status === "open" ? statusPill(b) : null),
      h("span", { class: "best-val" }, h("b", { class: "num", text: fmtDiv(b.divine_per_hour) }), h("span", { class: "muted", text: " div/시간 " }), vsAvg(b.divine_per_hour, f.avg))),
    h("p", { class: "sub", text: `${b.run_count}판 · 판당 ${fmtSpan(b.seconds / b.run_count)} · ${tabletSummary(b) ? `서판: ${tabletSummary(b)}` : "서판 없음"}${b.status === "open" ? " · 기록 중이라 바뀔 수 있음" : ""}` }));
    return card;
  }

  // 옵션 카드 둘. 계산이 무거울 수 있어(편집 서버는 이때 계산, static은 파일을 읽음) 화면을 먼저 그린 뒤 따로 채운다
  function optionCards(league, token) {
    const view = views.options;
    if (!view || !view.highlights) return [];
    const wait = () => h("p", { class: "muted", role: "status", text: "계산하는 중…" });
    const value = h("div", null, wait()), time = h("div", null, wait());
    const list = (rows, cls, empty) => (rows.length ? h("ul", { class: "plain" }, rows.map((x) => h("li", null,
      h("span", { text: x.label }), h("span", { class: `num ${cls}`, text: x.text })))) : h("p", { class: "muted", text: empty }));
    setTimeout(async () => {
      let res;
      try {
        res = await cached(optionData, league, () => api.options(league, "all"));
      } catch (err) {
        for (const el of [value, time]) el.replaceChildren(h("p", { class: "muted", text: `옵션을 읽지 못했습니다. ${(err && err.message) || err}` }));
        return;
      }
      if (token !== renderToken) return;
      const top = view.highlights(res, { div: fmtDiv, span: fmtSpan });
      const few = () => (top.few ? h("p", { class: "sub", text: "아직 판이 적어 참고만 하세요." }) : null);
      value.replaceChildren(...[list(top.value, "up", res.priced ? "아직 비교할 만큼 판이 쌓이지 않았습니다." : "시세가 없어 비교할 수 없습니다."), top.value.length ? few() : null].filter(Boolean));
      time.replaceChildren(...[list(top.time, "down", "아직 비교할 만큼 판이 쌓이지 않았습니다."), top.time.length ? few() : null].filter(Boolean));
    }, 0);
    const more = () => goLink({ class: "more", href: viewHref("options", league), text: "옵션 비교 →" });
    return [h("section", { class: "card", "data-card": "opt-value" }, h("div", { class: "card-head" }, h("h3", { text: "시간당 가치가 높았던 옵션" }), more()), value),
      h("section", { class: "card", "data-card": "opt-time" }, h("div", { class: "card-head" }, h("h3", { text: "시간을 많이 잡아먹은 옵션" })), time)];
  }

  function todoCard(list, league) {
    const d = todoFacts(list);
    const row = (label, n, href) => h("li", null, h("span", { text: label }), goLink({ class: "link num", href, text: `${n} →` }));
    return h("section", { class: "card", "data-card": "todo" },
      h("div", { class: "card-head" }, h("h3", { text: "정리할 것" }), goLink({ class: "more", href: viewHref("todo", league), text: "모두 보기 →" })),
      d.jobs.length ? [h("ul", { class: "plain" },
        d.unknown ? row(UNKNOWN, `${fmtInt(d.unknown)}칸`, viewHref("unknown", league)) : null,
        d.unanalyzed ? row("아직 분석 안 된 판", `${fmtInt(d.unanalyzed)}판`, viewHref("todo", league)) : null,
        d.missing ? row(TEACH, "하러 가기", "#/glyphs") : null),
      h("p", { class: "sub", text: "정리하면 가치 계산이 더 정확해집니다." })] : h("p", { class: "muted", text: "남은 일이 없습니다." }));
  }

  async function showHome(league) {
    const token = ++renderToken;
    const list = await loadList(league);
    if (token !== renderToken) return;
    renderTop("home", list.league, list);
    window.TrackerAPI.title(`요약 · ${leagueLabel(list.league)}`);
    const title = h("h2", { class: "sr", tabindex: "-1", text: `${leagueLabel(list.league)} 요약` });
    const learn = learnCard(leagues.marks);
    if (!list.batches.length) {
      $main.replaceChildren(title, ...learn, emptyRecords(list.league), ...[leaguePicker(list.league)].filter(Boolean));
      decorate("home", null);
      return;
    }
    const f = leagueFacts(list), t = f.t;
    // 최근 묶음: 시간당 값이 있는 것 중 가장 나중(막 연 묶음은 아직 값이 없다)
    const recent = list.batches.filter((b) => b.divine_per_hour !== null && b.run_count).reduce((a, b) => (!a || b.id > a.id ? b : a), null);
    const main = h("section", { class: "card league-card" }, h("h3", { class: "quiet", text: "이 리그의 시간당 가치" }),
      f.priced ? h("p", { class: "big num" }, fmtDiv(t.perHour), h("small", { text: " div / 시간" })) : h("p", { class: "big is-none", text: "시세 없음" }),
      f.priced && t.chaosPerHour !== null ? h("p", { class: "sub num", text: `카오스로 ${fmtChaos(t.chaosPerHour)}` }) : null,
      h("p", { class: "sub num", text: `묶음 ${fmtInt(list.batches.length)}개 · 판 ${fmtInt(t.runs)}개 · 맵 안 ${fmtSpan(t.seconds)}` }),
      f.priced && recent ? h("p", { class: "sub recent" }, "최근 ", goLink({ class: "link", href: `#/batch/${recent.id}`, text: batchLabel(recent) }), " ",
        h("b", { class: "num", text: fmtDiv(recent.divine_per_hour) }), " ", vsAvg(recent.divine_per_hour, t.perHour, true)) : null);
    const same = isAlone(f);
    const flow = flowChart(list.batches, f);
    const none = f.priced ? "아직 가치를 낼 수 있는 묶음이 없습니다." : "시세가 없어 비교할 수 없습니다.";
    $main.replaceChildren(title, ...learn, h("div", { class: "grid g-home" }, main, flow),
      h("div", { class: "grid g2" }, bestCard("가장 잘 나온 묶음", f.best, f, "is-best", none),
        bestCard("가장 안 나온 묶음", same ? null : f.worst, f, "is-worst", same ? "견줄 다른 묶음이 없습니다." : none)),
      h("div", { class: "grid g3" }, optionCards(list.league, token), todoCard(list, list.league)), ...[leaguePicker(list.league)].filter(Boolean));
    flow.afterInsert();
    decorate("home", null);
  }

  const TEACH = "숫자 알려 주기";       // 화면 #/glyphs의 이름
  // 숫자를 익히지 않아 미뤄 둔 캡처가 있거나, 아직 못 익힌 숫자가 캡처에 나왔으면 요약의 맨 위, 다른 수치보다 먼저 크게 알린다(사용자 결정 2026-12-24)
  const deferred = (marks) => (marks && marks.missing && marks.missing.length && marks.waiting) || 0;
  function learnCard(marks) {
    const waiting = deferred(marks), more = !waiting && marks && marks.more;
    if (!waiting && !more) return [];
    return [h("section", { class: "card learn-card", "aria-labelledby": "learn-title" },
      h("h3", { id: "learn-title", text: waiting ? `캡처 ${fmtInt(waiting)}장의 값이 아직 없습니다` : `숫자 ${more.digits.length}개만 더 알려 주세요` }),
      h("p", { text: waiting ? "아이템이 몇 개인지 읽으려면 숫자가 어떻게 생겼는지 한 번만 알려 주셔야 합니다. 1~2분이면 끝나고, 끝나면 바로 계산합니다."
        : `아직 모르는 숫자(${more.digits.join(", ")})가 든 것 같은 칸이 캡처에 나왔습니다. 알려 주시면 '모름'이던 칸을 다시 읽습니다.` }),
      h("a", { class: "btn btn-primary", href: "#/glyphs", text: TEACH }))];
  }

  const emptyRecords = (league) => emptyState("이 리그에는 기록된 묶음이 없습니다.",
    "게임에서 서판이나 경로석에 마우스를 올리고 F4를 두 번 누르거나 Ctrl+F3을 누르면 기록이 시작됩니다. 맵을 돌고 나와 F3으로 보상을 캡처하면 판이 묶음으로 기록됩니다. 통계를 다시 열면 여기에 보입니다."
      + (otherLeagues(league).length ? " 다른 리그의 기록은 [요약] 맨 아래의 [다른 리그 기록 보기]에 있습니다." : ""));

  // ---- 기록: 왼쪽 묶음 목록, 오른쪽 고른 묶음(핵심 수치, 서판, 판 표, 고른 판에서 얻은 것)

  // 묶음 찾기: 이름, 번호, 서판 이름·옵션, 경로석 등급으로
  function haystack(b, masters) {
    const mods = (b.tablet_list || []).flatMap((t) => [t.name, t.item_name, t.type, ...(t.mods || [])]);
    return [b.name, `묶음 ${b.id}`, String(b.id), tabletSummary(b) || "서판 없음", waystoneRange(b.waystones) || "", masterSummary(masters, b), b.tablets || "", ...mods]
      .filter(Boolean).join("\n").toLowerCase();
  }

  const STATUS_FILTERS = [
    ["", "모든 상태"], ["closed", "닫힌 묶음"], ["open", "기록 중"], ["unanalyzed", "분석 안 된 판이 있는 묶음"],
  ];
  function statusMatch(b, f) {
    if (f === "closed") return b.status !== "open";
    if (f === "open") return b.status === "open";
    if (f === "unanalyzed") return b.unanalyzed_runs > 0;
    return true;
  }
  // 대가로 거르기(목록에만 걸리고 평균은 리그 전체 그대로다): 그 대가의 판(합계에 든 판)이 하나라도 있는 묶음. 고를 것은 목록의 대가와 기록에만 남은 대가
  function masterFilters(list) {
    const ids = (list.masters || []).map((m) => m.id);
    for (const b of list.batches) for (const m of b.masters || []) if (m.id !== null && !ids.includes(m.id)) ids.push(m.id);
    return [["", "모든 대가"], ...ids.map((id) => [`id:${id}`, masterName(list.masters, id)]), ["none", "모름"]];
  }
  const masterMatch = (b, f) => !f || (b.masters || []).some((m) => (m.id === null ? "none" : `id:${m.id}`) === f);
  const SORTS = [["", "최근 순"], ["high", "시간당 높은 순"], ["low", "시간당 낮은 순"]];
  const PAGE = 50;            // 목록에 한 번에 그리는 묶음 수
  const RUNS_FIRST = 5;       // 판 표에 처음 보이는 판 수([나머지 N판 더 보기])

  function filteredBatches(list, hay) {
    const f = prefs.filter, q = f.q.trim().toLowerCase();
    const rows = list.batches.filter((b) => statusMatch(b, f.status) && masterMatch(b, f.master) && (!q || hay.get(b.id).includes(q)));
    const by = (b) => (b.divine_per_hour === null ? null : f.sort === "high" ? -b.divine_per_hour : b.divine_per_hour);
    return rows.sort((a, b) => {
      if (f.sort) {
        const x = by(a), y = by(b);
        if (x !== y) return x === null ? 1 : y === null ? -1 : x - y;      // 값 없는 묶음은 끝에
      }
      return b.id - a.id;
    });
  }

  function batchCard(b, f, del, masters) {
    const rank = rankOf(b, f), n = (b.tablet_list || []).length, who = masterSummary(masters, b);
    const tags = [];
    if (b.status === "open") tags.push(statusPill(b));
    if (rank) tags.push(h("span", { class: `tag rank ${rankClass[rank]}`, title: `시간당 가치가 가장 ${rank === "최고" ? "높은" : "낮은"} 묶음`, text: rank }));
    if (b.status === "unanalyzed") tags.push(statusPill(b));
    const card = h("li", { class: `bcard${b.status === "open" ? " is-open" : ""}`, "data-batch": String(b.id) },
      goLink({ class: "bcard-link", href: `#/batch/${b.id}` },
        h("span", { class: "bcard-row" }, h("span", { class: "bcard-name" }, h("b", null, batchTitle(b)), tags),
          h("span", { class: "bcard-val num", title: f.priced && b.divine_per_hour !== null ? `시간당 ${fmtDiv(b.divine_per_hour)} div · ${fmtChaos(b.chaos_per_hour)} 카오스` : null },
            h("span", { class: "sr", text: "시간당 " }), f.priced ? fmtDiv(b.divine_per_hour) : "-")),
        h("span", { class: "bcard-row sub" }, h("span", { text: `${b.run_count}판${b.died_count ? `(사망 ${b.died_count})` : ""} · ${n ? `서판 ${n}장` : b.tablets ? "서판 원문만" : "서판 없음"}` }),
          f.priced ? vsAvg(b.divine_per_hour, f.avg) : null),
        who ? h("span", { class: "bcard-row sub" }, h("span", { text: `대가 ${who}` })) : null),
      del ? del(b) : null);
    return card;
  }

  // 화면 틀과 묶음 목록을 만든다. 다른 묶음·판을 고를 때는 이 틀을 두고 오른쪽만 바꾼다(목록의 스크롤과 초점이 그대로)
  function buildRecords(list) {
    const f = leagueFacts(list), filter = prefs.filter;
    if (typeof filter.q !== "string") filter.q = "";
    const MASTER_FILTERS = masterFilters(list);
    for (const [name, options] of [["status", STATUS_FILTERS], ["master", MASTER_FILTERS], ["sort", SORTS]]) {
      if (!options.some(([k]) => k === filter[name])) filter[name] = "";
    }
    const hay = new Map(list.batches.map((b) => [b.id, haystack(b, list.masters)]));
    const me = { list, league: list.league, f, stale: false, batch: null, batchId: null, runId: null, allRuns: false };
    const del = rowEdit("batches", list);
    const select = (name, label, options) => {
      const el = h("select", { id: `batch-${name}` }, options.map(([k, text]) => h("option", { value: k, selected: k === filter[name], text })));
      el.addEventListener("change", () => { filter[name] = el.value; changed(); });
      return h("label", { class: "field" }, h("span", { class: "field-label", text: label }), el);
    };
    const search = h("input", { type: "search", id: "batch-search", class: "search", value: filter.q, placeholder: "묶음 이름·번호, 서판 찾기",
      "aria-label": "묶음 찾기", title: "키보드의 / 를 누르면 이 칸으로", autocomplete: "off", spellcheck: "false" });
    const reset = h("button", { type: "button", class: "btn btn-small", text: "조건 지우기" });
    const filters = h("details", { class: "fold filters" }, h("summary", { text: "거르기·정렬" }),
      h("div", { class: "fold-body" }, select("status", "상태", STATUS_FILTERS), select("master", "대가", MASTER_FILTERS), select("sort", "정렬", SORTS)));
    if (filter.status || filter.master || filter.sort) filters.open = true;
    const count = h("p", { class: "list-title", role: "status", "aria-live": "polite" });
    const items = h("ul", { class: "bcards" });
    const box = h("div", { class: "blist-scroll" }, items);
    let limit = PAGE;
    me.visible = () => filteredBatches(list, hay);
    me.draw = () => {
      const rows = me.visible();
      const at = rows.findIndex((b) => b.id === me.batchId);
      if (at >= limit) limit = Math.ceil((at + 1) / PAGE) * PAGE;      // 고른 묶음은 늘 목록에 보이게
      count.textContent = rows.length === list.batches.length ? `묶음 ${fmtInt(rows.length)}개 · 누르면 내용이 나옵니다`
        : `묶음 ${fmtInt(list.batches.length)}개 중 ${fmtInt(rows.length)}개`;
      reset.hidden = !filter.q && !filter.status && !filter.master;
      items.replaceChildren(...rows.slice(0, limit).map((b) => batchCard(b, f, del, list.masters)));
      if (!rows.length) items.append(h("li", { class: "bcards-none muted", text: "조건에 맞는 묶음이 없습니다." }));
      if (rows.length > limit) {
        const more = h("button", { type: "button", class: "btn btn-small", text: `${Math.min(PAGE, rows.length - limit)}개 더 보기` });
        more.addEventListener("click", () => {
          const from = limit;
          limit += PAGE;
          me.draw();
          const next = items.children[from];
          if (next) next.querySelector("a").focus();
        });
        items.append(h("li", { class: "bcards-more" }, more, h("span", { class: "sub", text: `${fmtInt(rows.length)}개 중 ${fmtInt(limit)}개 보임` })));
      }
      me.mark();
    };
    me.mark = () => {
      for (const li of items.querySelectorAll(".bcard")) markPicked(li, li.dataset.batch === String(me.batchId));
    };
    const changed = () => { limit = PAGE; savePrefs(); me.draw(); };
    let typing = null;
    search.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => { filter.q = search.value; changed(); }, 120); });
    reset.addEventListener("click", () => {
      Object.assign(filter, { q: "", status: "", master: "" });
      search.value = "";
      for (const name of ["status", "master"]) filters.querySelector(`#batch-${name}`).value = "";
      changed();
      search.focus();
    });
    me.scroll = box;
    me.live = h("p", { class: "sr", role: "status", "aria-live": "polite" });
    me.detail = h("div", { class: "rec-detail" });
    const addSlot = h("div", { class: "blist-add" });
    me.root = h("div", { class: "records" },
      h("section", { class: "blist", "aria-label": "묶음 목록" }, h("div", { class: "blist-head" }, count, search, filters, reset), box, addSlot),
      me.detail, me.live);
    $main.replaceChildren(me.root);
    me.draw();
    decorate("batches", list, { slot: addSlot });
    return me;
  }

  // 고른 카드가 목록의 보이는 자리에 오게(목록 상자 안에서만 민다. 페이지는 움직이지 않는다)
  function showCard() {
    const li = rec.scroll.querySelector(`.bcard[data-batch="${rec.batchId}"]`);
    if (!li || !rec.scroll.clientHeight) return;
    const top = li.offsetTop - rec.scroll.offsetTop;
    if (top < rec.scroll.scrollTop || top + li.offsetHeight > rec.scroll.scrollTop + rec.scroll.clientHeight) rec.scroll.scrollTop = Math.max(0, top - 60);
  }

  // where: {league} 또는 {batch} 또는 {run}
  async function showRecords(where) {
    const token = ++renderToken;
    const old = rec;
    let batch = null, run = null, league = where.league;
    if (where.run) run = await loadRun(where.run);
    if (where.run || where.batch) {
      batch = await loadBatch(where.run ? run.run.batch_id : where.batch);
      league = batch.league;
    }
    const list = await loadList(league);
    if (token !== renderToken) return;
    const stay = rec && rec === old && !rec.stale && rec.list === list && rec.root.isConnected;
    renderTop("records", list.league, list);
    if (!list.batches.length) {
      rec = null;
      const slot = h("div");
      $main.replaceChildren(h("h2", { class: "sr", tabindex: "-1", text: "기록" }), emptyRecords(list.league), slot);
      window.TrackerAPI.title(`기록 · ${leagueLabel(list.league)}`);
      decorate("batches", list, { slot });
      return;
    }
    if (!batch) {
      // 고른 묶음이 없는 주소: 지금 거르기에서 목록의 첫 묶음(걸린 것이 없으면 가장 최근 묶음)
      const all = list.batches.reduce((a, b) => (b.id > a.id ? b : a));
      if (!stay) { rec = buildRecords(list); }
      const first = rec.visible()[0] || all;
      batch = await loadBatch(first.id);
      if (token !== renderToken) return;
    } else if (!stay) rec = buildRecords(list);
    const me = rec;
    const sameBatch = me.batch === batch;
    // 판을 고르지 않은 주소: 통계에 든 첫 판(없으면 첫 판)
    const shownRun = where.run ? Number(where.run) : ((batch.runs.find(inTotals) || batch.runs[0] || {}).id || null);
    if (shownRun !== null && !run) {
      try {
        run = await loadRun(shownRun);
      } catch (err) {
        run = { error: (err && err.message) || String(err) };
      }
      if (token !== renderToken || me !== rec) return;
    }
    me.batchId = batch.batch.id;
    me.runId = shownRun;
    window.TrackerAPI.title(`${batchLabel(batch.batch)}${where.run ? ` 판 ${run.run.number}` : ""}`);
    if (!sameBatch) {
      me.batch = batch;
      me.allRuns = !!(old && old.batchId === me.batchId && old.allRuns);     // 고친 뒤 다시 그릴 때는 펼친 판 표 그대로
      drawBatch(me);
    }
    drawRun(me, run);
    // 고른 묶음의 카드가 아직 목록에 없으면(더 보기 뒤쪽) 늘려 그린다. 있으면 표시만 바꾼다(누른 카드의 초점이 그대로)
    if (!me.scroll.querySelector(`.bcard[data-batch="${me.batchId}"]`)) me.draw(); else me.mark();
    if (!stay && old && old.league === me.league && old.scroll) me.scroll.scrollTop = old.scrollTop || 0;
    showCard();
    me.live.textContent = `${batchLabel(batch.batch)}${where.run ? `의 판 ${run.run.number}` : ""} 내용을 보입니다.`;
    showRecords.after = !stay && !where.run ? null : () => {
      // 이미 연 화면에서 골랐거나 판 주소로 왔으면 고른 것이 보이게 민다
      if (where.run) reveal(me.runBox, "nearest");
      else if (!sameBatch) reveal(me.detail, "start");
    };
  }

  // 화면 밖이면 보이게 민다(머리줄에 가리지 않게 하는 여백은 style.css의 scroll-margin-top)
  function reveal(el, block) {
    const r = el.getBoundingClientRect(), high = window.innerHeight || 0;
    if (r.top < 60 || r.top > high - 160) el.scrollIntoView({ block });
  }

  const fig = (label, value, sub, cls) => h("div", { class: `fig${cls ? ` ${cls}` : ""}` }, h("div", { class: "fig-label", text: label }),
    h("div", { class: "fig-value num", text: value }), sub ? h("div", { class: "fig-sub num", text: sub }) : null);

  // "12-09 20:30 ~ 21:15"(같은 날이면 끝은 시각만)
  function periodText(b) {
    const start = fmtShort(b.started_at), end = b.closed_at ? fmtShort(b.closed_at) : null;
    return `${start} ~ ${end === null ? "기록 중" : end.slice(0, 5) === start.slice(0, 5) ? end.slice(6) : end}`;
  }

  // 고른 묶음(오른쪽)
  function drawBatch(me) {
    const res = me.batch, b = res.batch, priced = res.prices.state !== "none";
    const tablets = (b.tablet_list || []).length;
    const names = tabletSummary(b);
    me.runsSlot = h("div");
    me.runBox = h("section", { class: "runbox", "aria-label": "고른 판" });
    const perRun = (v) => (v === null || v === undefined || !b.run_count ? null : v / b.run_count);
    const numbers = [
      ["묶음을 연 때", fmtStamp(b.started_at)], ["닫은 때", b.closed_at ? fmtStamp(b.closed_at) : "기록 중"],
      ["판당 시간", b.run_count ? fmtSpan(b.seconds / b.run_count) : "-"],
      priced ? ["판당 가치", b.run_count ? `${fmtDiv(perRun(b.divine))} div · ${fmtChaos(perRun(b.chaos))} 카오스` : "-"] : null,
      ["캡처가 없어 뺀 판", `${fmtInt(b.skipped_count)}판`], ["아직 분석 안 된 판", `${fmtInt(b.unanalyzed_runs)}판`],
      [UNKNOWN, `${fmtInt(b.unknown_cells)}칸`], priced ? [UNPRICED, `${fmtInt(b.unpriced_cells)}칸`] : null,
      ["경로석", waystoneRange(b.waystones) ? `${waystoneRange(b.waystones)} 등록` : "등록 안 됨"],
    ];
    const editable = !!(window.TrackerEdit && api.editing);
    const rename = editable && window.TrackerEdit.nameButton ? window.TrackerEdit.nameButton(b, editCtx()) : null;
    me.detail.replaceChildren(h("section", { class: "card", "aria-label": batchLabel(b) },
      h("div", { class: "rec-head" }, h("h2", { tabindex: "-1" }, batchTitle(b)), rename,
        masterTag(masterSummary(res.masters, b), "대가: 이 묶음의 판에 적힌 것. 섞였으면 대가별 판 수"), statusPill(b), sourceTag(b.source),
        h("span", { class: "rec-when num", text: periodText(b) })),
      h("div", { class: "figs" },
        fig("시간당", priced ? `${fmtDiv(b.divine_per_hour)} div` : "-", priced ? `${fmtChaos(b.chaos_per_hour)} 카오스` : null, "is-main"),
        fig("얻은 가치", priced ? `${fmtDiv(b.divine)} div` : "-", priced ? `${fmtChaos(b.chaos)} 카오스` : null),
        fig("판", `${fmtInt(b.run_count)}판`, b.died_count ? `사망 ${fmtInt(b.died_count)}판` : null), fig("맵 시간", fmtTime(b.seconds))),
      b.unanalyzed_runs ? h("p", { class: "notice warn", text: `아직 분석 안 된 판 ${b.unanalyzed_runs}개는 위 수치에서 뺐습니다. 분석하면 들어갑니다.` }) : null,
      tablets || b.tablets ? h("div", { class: "tablet-line" }, h("p", null, h("b", { text: tablets ? `서판 ${tablets}장` : "서판" }), h("span", { class: "muted", text: ` · ${names}` })),
        fold("tablets", "옵션 보기", () => tabletCards(b), "fold-inline")) : h("p", { class: "muted", text: "서판 없음" }),
      h("h3", { class: "quiet", text: res.runs.length ? `판 ${res.runs.length}개 · 줄을 누르면 그 판에서 얻은 것이 아래에 나옵니다` : "판이 없습니다." }),
      me.runsSlot, res.runs.length ? me.runBox : null,
      h("div", { class: "folds" },
        fold("numbers", "자세한 수치", () => h("dl", { class: "meta" }, numbers.filter(Boolean).map(([k, v]) =>
          h("div", null, h("dt", { text: k, title: HELP[k] || null }), h("dd", { class: "num", text: v }))))),
        fold("items", "이 묶음의 아이템 합계", () => itemsBlock(`items-${b.id}`, "아이템 합계", res.items, b.divine, res.prices)),
        editable ? fold("edit", "묶음 고치기", () => {
          const slot = h("div");
          decorate("batch", res, { slot });
          return slot;
        }) : null)));
    drawRuns(me);
  }

  // 판 표: 판, 맵, 시간, 가치. 처음에는 정렬한 순서의 앞 5판만(고른 판이 그 뒤면 모두)
  function drawRuns(me) {
    const runs = me.batch.runs;
    if (!runs.length) { me.runsSlot.replaceChildren(); return; }
    const del = rowEdit("batch", me.batch);
    const cols = runColumns(Math.max(0, ...runs.map((r) => r.divine || 0)), me.batch.prices.state !== "none", me.batch.masters);
    if (del) cols.push({ key: "row-edit", label: "", cls: "row-edit", cell: del });
    const table = (limit) => sortTable(`runs-${me.batchId}`, cols, runs, {
      sortKey: "number", sortDir: "asc", caption: `${batchLabel(me.batch.batch)}의 판`, persist: "runs", limit, onSort: () => drawRuns(me),
      pick: { key: (r) => r.id, href: (r) => `#/run/${r.id}`, isOn: (r) => r.id === me.runId },
      rowClass: (r) => (inTotals(r) ? null : "row-dim"),
    });
    const short = !me.allRuns && runs.length > RUNS_FIRST + 1;
    let view = table(short ? RUNS_FIRST : undefined);
    const hidden = short && view.sortedRows.findIndex((r) => r.id === me.runId) >= RUNS_FIRST;
    if (hidden) { me.allRuns = true; view = table(); }
    me.runsSlot.replaceChildren(view);
    if (short && !hidden) {
      const more = h("button", { type: "button", class: "more-runs", text: `나머지 ${runs.length - RUNS_FIRST}판 더 보기 ▾` });
      more.addEventListener("click", () => {
        me.allRuns = true;
        drawRuns(me);
        const next = me.runsSlot.querySelectorAll("a.row-link")[RUNS_FIRST];
        if (next) next.focus();
      });
      me.runsSlot.append(more);
    }
  }

  // 고른 판에서 얻은 것(판 표 아래). 캡처 화면과 고치기는 접힌 영역에
  const CHIPS = 12;
  function drawRun(me, res) {
    const rows = [...me.runsSlot.querySelectorAll("tr.row-pick")];
    if (me.runId !== null && !rows.some((tr) => tr.dataset.row === String(me.runId))) drawRuns(me);
    else for (const tr of rows) markPicked(tr, tr.dataset.row === String(me.runId));
    if (!res) { me.runBox.replaceChildren(); return; }
    if (res.error) { me.runBox.replaceChildren(h("p", { class: "notice crit", text: res.error })); return; }
    const r = res.run, priced = res.prices.state !== "none", counted = r.status === "completed";
    const why = r.status === "skipped" ? "캡처가 없어 통계에서 뺀 판입니다. 무엇을 얻었는지 알 수 없습니다."
      : r.status === "pending" ? "끝났지만 아직 캡처하지 않은 판입니다. 캡처 없이 다음 판을 시작하면 통계에서 빠집니다."
        : r.status === "active" ? "맵 안에 있는 판입니다."
          : !r.analyzed ? "아직 분석 안 된 판이라 묶음 수치에서 뺐습니다. 분석하면 들어갑니다." : null;
    const chips = h("ul", { class: "got" });
    const fill = (all) => {
      const items = all ? res.items : res.items.slice(0, CHIPS);
      chips.replaceChildren(...items.map((i) => h("li", { title: i.divine !== null ? `${fmtUnit(i.divine, 2)} div` : notYet(res.prices, i.category) ? NOT_YET : priced ? "시세 없음" : null },
        h("span", { class: "item-name", "data-cat": i.category, text: i.name }), h("span", { class: "num", text: ` ×${fmtInt(i.count)}` }))));
      if (items.length < res.items.length) {
        const more = h("button", { type: "button", class: "link-btn", text: `${res.items.length - items.length}종 더 보기` });
        more.addEventListener("click", () => fill(true));
        chips.append(h("li", { class: "got-more" }, more));
      }
      if (counted && r.unknown_cells) chips.append(h("li", { class: "got-unknown", title: HELP[UNKNOWN], text: `${UNKNOWN} ${fmtInt(r.unknown_cells)}` }));
    };
    fill(false);
    const editable = !!(window.TrackerEdit && api.editing);
    me.runBox.replaceChildren(...[
      h("div", { class: "runbox-head" }, h("h3", null, `판 ${r.number} · ${mapName(r)} · ${fmtSpan(r.seconds)}`,
        inTotals(r) && priced ? h("span", { class: "gold num", text: ` · ${fmtDiv(r.divine)} div` }) : null,
        inTotals(r) && priced ? h("span", { class: "note num", text: ` ${fmtChaos(r.chaos)} 카오스` }) : null), masterTag(masterName(res.masters, r.master)), runTags(r)),
      why ? h("p", { class: "notice warn", text: why }) : null,
      counted ? (chips.children.length ? chips : h("p", { class: "muted", text: r.analyzed ? "알아본 아이템이 없습니다." : "분석한 뒤에 보입니다." })) : null,
      counted && outText(r.excluded_kinds) ? h("p", { class: "muted small got-out", title: "캡처에 찍힌 이것들은 보상으로 세지 않습니다. 붉은 바탕 장비는 확인하지 않았거나 지금 쓸 수 없는 장비, 답한 그림은 전에 '보상 아님'으로 답한 것입니다. 자리는 아래 캡처 화면에서 점선으로 보입니다.",
        text: outText(r.excluded_kinds) }) : null,
      r.waystone_info || r.waystone ? h("div", { class: "tablet-line" }, h("p", null, h("b", { text: "경로석" }),
        h("span", { class: "muted", text: ` · ${r.waystone_info ? waystoneShort(r.waystone_info) : "원문만"}` })), fold("waystone", "옵션 보기", () => waystoneCards(r), "fold-inline"))
        : h("p", { class: "sub", text: "경로석 등록 안 됨" }),
      fold("run", editable ? "캡처 화면과 고치기" : "캡처 화면과 자세한 내용", () => runMore(me, res)),
    ].filter(Boolean));
  }

  // 판의 자세한 내용: 고치기, 캡처, 알아보지 못한 칸 목록, 아이템 표(단가·합계), 판 정보
  function runMore(me, res) {
    const r = res.run, priced = res.prices.state !== "none", counted = r.status === "completed";
    const slot = h("div"), rewards = h("div"), parts = [slot];
    // 번호: 응답 순서(캡처, 행, 열)대로 1부터. 이미지의 테두리와 목록이 같은 번호를 쓴다
    const capNo = new Map(res.captures.map((c, i) => [c.id, i + 1]));
    // 경로석·서판·주얼·장비라 뺀 칸(out)은 캡처마다 붙여 이미지에 점선으로 보인다. 예전 버전이 만든 정적 화면에는 없다
    const captures = res.captures.map((c) => Object.assign({}, c, { out: (res.excluded || []).filter((x) => x.capture_id === c.id) }));
    const capById = new Map(captures.map((c) => [c.id, c]));
    const unknown = res.unknown.map((u, i) => Object.assign({ captureNo: capNo.get(u.capture_id), mark: i + 1 }, u));
    parts.push(capturesBlock(r, captures, unknown));
    if (counted) {
      const ub = h("section", { class: "block" }, h("div", { class: "block-head" }, h("h3", { text: UNKNOWN }),
        h("p", { class: "muted small", text: "줄에 마우스나 초점을 두면 이미지의 그 칸이 강조됩니다. 골드나 레어 아이템처럼 시세 항목이 아닌 것도 여기 들어갑니다. 경로석·서판·주얼과 여러 칸짜리 장비는 저절로 빠지고, 아이콘을 아직 받지 않았거나 확실하지 않으면 여기 남습니다." })));
      ub.append(unknown.length ? sortTable(`unknown-${r.id}`, UNKNOWN_COLUMNS, unknown, {
        sortKey: "mark", sortDir: "asc", caption: UNKNOWN,
        rowAttrs: (u) => ({ "data-key": cellKey(u.capture_id, u.row, u.col), "data-mark": String(u.mark) }),
      }) : emptyState(r.analyzed ? `${UNKNOWN}이 없습니다.` : "아직 분석하지 않았습니다.", null));
      const rowOf = (e) => e.target.closest && e.target.closest("tr[data-key]");
      ub.addEventListener("mouseover", (e) => { const tr = rowOf(e); if (tr) highlight(tr.dataset.key, true); });
      ub.addEventListener("mouseout", (e) => { const tr = rowOf(e); if (tr) highlight(tr.dataset.key, false); });
      ub.addEventListener("focusin", (e) => { const tr = rowOf(e); if (tr) highlight(tr.dataset.key, true); });
      ub.addEventListener("focusout", (e) => { const tr = rowOf(e); if (tr) highlight(tr.dataset.key, false); });
      ub.addEventListener("click", (e) => {
        const btn = e.target.closest(".mark-btn");
        if (!btn) return;
        const u = unknown.find((x) => String(x.mark) === btn.closest("tr").dataset.mark);
        const cap = capById.get(u.capture_id);
        if (cap) openViewer(cap, u.captureNo, unknown.filter((x) => x.capture_id === cap.id), cellKey(u.capture_id, u.row, u.col), btn);
      });
      parts.push(ub, rewards, itemsBlock(`run-items-${r.id}`, "아이템", res.items, r.divine, res.prices, r.analyzed ? null : "아직 분석하지 않았습니다."));
    }
    parts.push(h("dl", { class: "meta" }, [
      ["지역 레벨", levelText(r)], ["시드", seedText(r)], ["시작", r.started_at || "-"], ["끝", r.ended_at || "-"], ["맵 시간", fmtTime(r.seconds)],
      ["대가", masterName(res.masters, r.master) || "모름"],
      ["캡처", r.captures ? `${r.captures}개 · 마지막 ${fmtStamp(r.last_capture_at)}` : "없음"],
      counted && priced ? [UNPRICED, `${fmtInt(r.unpriced_cells)}칸`] : null,
    ].filter(Boolean).map(([k, v]) => h("div", null, h("dt", { text: k, title: HELP[k] || null }), h("dd", { class: "num", text: v })))));
    decorate("run", res, { slot, rewards, batch: me.batch.batch, siblings: me.list.batches });
    return parts;
  }

  // ---- 편집(edit.js)

  // 편집 서버로 열었을 때만 고치기 단추를 붙인다. extra: 단추를 넣을 자리(slot, rewards)와 이미 읽은 응답(batch, siblings)
  function editCtx(extra) {
    return Object.assign({ main: $main, api, h,
      reload: () => { leagues = null; forgetData(); route.keep = true; return route(); },
      forget: () => { leagues = null; forgetData(); },
      open: (name) => { openFolds.add(name); },        // 다음에 그릴 때 그 접힌 영역을 펼친 채로(예: 막 추가한 판의 고치기)
      recordsHref: (league) => viewHref("records", league),
      selected: () => (rec && rec.root.isConnected ? { batch: rec.batchId, run: rec.runId } : { batch: null, run: null }),
      fmt: { time: fmtTime, div: fmtDiv, chaos: fmtChaos, int: fmtInt, stamp: fmtStamp } }, extra || {});
  }

  function decorate(view, res, extra) {
    if (!window.TrackerEdit || !api.editing) return;
    window.TrackerEdit.decorate(view, res, editCtx(extra));
  }

  // 편집 서버일 때만: 카드·줄 끝의 [삭제] 단추를 만드는 함수(edit.js). 없으면 null
  function rowEdit(view, res) {
    if (!window.TrackerEdit || !window.TrackerEdit.rowAction || !api.editing) return null;
    return window.TrackerEdit.rowAction(view, res, editCtx());
  }

  // 손으로 고친 기록(편집 서버, docs/web-api.md "편집")
  function sourceTag(source) {
    if (source === "manual") return h("span", { class: "tag edited", title: "통계 화면에서 손으로 추가한 것", text: "손으로 추가" });
    if (source === "edited") return h("span", { class: "tag edited", title: "통계 화면에서 손으로 고친 것", text: "수정됨" });
    return null;
  }

  // 손으로 추가한 판에는 레벨·시드가 없다(서버가 0을 넣어 둔다, tracker/edits.py run_add). 로그에서 온 지역 레벨은
  // 1 이상이라 0도 값 없음으로 본다. 다른 빈 값처럼 "-"
  const levelText = (r) => (r.source === "manual" || !r.level ? "-" : fmtInt(r.level));
  const seedText = (r) => (r.source === "manual" || r.seed === null || r.seed === undefined ? "-" : String(r.seed));


  function runTags(r) {
    const bits = [sourceTag(r.source), r.died ? h("span", { class: "tag died", title: "죽어서 끝난 판", text: "사망" }) : null];
    if (r.status === "skipped") bits.push(h("span", { class: "tag warn", title: "캡처가 없어 통계에서 뺀 판", text: "캡처 없음 · 뺌" }));
    else if (r.status === "pending") bits.push(h("span", { class: "tag", title: "끝났지만 아직 캡처하지 않은 판", text: "캡처 전" }));
    else if (r.status === "active") bits.push(h("span", { class: "tag open" }, h("span", { class: "dot", "aria-hidden": "true" }), "맵 안"));
    else {
      if (!r.analyzed) bits.push(h("span", { class: "tag warn", title: "아직 분석 안 된 캡처가 있어 묶음 수치에서 뺀 판. 분석하면 들어간다", text: "분석 안 됨 · 뺌" }));
      if (r.captures > 1) bits.push(h("span", { class: "tag", title: "캡처 뒤 같은 맵에 다시 들어갔다 온 판. 보상은 캡처들의 합", text: `캡처 ${r.captures}개 합` }));
      if (r.deaths && !r.died) bits.push(h("span", { class: "tag", title: "맵 안에서 죽었지만 이어서 끝낸 판", text: `부활 ${r.deaths}회` }));
    }
    const got = bits.filter(Boolean);
    return got.length ? h("span", { class: "tags" }, got) : null;
  }

  // 맵 이름. 로그에서 아직 못 읽었으면 지역 ID, 손으로 추가한 판이면 사용자가 적은 글(area)
  const mapName = (r) => r.area_name || r.area;

  // 판 표의 네 칸. 가치 막대는 이 묶음에서 가장 큰 판 대비(판 순서로 보면 묶음 안의 흐름이 된다)
  function runColumns(max, priced, masters) {
    return [
      { key: "number", label: "판", value: (r) => r.number, cell: (r) => h("span", null, h("span", { class: "sr", text: "판 " }), String(r.number)) },
      { key: "area", label: "맵", cls: "map", value: mapName, cell: (r) => h("span", { class: "map-cell" }, h("span", { text: mapName(r), title: r.area_name ? r.area : null }),
        masterTag(masterName(masters, r.master)), runTags(r)) },
      { key: "seconds", label: "시간", num: true, title: "맵 안에 있던 시간", value: (r) => r.seconds, cell: (r) => fmtTime(r.seconds) },
      { key: "divine", label: "가치 (div)", cls: "worth", title: "막대는 이 묶음에서 가장 큰 판 대비", value: (r) => (inTotals(r) ? r.divine : null), cell: (r) => {
        if (r.divine === null || r.divine === undefined || !inTotals(r)) return h("span", { class: "muted", text: priced ? "-" : "시세 없음" });
        const bar = h("span", { class: "hbar", "aria-hidden": "true" });
        bar.style.setProperty("width", `${max ? Math.max(0, Math.min(1, r.divine / max)) * 100 : 0}%`);
        return h("span", { class: "worth-cell", title: `${fmtChaos(r.chaos)} 카오스` }, h("span", { class: "hbar-track" }, bar), h("span", { class: "num worth-num", text: fmtDiv(r.divine) }));
      } },
    ];
  }

  function itemColumns(total, prices) {
    return [
      { key: "name", label: "아이템", value: (i) => i.name, cell: (i) => h("span", { class: "item-name", "data-cat": i.category }, i.name, i.excluded ? h("span", { class: "tag", title: "단가가 기준보다 낮아 가치에서 뺌", text: "뺌" }) : null) },
      { key: "count", label: "개수", num: true, value: (i) => i.count, cell: (i) => fmtInt(i.count) },
      { key: "unit_divine", label: "단가 div", num: true, value: (i) => i.unit_divine, cell: (i) => (i.unit_divine === null ? h("span", { class: "muted", title: notYet(prices, i.category) ? NOT_YET : null, text: "시세 없음" }) : h("span", { title: String(i.unit_divine) }, fmtUnit(i.unit_divine, 2))) },
      { key: "unit_chaos", label: "단가 c", num: true, cls: "opt", value: (i) => i.unit_chaos, cell: (i) => (i.unit_chaos === null ? "-" : h("span", { title: String(i.unit_chaos) }, fmtUnit(i.unit_chaos, 2))) },
      { key: "divine", label: "합계 div", num: true, cls: "hi", value: (i) => i.divine, cell: (i) => fmtUnit(i.divine, 2) },
      { key: "chaos", label: "합계 c", num: true, value: (i) => i.chaos, cell: (i) => fmtChaos(i.chaos) },
      { key: "share", label: "비중", num: true, title: "이 묶음(판) 가치 중 이 아이템의 몫", value: (i) => share(i, total), cell: (i) => shareBar(share(i, total)) },
    ];
  }

  function share(item, total) {
    return item.divine !== null && total ? item.divine / total : null;
  }

  // 아이템 표. 길면 앞의 TOP개만 보이고 [모두 보기](정렬한 순서의 앞. 처음에는 가치 큰 순 = 보상 상위)
  const TOP = 10;
  function itemsBlock(id, title, items, total, prices, emptyText) {
    const priced = prices.state !== "none";
    const block = h("section", { class: "block" }, h("div", { class: "block-head" }, h("h3", { text: title }),
      h("p", { class: "muted small", text: priced ? `${fmtInt(items.length)}종` : `${fmtInt(items.length)}종 · 시세가 없어 개수만 보여 줍니다.` })));
    if (!items.length) {
      block.append(emptyState(emptyText || "알아본 아이템이 없습니다.", null));
      return block;
    }
    let cols = itemColumns(total, prices);
    const waiting = items.filter((i) => notYet(prices, i.category)).length;
    if (waiting) block.append(h("p", { class: "muted small", text: `시세 없음 ${fmtInt(waiting)}종: ${NOT_YET}` }));
    if (!priced) cols = cols.filter((c) => c.key === "name" || c.key === "count");
    const slot = h("div", { class: "table-slot" });
    let limit = items.length > TOP + 2 ? TOP : Infinity;
    const render = () => {
      const parts = [sortTable(id, cols, items, { sortKey: priced ? "divine" : "count", sortDir: "desc", caption: title,
        persist: "items", limit, onSort: render })];
      if (items.length > limit) {
        const all = h("button", { type: "button", class: "btn btn-small", text: `모두 보기(${fmtInt(items.length)}종)` });
        all.addEventListener("click", () => { limit = Infinity; render(); });
        parts.push(h("div", { class: "pager" }, h("span", { class: "muted small", text: `정렬 순서의 앞 ${limit}종 · ` }), all));
      }
      slot.replaceChildren(...parts);
    };
    render();
    block.append(slot);
    return block;
  }

  // ---- 캡처 이미지와 알아보지 못한 칸 표시

  const cellKey = (captureId, row, col) => `${captureId}:${row}:${col}`;

  // 격자의 (행, 열) 칸이 이미지에서 차지하는 자리(%). 칸 위치는 tracker/grid.py의 Grid.origin과 같은 계산이다
  // rows, cols: 여러 칸짜리(장비)의 크기. 마지막 칸의 끝까지 덮는다
  function placeBox(el, cap, row, col, rows = 1, cols = 1) {
    const g = cap.grid, cell = Math.round(g.pitch);
    const x = Math.round(g.x + col * g.pitch), y = Math.round(g.y + row * g.pitch);
    const w = Math.round(g.x + (col + cols - 1) * g.pitch) + cell - x, t = Math.round(g.y + (row + rows - 1) * g.pitch) + cell - y;
    el.style.setProperty("left", `${(x / cap.width) * 100}%`);
    el.style.setProperty("top", `${(y / cap.height) * 100}%`);
    el.style.setProperty("width", `${(w / cap.width) * 100}%`);
    el.style.setProperty("height", `${(t / cap.height) * 100}%`);
  }

  // 이미지 한 장과 그 위의 알아보지 못한 칸 테두리. 테두리 위치는 %라서 이미지가 줄어도 칸에 붙어 있다
  function shotFrame(cap, marks) {
    const img = h("img", { src: cap.image_url, alt: "", width: cap.width, height: cap.height, decoding: "async", loading: "lazy" });
    const frame = h("span", { class: "shot-frame" }, img);
    frame.style.setProperty("--w", `${cap.width}px`);
    frame.style.setProperty("--ratio", `${cap.width} / ${cap.height}`);
    img.addEventListener("error", () => {
      frame.replaceChildren(h("span", { class: "shot-missing", text: "이미지를 불러오지 못했습니다." }));
      frame.classList.add("is-missing");
    });
    const layer = h("span", { class: "marks", "aria-hidden": "true" });
    for (const u of marks) {
      const box = h("span", { class: "mark", "data-key": cellKey(u.capture_id, u.row, u.col) }, h("span", { class: "mark-no", text: String(u.mark) }));
      placeBox(box, cap, u.row, u.col, u.rows, u.cols);
      layer.append(box);
    }
    for (const x of cap.out || []) {
      const box = h("span", { class: "mark-out" });
      placeBox(box, cap, x.row, x.col, x.rows, x.cols);
      layer.append(box);
    }
    frame.append(layer);
    return frame;
  }

  // 보상에서 뺀 것: 종류마다 센 것 { waystone: 2, large: 1 }을 "뺀 것 3: 경로석 2 · 장비 1"로(tracker/report.py excluded_text와 같다)
  const OUT_NAMES = { waystone: "경로석", tablet: "서판", jewel: "주얼", unusable: "붉은 바탕 장비", remembered: "답한 그림" };
  const outKinds = (out) => out.reduce((a, x) => Object.assign(a, { [x.kind]: (a[x.kind] || 0) + 1 }), {});
  const smallOut = (kinds) => [...Object.keys(OUT_NAMES), ...Object.keys(kinds).filter((k) => !OUT_NAMES[k] && k !== "large").sort()].filter((k) => kinds[k]);
  function outText(kinds) {
    kinds = kinds || {};
    const parts = [...smallOut(kinds).map((k) => [OUT_NAMES[k] || k, kinds[k]]), ...(kinds.large ? [["장비", kinds.large]] : [])];
    return parts.length ? `뺀 것 ${fmtInt(parts.reduce((a, p) => a + p[1], 0))}: ${parts.map(([name, n]) => `${name} ${fmtInt(n)}`).join(" · ")}` : "";
  }
  const outNote = (out) => {
    const kinds = outKinds(out);
    return `점선은 뺀 ${[...smallOut(kinds).map((k) => OUT_NAMES[k] || k), kinds.large ? "장비" : null].filter(Boolean).join("·")}`;
  };

  let viewer = null;    // 크게 보기 창(dialog). 처음 열 때 만든다
  let viewerOpener = null;

  function openViewer(cap, no, marks, focusKey, opener) {
    if (!viewer) {
      viewer = h("dialog", { class: "viewer", "aria-labelledby": "viewer-title" });
      viewer.addEventListener("close", () => {
        viewer.querySelector(".viewer-body").replaceChildren();
        if (viewerOpener && viewerOpener.isConnected) viewerOpener.focus();
        viewerOpener = null;
      });
      // 바깥(어두운 바탕)을 누르면 닫는다. Esc는 dialog가 스스로 닫는다
      viewer.addEventListener("click", (e) => { if (e.target === viewer) viewer.close(); });
      viewer.append(
        h("div", { class: "viewer-head" }, h("h3", { id: "viewer-title" }),
          h("button", { type: "button", class: "btn viewer-close", onclick: () => viewer.close() }, "닫기")),
        h("div", { class: "viewer-body" }),
        h("p", { class: "viewer-foot muted small" }));
      document.body.append(viewer);
    }
    viewerOpener = opener;
    viewer.querySelector("#viewer-title").textContent = `캡처 ${no} · ${fmtStamp(cap.taken_at)}`;
    viewer.querySelector(".viewer-foot").textContent =
      `${cap.width}x${cap.height}px · 격자 ${cap.grid.cols}x${cap.grid.rows}칸` + (marks.length ? ` · 테두리는 ${UNKNOWN}(번호는 아래 목록과 같음)` : "")
      + (cap.out && cap.out.length ? ` · ${outNote(cap.out)}` : "");
    const frame = shotFrame(cap, marks);
    frame.classList.add("is-large");
    viewer.querySelector(".viewer-body").replaceChildren(frame);
    // 번호 단추로 열었으면 그 칸을 강조한다. 크게 보기 안의 강조는 닫을 때까지 그대로 둔다
    // (목록 줄의 마우스·초점 처리는 크게 보기 밖만 건드린다. highlight 참고)
    if (focusKey) {
      for (const el of frame.querySelectorAll(`[data-key="${focusKey}"]`)) el.classList.add("hot");
    }
    viewer.showModal();
    viewer.querySelector(".viewer-close").focus();
  }

  // 목록의 칸과 페이지의 이미지 칸을 함께 강조한다. 크게 보기 창 안은 건드리지 않는다:
  // 창이 줄을 덮으면 브라우저가 그 줄에 mouseout을 보내는데, 그때 창 안의 강조까지 꺼지면 안 된다
  function highlight(key, on) {
    for (const el of document.querySelectorAll(`[data-key="${key}"]`)) {
      if (viewer && viewer.contains(el)) continue;
      el.classList.toggle("hot", on);
    }
  }

  function capturesBlock(run, captures, unknown) {
    const block = h("section", { class: "block" }, h("div", { class: "block-head" }, h("h3", { text: "캡처" }),
      captures.length ? h("p", { class: "muted small", text: `누르면 크게 봅니다. 테두리와 번호는 ${UNKNOWN}입니다.` + (captures.some((c) => c.out.length) ? ` ${outNote(captures.flatMap((c) => c.out))}입니다.` : "") }) : null));
    if (!captures.length) {
      const why = run.status === "skipped" ? "캡처가 없어 통계에서 뺀 판입니다."
        : run.status === "pending" ? "아직 캡처하지 않았습니다."
          : run.status === "active" ? "맵 안에 있는 판입니다. 은신처로 돌아와 캡처하면 여기에 보입니다." : "캡처가 없습니다.";
      block.append(emptyState(why, null));
      return block;
    }
    const list = h("div", { class: "shots" });
    captures.forEach((cap, i) => {
      const no = i + 1;
      const marks = unknown.filter((u) => u.capture_id === cap.id);
      const btn = h("button", {
        type: "button", class: "shot",
        "aria-label": `캡처 ${no} 크게 보기, ${cap.taken_at}에 찍음` + (marks.length ? `, ${UNKNOWN} ${marks.length}` : "")
          + (cap.out.length ? `, ${outText(outKinds(cap.out))}` : ""),
      }, shotFrame(cap, marks));
      btn.addEventListener("click", () => openViewer(cap, no, marks, null, btn));
      const unk = cap.analyzed_at === null ? "아직 분석 안 됨" : `${UNKNOWN} ${cap.unknown_cells}` + (cap.out.length ? ` · ${outText(outKinds(cap.out))}` : "");
      list.append(h("figure", { class: "shot-card" }, btn,
        h("figcaption", null, h("span", { class: "shot-no", text: `캡처 ${no}` }),
          h("span", { class: "muted num", text: ` ${fmtStamp(cap.taken_at)} · ${cap.grid.cols}x${cap.grid.rows}칸 · ${unk}` }))));
    });
    block.append(list);
    if (captures.length > 1) {
      block.append(h("p", { class: "muted small", text: "캡처 뒤 같은 맵에 다시 들어갔다 온 판입니다. 보상은 캡처들의 합입니다." }));
    }
    // 이미지의 칸에 마우스를 올리면 목록의 그 줄도 강조한다
    list.addEventListener("mouseover", (e) => { const m = e.target.closest(".mark"); if (m) highlight(m.dataset.key, true); });
    list.addEventListener("mouseout", (e) => { const m = e.target.closest(".mark"); if (m) highlight(m.dataset.key, false); });
    return block;
  }

  const UNKNOWN_COLUMNS = [
    { key: "mark", label: "번호", value: (u) => u.mark, cell: (u) => h("button", { type: "button", class: "mark-btn", title: "이미지에서 이 칸 크게 보기", "aria-label": `${u.mark}번 칸: 캡처 ${u.captureNo}, ${u.row + 1}행 ${u.col + 1}열. 크게 보기` }, String(u.mark)) },
    { key: "capture", label: "캡처", num: true, value: (u) => u.captureNo, cell: (u) => `${u.captureNo}` },
    { key: "row", label: "행", num: true, value: (u) => u.row, cell: (u) => `${u.row + 1}` },
    { key: "col", label: "열", num: true, value: (u) => u.col, cell: (u) => `${u.col + 1}` },
    { key: "kind", label: "모르는 것", value: (u) => u.kind, cell: (u) => (u.kind === "count" ? "개수" : "아이템") },
    { key: "guess", label: "아이템 / 1순위 후보", value: (u) => u.name || u.guess, cell: (u) => (u.name ? u.name : u.guess ? h("span", null, u.guess, h("span", { class: "muted", text: " (후보)" })) : h("span", { class: "muted", text: "후보 없음" })) },
    { key: "count", label: "읽은 개수", num: true, value: (u) => u.count, cell: (u) => fmtInt(u.count) },
  ];

  // ---- 정리할 것

  async function showTodo(league) {
    const token = ++renderToken;
    const list = await loadList(league);
    if (token !== renderToken) return;
    renderTop("todo", list.league, list);
    window.TrackerAPI.title(`정리할 것 · ${leagueLabel(list.league)}`);
    const d = todoFacts(list);
    const badge = (n) => (n ? h("span", { class: "badge", text: fmtInt(n) }) : null);
    const card = (name, title, n, text, link) => h("section", { class: "card", "data-card": name }, h("h3", null, title, " ", badge(n)),
      h("p", { class: "sub", text }), link);
    const button = (href, text) => h("p", null, goLink({ class: "btn", href, text }));
    const cells = card("unknown", UNKNOWN, d.unknown, (d.unknown
      ? "캡처에서 무슨 아이템인지, 또는 몇 개인지 읽지 못한 칸입니다. 같은 모양끼리 묶여 있어 한 번에 정할 수 있습니다." : "지금 정할 칸이 없습니다.")
      + (d.locked ? ` 기록 중인 묶음의 ${fmtInt(d.locked)}칸은 기록을 끈 뒤에 정합니다.` : ""),
    button(viewHref("unknown", list.league), d.unknown ? "칸 정리하기 →" : "칸 화면 열기 →"));
    const runs = card("runs", "아직 분석 안 된 판", d.unanalyzed, d.missing
      ? "아이템이 몇 개인지 아직 읽지 못해 계산을 미뤘습니다. 숫자를 한 번 알려 주면 바로 계산합니다."
      : d.unanalyzed ? "캡처를 아직 읽지 않은 판이라 수치에서 뺐습니다. 이 창을 닫고, 맵 밖에서 게임 위 오버레이를 펼쳐 [통계]를 다시 누르면 분석합니다." : "모든 판을 분석했습니다.",
    d.missing ? button("#/glyphs", `${TEACH} →`)
      : h("p", { class: "sub" }, "해상도를 바꿨거나 개수를 자주 틀리면 ", goLink({ class: "link", href: "#/glyphs", text: "숫자 다시 알려 주기 →" })));
    const parts = [h("h2", { class: "sr", tabindex: "-1", text: "정리할 것" }), h("div", { class: "grid g2" }, cells, runs)];
    if (views.answers && api.editing) {
      parts.push(h("section", { class: "card", "data-card": "answers" }, h("h3", { text: "답한 그림" }),
        h("p", { class: "sub", text: "알아보지 못한 칸에 한 번 답하면 그 그림을 기억해, 다음부터 같은 그림은 묻지 않고 같은 답으로 처리합니다. 잘못 답한 것은 여기서 지우세요." }),
        button("#/answers", "답한 그림 보기 →")));
    }
    const recent = h("div");
    parts.push(h("section", { class: "card", "data-card": "edits" }, h("h3", { text: "최근에 고친 것" }), recent));
    if (!(window.TrackerEdit && api.editing)) recent.append(h("p", { class: "sub", text: "이 화면은 보기만 합니다. 고친 기록과 되돌리기는 오버레이의 [통계]로 연 화면에서 볼 수 있습니다." }));
    $main.replaceChildren(...parts);
    decorate("todo", null, { slot: recent });
  }

  // 글자 기준 모양이 없는 칸 크기가 있으면(캡처 분석을 미룸) 요약과 정리할 것 위에 한 줄 안내.
  // 상태는 api.leagues()의 marks(tracker/marks_files.py status)
  function renderMarksNote(marks, here) {
    if (!$marksNote) return;
    const missing = marks && marks.missing && marks.missing.length ? marks.missing : null;
    const without = marks && marks.without && marks.without.length ? marks.without : null;   // '모양 없이 분석'을 고른 칸 크기
    $marksNote.hidden = !(missing || without) || !here;
    if ($marksNote.hidden) return;
    const text = [];
    if (missing) {
      text.push("아이템이 몇 개인지 아직 읽지 못합니다. 숫자가 어떻게 생겼는지 한 번만 알려 주세요."
        + (marks.waiting ? ` 캡처 ${fmtInt(marks.waiting)}장이 계산을 기다립니다.` : ""));
    }
    if (without) {
      text.push("숫자를 읽지 않고 분석하는 중입니다(아이템 종류만, 개수·등급은 '모름')."
        + (marks.pending ? ` 캡처 ${fmtInt(marks.pending)}장은 다음에 통계를 열 때 분석합니다.` : "")
        + " 개수를 적기 전까지 그 판의 가치는 0이라 시간당 가치가 낮게 나옵니다.");
    }
    $marksNote.replaceChildren(text.join(" ") + " ",
      h("a", { class: "btn btn-small", href: "#/glyphs", text: TEACH }));
  }

  // ---- 길 찾기

  function errorView(err) {
    const status = err && err.status;
    rec = null;
    if (api.mode === "http" && status === 0) {      // 서버가 꺼졌다. 새 서버가 뜨면 edit.js의 ping이 알고 화면을 다시 읽는다
      const off = h("div", null, h("div", { class: "view-head" }, h("h2", { tabindex: "-1", text: "지금은 볼 수 없습니다" })),
        h("p", { class: "notice warn server-off", text: api.SERVER_OFF }));
      $main.replaceChildren(off);
      // 잠깐 닿지 못한 것이었거나 아직 ping을 보내지 않는 때(처음 열다가 끊김)에는 다시 읽을 길을 둔다
      const again = () => { if (off.isConnected) off.append(h("p", { class: "actions" }, retry())); };
      const edit = window.TrackerEdit;
      if (edit && edit.settle) edit.settle();
      if (!edit || !edit.check) again();
      else edit.check().then((ok) => { if (ok !== false) again(); });
      return;
    }
    const title = status === 404 ? "찾는 기록이 없습니다." : "통계를 불러오지 못했습니다.";
    $main.replaceChildren(h("div", { class: "view-head" }, h("h2", { tabindex: "-1", text: title })),
      h("p", { class: "notice crit", text: (err && err.message) || String(err) }),
      h("p", { class: "actions" },
        status === 404 ? [h("a", { class: "link", href: "#/records", text: "기록으로" }), h("a", { class: "link", href: "#/", text: "요약으로" })]
          : retry()));
  }
  const retry = () => h("button", { type: "button", class: "btn", onclick: () => { leagues = null; forgetData(); route(); } }, "다시 불러오기");

  // 주소(#/...)를 화면 하나로 푼다. 손으로 고친 주소나 깨진 즐겨찾기도 올 수 있으므로,
  // 풀지 못하는 주소(깨진 % 인코딩, 숫자가 아닌 묶음·판 번호)는 404처럼 "찾는 기록이 없습니다"로 끝낸다
  function parseRoute(hash) {
    const bad = () => new api.ApiError(`주소를 읽지 못했습니다: #${hash}`, 404);
    let parts;
    try {
      parts = hash.split("/").filter(Boolean).map(decodeURIComponent);
    } catch (err) {
      throw bad();
    }
    const id = (s) => { if (!/^[1-9][0-9]{0,15}$/.test(s)) throw bad(); return s; };
    // 리그가 없는 기록(league "")의 주소는 끝이 "/"다: "#/league/", "#/records/", "#/options/"
    const league = () => (parts.length === 2 ? parts[1] : /^\/?[^/]+\/$/.test(hash) ? "" : null);
    if (parts.length === 0) return { view: "home", league: null };
    if (parts.length > 2) throw bad();
    if (parts[0] === "batch" && parts.length === 2) return { view: "records", batch: id(parts[1]) };
    if (parts[0] === "run" && parts.length === 2) return { view: "records", run: id(parts[1]) };
    if (parts[0] === "league") return { view: "home", league: parts.length === 2 ? parts[1] : "" };
    if (parts[0] === "records" || parts[0] === "todo") return { view: parts[0], league: league() };
    if (Object.prototype.hasOwnProperty.call(views, parts[0]) && views[parts[0]]) return { view: "ext", name: parts[0], league: league() };
    throw bad();
  }

  // 등록된 다른 화면을 그린다(app.js 머리의 "다른 화면 붙이기")
  async function showExt(name, league) {
    const token = ++renderToken;
    const view = views[name], menu = view.menu || name;
    let lg = league !== null ? league : leagues.current;
    renderTop(menu, lg, null);
    if (view.global) renderLeagueNote(null);      // 리그와 상관없는 화면(정규식 등)
    // 남은 일 숫자와 시세: 묶음 목록은 화면을 기다리게 하지 않고 따로 읽는다. 그 화면에서 고친 뒤 다시 그릴 때도 맞춘다
    const refresh = () => {
      loadList(lg).then((list) => { if (token === renderToken) { renderBadge(list); renderBasis(list.prices, list.batches.length > 0); } }, () => {});
    };
    refresh();
    window.TrackerAPI.title(`${view.label || name}`);
    await view.render({
      main: $main, league: lg, api, h,
      alive: () => token === renderToken,
      showBasis: (prices, hasBatches) => { if (token === renderToken) renderBasis(prices, hasBatches); },
      showLeague: (n) => { if (token === renderToken) { lg = n; if (leagues) renderLeagueNote(n); refresh(); } },
      leagueLabel,
      todoLink: () => h("p", { class: "back" }, goLink({ class: "link", href: viewHref("todo", lg), text: "← 정리할 것" })),
      editCtx,        // edit.js의 단추를 그리면서 붙일 때 넘길 것(deaths-view.js)
      forget: () => { leagues = null; forgetData(); },     // 다음 화면에서 리그 목록(과 숫자를 익힌 상태)을 다시 받게
      fmt: { time: fmtTime, span: fmtSpan, div: fmtDiv, chaos: fmtChaos, int: fmtInt, unit: fmtUnit, stamp: fmtStamp, short: fmtShort, pct: fmtPct },
      parts: {
        sortTable, tile, emptyState, masterName,
        // 표의 정렬 상태 읽기·바꾸기(표 밖의 정렬 고르기용. 바꾼 것은 머리 칸을 누른 것처럼 이 브라우저에 남는다)
        getSort: (n) => sorts[n] || null,
        setSort: (n, key, dir) => { sorts[n] = { key, dir }; savePrefs(); },
      },
    });
    // 편집 서버로 열었으면 바닥줄(편집 기록, 편집 끝내기)과 1분마다의 ping이 이 화면에서도 돌게 한다. 그 화면이 고치는 것은
    // 스스로 하고(예: 알아보지 못한 칸), 알림 줄은 TrackerEdit.notify로 쓴다
    if (token === renderToken) decorate(name, null);
  }

  // ---- 메뉴

  // 등록된 화면의 메뉴를 보이게 한다. index.html에 자리(data-slot)가 있으면 그것을, 없으면 끝에 새로. menu가 있는 화면은 빼고
  function setupMenu() {
    const list = $tabs.querySelector("ul");
    for (const [name, view] of Object.entries(views)) {
      if (!view || typeof view.render !== "function" || view.menu) continue;
      let slot = $tabs.querySelector(`[data-slot="${CSS.escape(name)}"]`);
      if (!slot) {
        slot = h("li", { "data-slot": name }, h("a", { href: `#/${encodeURIComponent(name)}`, "data-view": name }));
        list.append(slot);
      }
      if (view.label) slot.querySelector("a").textContent = view.label;
      slot.hidden = false;
    }
  }

  // 지금 메뉴에 표시하고, 메뉴 주소가 지금 보는 리그를 따라가게
  function renderMenu(active, league) {
    for (const a of $tabs.querySelectorAll("a[data-view]")) {
      a.setAttribute("href", viewHref(a.dataset.view, league));
      if (a.dataset.view === active) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    }
  }

  // ---- 키보드: / 찾기 칸, [ ] 앞뒤 묶음·판, Esc 시세 설명 닫기
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const box = $basis.querySelector("details");
      if (box && box.open) { box.open = false; box.querySelector("summary").focus(); }
      return;
    }
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing) return;
    const el = e.target;
    if (el && (el.isContentEditable || /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName))) return;
    if (viewer && viewer.open) return;
    if (document.querySelector("dialog.edit-dialog[open]")) return;   // 고치기 대화 상자가 떠 있는 동안 뒤 화면을 옮기지 않는다
    if (!rec || !rec.root.isConnected) return;
    if (e.key === "/") {
      const box = document.getElementById("batch-search");
      if (box) { e.preventDefault(); box.focus(); box.select(); }
    } else if (e.key === "[" || e.key === "]") {
      const runs = /^#\/run\//.test(location.hash);
      const ids = runs ? rec.batch.runs.map((r) => r.id) : rec.list.batches.map((b) => b.id).sort((a, b) => a - b);
      const next = ids[ids.indexOf(runs ? rec.runId : rec.batchId) + (e.key === "[" ? -1 : 1)];
      if (next !== undefined) { e.preventDefault(); location.hash = `#/${runs ? "run" : "batch"}/${next}`; }
    }
  });

  let routeSeq = 0;
  async function route() {
    const my = ++routeSeq;
    const hash = location.hash.replace(/^#/, "") || "/";
    const keep = route.keep;       // 고친 뒤 다시 그리기: 보던 자리(스크롤)를 지킨다
    route.keep = false;
    const scrollY = window.scrollY || 0;
    const before = { first: $main.firstChild, count: $main.childNodes.length };
    if (rec && rec.root.isConnected) rec.scrollTop = rec.scroll.scrollTop;
    const inPlace = /^\/(records|batch|run)(\/|$)/.test(hash) && rec && rec.root.isConnected;
    showRecords.after = null;
    $main.setAttribute("aria-busy", "true");
    // 0.3초 안에 못 그리면(묶음 파일을 처음 읽을 때, 느린 서버) 빈 화면 대신 "불러오는 중"을 보인다.
    // 그동안 본문이 이미 바뀌었으면(화면이 먼저 일부를 그리고 더 기다리는 중, 또는 뒤에 연 다른 화면이 먼저 그림) 덮지 않는다.
    // [기록] 안에서 다른 묶음·판을 고르거나 고친 뒤 다시 그릴 때는 보던 것을 둔 채 기다린다
    const slow = keep || inPlace ? null : setTimeout(() => {
      if ($main.firstChild !== before.first || $main.childNodes.length !== before.count) return;
      $main.replaceChildren(h("p", { class: "loading muted", role: "status", text: "불러오는 중…" }));
    }, 300);
    try {
      if (!leagues) leagues = await api.leagues();
      const where = parseRoute(hash);
      // 요약에는 미뤄 둔 캡처가 있으면 큰 안내(learnCard)가 대신 있다
      renderMarksNote(leagues.marks, where.view === "todo" || (where.view === "home" && !deferred(leagues.marks)));
      const league = where.league !== null && where.league !== undefined ? where.league : leagues.current;
      if (where.view === "records") await showRecords(Object.assign(where, { league }));
      else if (where.view === "ext") await showExt(where.name, where.league);
      else if (where.view === "todo") await showTodo(league);
      else await showHome(league);
    } catch (err) {
      if (my !== routeSeq) return;       // 그사이 다른 화면으로 갔다. 늦은 오류로 덮지 않는다
      console.warn(err);
      if (leagues) { renderLeagueNote(null); renderMenu(null, null); }
      $basis.replaceChildren();
      errorView(err);
    } finally {
      clearTimeout(slow);
      if (my === routeSeq) $main.removeAttribute("aria-busy");
    }
    if (my !== routeSeq) return;
    if (rec && !rec.root.isConnected) rec = null;
    // 화면을 바꾼 뒤에는 제목으로 초점을 옮긴다(키보드·화면 읽기 프로그램용). 처음 열 때와 [기록] 안에서 고르는 동안은 옮기지
    // 않는다(목록과 판 표에서 이어서 고를 수 있게. 무엇을 골랐는지는 숨은 알림 줄이 읽는다)
    const h2 = $main.querySelector("h2");
    const redrawn = $main.firstChild !== before.first;
    if (h2 && route.moved && redrawn) h2.focus({ preventScroll: keep || inPlace });
    if (keep && window.scrollTo) window.scrollTo(0, scrollY);
    else if (showRecords.after) showRecords.after();
    else if (route.moved && redrawn && window.scrollTo) window.scrollTo(0, 0);
    route.moved = true;
  }

  function renderFoot() {
    if (api.mode === "static") {
      $foot.append(h("p", { class: "muted small", text: `이 화면은 통계를 연 ${api.generatedAt}의 기록과 시세로 만든 것입니다. 새 기록을 보려면 통계를 다시 여세요.` }));
      return;
    }
    if (api.mode === "http") {
      $foot.append(h("p", { class: "muted small", text: "이 화면은 이 PC 안에서만 열리는 편집 서버가 보여 줍니다. 열어 두면 새 판과 캡처가 저절로 나타납니다. 캡처는 찍은 직후와 숫자를 알려 준 직후, [통계]를 누를 때 분석합니다. 새 시세는 은신처에서 [통계]를 누를 때만 받습니다." }));
      return;
    }
    if (api.mode !== "mock") return;
    const links = Object.entries(api.mockScenarios).map(([key, label]) => {
      const cur = key === api.mockScenario;
      return h("li", null, cur ? h("span", { "aria-current": "true", text: label })
        : h("a", { href: `?mock=${key}${location.hash}`, text: label }));
    });
    $foot.append(h("p", null, h("span", { class: "tag warn", text: "모의 데이터" }),
      " 실제 기록이 아닙니다. 프로그램의 통계 서버를 연결하면 실제 기록을 보여 줍니다."),
      h("nav", { "aria-label": "모의 상태" }, h("span", { class: "muted", text: "모의 상태: " }), h("ul", { class: "inline" }, links)));
  }

  window.addEventListener("hashchange", route);
  setupMenu();
  renderFoot();
  route();
})();
