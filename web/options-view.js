/* 옵션 비교 화면(#/options, #/options/<리그>). 읽기만 한다. 데이터는 window.TrackerAPI.options(api.js)로만 얻는다.
 *
 * window.TrackerViews.options로 등록한다(app.js 머리의 "다른 화면 붙이기"). 메뉴, 주소, 보고 있는 리그는 app.js가 맡고,
 * render(ctx)가 이 화면을 그린다. highlights(res, fmt)는 요약 화면의 카드 둘에 넣을 옵션을 고른다. 화면에 넣는 글자는 모두
 * textContent로 넣는다(옵션 문구는 사용자가 복사한 글에서 나온 것이라 HTML로 해석하지 않는다).
 *
 * 계산은 tracker/options_report.py가 한다(docs/web-api.md "옵션 분석"). 이 화면은 거르고 정렬하고 보여 주기만 한다.
 * 표는 다섯 칸(옵션, 판당 시간, 시간당 가치, 믿을 만함, 판 수)이고, 나머지 수치(비율, 판당 가치, 95% 구간, 수치 범위, 묶음 수)는
 * [자세한 수치 보기]를 눌렀을 때 보인다(사용자 결정 2026-12-22).
 */
(function () {
  "use strict";

  const KIND = {
    tablet_type: { label: "서판 종류", short: "서판 종류", group: "tablet" },
    tablet: { label: "서판 옵션", short: "서판", group: "tablet" },
    waystone: { label: "경로석 옵션", short: "경로석", group: "waystone" },
  };

  const KINDS = [["all", "모두"], ["tablet", "서판"], ["waystone", "경로석"]];

  // 정렬 고르기: [표의 칸, 글자, 시세가 있어야 하는지, 자세한 수치에서만]. 모두 큰 순(내림차순)
  const SORTS = [
    ["diff", "시간당 가치", true, false],
    ["run_time", "판당 시간", false, false],
    ["run_value", "판당 가치", true, true],
  ];
  const TABLE = "options";

  // 믿을 만함(주 세션이 정한 기준 2026-12-22, 사용자가 바꿀 수 있음). 서버가 준 few(표본 적음)와 clear(시간당 가치 차이의 95% 구간이
  // 0을 포함하지 않음)만 본다
  const TRUST = {
    3: "판이 충분하고 시간당 가치 차이가 뚜렷함",
    2: "판은 충분하지만 시간당 가치 차이가 뚜렷하지 않음(우연일 수 있음)",
    1: "판이 적음(더 쌓이면 크게 바뀔 수 있음)",
  };
  const trustOf = (o, priced) => (o.few ? 1 : !priced ? null : o.clear ? 3 : 2);

  // 화면 안에서만 쓰는 상태(리그가 바뀌면 거르기와 고른 옵션은 새로. 자세히 보기는 그대로)
  const state = { league: null, query: "", kind: "all", hideFew: false, selected: null, more: false };

  // app.js의 ctx를 이 파일이 쓰는 이름으로
  function adapt(ctx) {
    return {
      h: ctx.h, main: ctx.main, api: ctx.api, alive: ctx.alive,
      sortTable: ctx.parts.sortTable, tile: ctx.parts.tile, emptyState: ctx.parts.emptyState, masterName: ctx.parts.masterName,
      getSort: ctx.parts.getSort, setSort: ctx.parts.setSort, leagueLabel: ctx.leagueLabel,
      fmtDiv: ctx.fmt.div, fmtChaos: ctx.fmt.chaos, fmtInt: ctx.fmt.int, fmtTime: ctx.fmt.time, fmtPct: ctx.fmt.pct, fmtSpan: ctx.fmt.span,
    };
  }

  // 요약 화면의 카드: 시간당 가치를 많이 올린 옵션과 판당 시간을 많이 늘린 옵션, 셋씩. 판이 충분한 옵션에서만 고르고,
  // 그런 옵션이 하나도 없으면 판이 적은 것에서 고르고 few로 알린다
  function highlights(res, fmt) {
    const enough = res.options.filter((o) => !o.few);
    const pool = enough.length ? enough : res.options;
    const top = (get, text, min) => pool.map((o) => [o, get(o)]).filter(([, v]) => v !== null && v !== undefined && v >= min)
      .sort((a, b) => b[1] - a[1]).slice(0, 3).map(([o, v]) => ({ id: o.id, label: o.label.replace(/\n/g, " / "), text: text(v) }));
    return {
      priced: res.priced, few: !enough.length,
      value: res.priced ? top((o) => o.diff, (v) => `+${fmt.div(v)} div`, 0.005) : [],
      time: top((o) => o.per_run_seconds && o.per_run_seconds.diff, (v) => `판당 +${fmt.span(Math.round(v))}`, 0.5),
    };
  }

  async function render(ctx) {
    const ui = adapt(ctx);
    const { h } = ui;
    const res = await ui.api.options(ctx.league);
    if (!ui.alive()) return;
    if (state.league !== res.league) Object.assign(state, { league: res.league, query: "", kind: "all", hideFew: false, selected: null });
    ctx.showLeague(res.league);
    ctx.showBasis(res.prices, res.all !== null && res.all.runs > 0);
    window.TrackerAPI.title(`옵션 비교 · ${ui.leagueLabel(res.league)}`);

    const title = h("h2", { class: "sr", tabindex: "-1", text: `${ui.leagueLabel(res.league)}의 옵션 비교` });
    if (!res.all || !res.all.runs) {
      ui.main.replaceChildren(title, ui.emptyState("비교할 판이 없습니다.",
        "캡처를 분석한 판이 생기면 여기에 서판·경로석 옵션별 비교가 보입니다. 서판과 경로석은 기록 중에 F4로 등록합니다."));
      return;
    }
    const note = h("p", { class: "notice warn" }, h("strong", { text: "참고용입니다(상관). " }),
      "여러 옵션이 함께 붙어 나오므로, 차이가 꼭 그 옵션 때문이라고 할 수는 없습니다.");

    const detail = h("div", { class: "opt-slot" });
    const controlSlot = h("div");
    const tileSlot = h("div", { class: "opt-slot" });
    const tableSlot = h("div", { class: "opt-table-slot" });
    const comboSlot = h("div");
    const masterSlot = h("div");
    const drawAll = () => {
      controlSlot.replaceChildren(controls(ui, res, drawTable, drawAll));
      tileSlot.replaceChildren(...(state.more ? [tiles(ui, res)] : []));
      comboSlot.replaceChildren(combosBlock(ui, res));
      masterSlot.replaceChildren(mastersBlock(ui, res));
      drawTable();
    };
    const drawTable = () => {
      const rows = filtered(res.options);
      tableSlot.replaceChildren(rows.length ? optionTable(ui, res, rows, (o) => {
        state.selected = o.id;
        drawDetail();
        drawTable();
        const head = detail.querySelector("h3");
        if (head) head.focus();
      }, drawAll) : ui.emptyState(res.options.length ? "조건에 맞는 옵션이 없습니다." : "등록한 서판·경로석에서 읽은 옵션이 없습니다.",
        res.options.length ? "검색어나 거르기를 바꿔 보세요." : "서판과 경로석은 기록 중에 Ctrl+C 뒤 F4로 등록합니다."));
    };
    const drawDetail = () => {
      const o = res.options.find((x) => x.id === state.selected);
      detail.replaceChildren(...(o ? [optionDetail(ui, res, o, () => {
        state.selected = null;
        drawDetail();
        drawTable();
        const back = [...tableSlot.querySelectorAll(".opt-open")].find((b) => b.getAttribute("data-option") === String(o.id));
        if (back) back.focus();
      })] : []));
    };
    const more = h("button", { type: "button", id: "opt-more", class: "link-btn", "aria-expanded": String(state.more) });
    const moreText = () => { more.textContent = state.more ? "간단히 보기" : "자세한 수치 보기(구간, 판당 가치, 수치 범위)"; more.setAttribute("aria-expanded", String(state.more)); };
    more.addEventListener("click", () => { state.more = !state.more; moreText(); drawAll(); });
    moreText();
    drawAll();
    drawDetail();
    ui.main.replaceChildren(title, note, controlSlot, guide(ui, res), tileSlot, detail,
      h("section", { class: "card opt-card", "aria-label": "옵션별 비교" }, tableSlot, h("p", { class: "opt-more" }, more)), comboSlot, masterSlot);
  }

  // 읽는 법(접어 둔다)
  function guide(ui, res) {
    const { h } = ui;
    const s = res.settings;
    const dots = (n) => h("li", null, trustDots(h, n), ` ${TRUST[n]}`);
    return h("details", { class: "fold help" }, h("summary", { text: "읽는 법" }), h("div", { class: "fold-body" },
      h("p", { text: "그 옵션이 있던 판과 없던 판을 비교한 차이입니다(있을 때 − 없을 때). 판당 시간이 +면 한 판이 더 오래 걸린 옵션이고, "
        + "시간당 가치가 +면 같은 시간에 더 많이 번 옵션입니다." }),
      h("p", { text: "믿을 만함:" }), h("ul", { class: "dots-help" }, dots(3), dots(2), dots(1)),
      h("p", { class: "sub", text: `판이 적음: 있는 쪽이나 없는 쪽이 ${s.min_runs}판 미만이거나, 묶음이 서판 옵션 ${s.min_batches.tablet}개·경로석 옵션 ${s.min_batches.waystone}개 미만일 때. 흐리게 보입니다.` }),
      h("details", { class: "fold" }, h("summary", { text: "계산 방법" }), h("div", { class: "fold-body" },
        h("p", { class: "sub", text: "판당 시간 = 맵 안 시간 합 ÷ 판 수, 판당 가치 = 가치 합 ÷ 판 수, 시간당 가치 = 가치 합 ÷ 맵 안 시간 합. "
          + "서판 옵션은 그 묶음의 모든 판에, 경로석 옵션은 그 판에 붙습니다. 경로석 옵션의 '없는 판'은 경로석을 등록한 판 중 그 옵션이 없는 판입니다." }),
        h("p", { class: "sub", text: `'뚜렷함'은 차이의 ${Math.round(s.level * 100)}% 구간이 0을 포함하지 않을 때입니다. 구간은 묶음 단위 부트스트랩(${s.bootstrap_reps}번, 같은 묶음의 판은 함께 뽑음)으로 냅니다. `
          + "옵션이 많으면 그중 몇 개는 우연히 뚜렷하게 나올 수 있습니다. 큰 드롭도 빼지 않았습니다(가장 큰 판 하나를 뺀 값은 옵션을 눌러 자세한 수치에서)." })))));
  }

  function tiles(ui, res) {
    const { h } = ui;
    return h("div", { class: "tiles" },
      ui.tile("분석한 판", ui.fmtInt(res.all.runs), `묶음 ${res.all.batches}`, res.unanalyzed_runs ? `아직 분석 안 된 ${res.unanalyzed_runs}판은 뺌` : null),
      ui.tile("판당 시간", ui.fmtTime(res.all.seconds_per_run), res.priced ? `판당 ${ui.fmtDiv(res.all.divine_per_run)} div` : null),
      ui.tile("전체 시간당", res.priced ? `${ui.fmtDiv(res.all.divine_per_hour)} div` : "-", res.priced ? `${ui.fmtChaos(res.all.chaos_per_hour)} 카오스` : null),
      ui.tile("경로석 등록 판", ui.fmtInt(res.waystone_registered.runs),
        res.priced && res.waystone_registered.runs ? `${ui.fmtDiv(res.waystone_registered.divine_per_hour)} div/시간` : null),
      ui.tile("옵션", ui.fmtInt(res.options.length), `판이 충분한 것 ${res.options.filter((o) => !o.few).length}`));
  }

  // 하나 고르기(라디오). items: [[값, 글자나 노드들, title, 끔]]
  function segment(ui, name, label, items, now, change) {
    const { h } = ui;
    return h("div", { class: "opt-seg", role: "radiogroup", "aria-label": label }, items.map(([key, text, title, off]) => {
      const id = `opt-${name}-${key}`;
      const input = h("input", { type: "radio", name: `opt-${name}`, id, value: key, checked: now === key, disabled: !!off });
      input.addEventListener("change", () => change(key));
      return h("label", { for: id, class: `opt-seg-item${off ? " is-off" : ""}`, title: title || null }, input, h("span", null, text));
    }));
  }

  function filtered(options) {
    const q = state.query.trim().toLowerCase();
    return options.filter((o) => (state.kind === "all" || KIND[o.kind].group === state.kind)
      && (!state.hideFew || !o.few)
      && (!q || o.label.toLowerCase().includes(q)));
  }

  // 지금 정렬(표 머리를 눌러 바꾼 것 포함). 남긴 것이 없거나 지금 표에 없는 칸이면 기본
  function currentSort(ui, res) {
    const got = ui.getSort(TABLE);
    // optionTable의 칸과 같게(시세가 없으면 가치 칸이 없다)
    const keys = ["label", "run_time", "trust", "with_runs"].concat(res.priced ? ["diff"] : [],
      state.more ? ["ranges", "with_batches", ...(res.priced ? ["run_value", "interval"] : [])] : []);
    return got && keys.includes(got.key) && (got.dir === "asc" || got.dir === "desc") ? got
      : { key: res.priced ? "diff" : "run_time", dir: "desc" };
  }

  function controls(ui, res, redraw, redrawAll) {
    const { h } = ui;
    const search = h("input", { type: "search", id: "opt-search", class: "search", placeholder: "옵션 찾기", "aria-label": "옵션 찾기", value: state.query, autocomplete: "off" });
    search.addEventListener("input", () => { state.query = search.value; redraw(); });
    // 정렬 고르기: 표 머리를 눌러 다른 칸으로 정렬하면 아무것도 고르지 않은 것으로 보인다
    const now = currentSort(ui, res);
    const sorts = segment(ui, "sort", "정렬", SORTS.filter(([, , , more]) => !more || state.more).map(([key, label, needPrice]) => {
      const off = needPrice && !res.priced;
      return [key, label, off ? "시세가 없어 가치를 계산하지 않았습니다." : `${label} 차이가 큰 것부터`, off];
    }), now.dir === "desc" ? now.key : null, (key) => { ui.setSort(TABLE, key, "desc"); redrawAll(); focusId(`opt-sort-${key}`); });
    const few = h("input", { type: "checkbox", id: "opt-hide-few", checked: state.hideFew });
    few.addEventListener("change", () => { state.hideFew = few.checked; redraw(); });
    return h("div", { class: "opt-controls" },
      segment(ui, "kind", "옵션 종류", KINDS, state.kind, (key) => { state.kind = key; redraw(); }),
      h("span", { class: "opt-sort-row" }, h("span", { class: "sub", "aria-hidden": "true", text: "정렬" }), sorts), search,
      h("label", { class: "opt-check", for: "opt-hide-few" }, few, " 판이 적은 것 숨기기"));
  }

  function focusId(id) {
    const el = document.getElementById(id);
    if (el) el.focus();
  }

  function fewText(settings, o) {
    const batches = settings.min_batches[KIND[o.kind].group];
    return `있는 쪽이나 없는 쪽이 ${settings.min_runs}판 미만이거나 묶음 ${batches}개 미만`;
  }

  const kindTag = (h, o) => h("span", { class: `opt-kind opt-kind-${KIND[o.kind].group}`, text: KIND[o.kind].short });

  // 점 셋: 채운 동그라미와 빈 동그라미로(색만으로 가르지 않게) 보이고, 뜻은 title과 숨은 글에
  function trustDots(h, n) {
    if (n === null) return h("span", { class: "muted", title: "시세가 없어 시간당 가치를 비교하지 못함", text: "-" });
    return h("span", { class: "dots", title: TRUST[n], role: "img", "aria-label": `3점 중 ${n}점: ${TRUST[n]}` },
      [1, 2, 3].map((i) => h("span", { class: i <= n ? "dot-on" : "dot-off" })));
  }

  const sign = (v) => (v > 0 ? "+" : v < 0 ? "−" : "±");

  // 차이(div)를 부호와 함께
  function fmtDiff(ui, v) {
    if (v === null || v === undefined) return "-";
    return (v > 0 ? "+" : v < 0 ? "−" : "") + ui.fmtDiv(Math.abs(v));
  }

  // 차이(초)를 부호와 분:초로
  function fmtSecDiff(ui, v) {
    if (v === null || v === undefined) return "-";
    const r = Math.round(v);
    return `${sign(r)}${ui.fmtTime(Math.abs(r))}`;
  }

  function fmtRatio(v) {
    return v === null || v === undefined ? "-" : `×${v.toFixed(2)}`;
  }

  // 비율을 %로(×1.18 -> +18%)
  const ratioPct = (ui, r) => (r === null || r === undefined ? "-" : ui.fmtPct((r - 1) * 100));

  function fmtInterval(ui, iv, fmt) {
    fmt = fmt || ((v) => fmtDiff(ui, v));
    return iv ? `${fmt(iv[0])} ~ ${fmt(iv[1])}` : "-";
  }

  function rangesText(o) {
    if (!o.ranges || !o.ranges.length) return "";
    return o.ranges.map(([lo, hi]) => (lo === hi ? `${lo}` : `${lo}–${hi}`)).join(", ");
  }

  // 세 지표를 같은 모양 {diff, ratio, interval, clear}로. 시간당 가치는 옵션의 맨 위 칸에 있다
  const hourOf = (o) => ({ diff: o.diff, ratio: o.ratio, interval: o.interval, clear: o.clear });
  const METRIC = {
    run_time: { get: (o) => o.per_run_seconds, fmt: fmtSecDiff, unit: "판당 분:초", colored: false },
    run_value: { get: (o) => o.per_run_divine, fmt: fmtDiff, unit: "div/판", colored: true },
    diff: { get: hourOf, fmt: fmtDiff, unit: "div/시간", colored: true },
  };

  // 표의 차이 칸. 판당 시간은 "+17초"처럼 읽기 쉽게, 0으로 반올림되면 "차이 없음". 나쁜 쪽(시간이 늘거나 가치가 줄면)은 붉게.
  // 뚜렷하면 굵게. 자세한 수치에서는 아랫줄에 비율
  function metricCell(ui, res, o, key) {
    const { h } = ui;
    const m = METRIC[key].get(o);
    if (!m || m.diff === null || m.diff === undefined) return h("span", { class: "muted", text: "-" });
    const time = key === "run_time";
    const v = time ? Math.round(m.diff) : Math.round(m.diff * 100) / 100;
    const good = time ? v < 0 : v > 0;
    const text = !v ? "차이 없음" : `${v > 0 ? "+" : "−"}${time ? ui.fmtSpan(Math.abs(v)) : ui.fmtDiv(Math.abs(v))}`;
    const cell = h("span", { class: [!v ? "muted" : good ? "opt-up" : "opt-down", m.clear && !o.few ? "opt-clear" : ""].join(" ").trim() }, text, v && !time ? unit(h) : null);
    return state.more ? h("span", { class: "opt-m" }, cell, h("span", { class: "sub", text: ratioPct(ui, m.ratio) })) : cell;
  }

  // 표 안의 단위. 좁은 창에서는 숨긴다(options.css)
  const unit = (h) => h("span", { class: "unit", text: " div" });

  function optionTable(ui, res, rows, open, onSort) {
    const { h } = ui;
    const priced = res.priced;
    const metricCol = (key, label, title) => ({ key, label, num: true, title,
      value: (o) => { const m = METRIC[key].get(o); return m ? m.diff : null; }, cell: (o) => metricCell(ui, res, o, key) });
    const cols = [
      { key: "label", label: "옵션", cls: "opt-name", value: (o) => o.label, cell: (o) => h("button", {
        type: "button", class: "opt-open", "aria-expanded": state.selected === o.id ? "true" : "false", "data-option": String(o.id),
        title: o.label, onclick: () => open(o),
      }, h("span", { class: "opt-label", text: o.label.replace(/\n/g, " / ") }), kindTag(h, o)) },
      metricCol("run_time", "판당 시간", "그 옵션이 있을 때 한 판이 얼마나 길거나 짧았는지"),
      priced ? metricCol("diff", "시간당 가치", "그 옵션이 있을 때 시간당 가치(디바인)가 얼마나 많거나 적었는지") : null,
      { key: "trust", label: "믿을 만함", cls: "opt-trust", title: "●●● 판이 충분하고 차이가 뚜렷함, ●●○ 뚜렷하지 않음, ●○○ 판이 적음",
        value: (o) => trustOf(o, priced), cell: (o) => trustDots(h, trustOf(o, priced)) },
      { key: "with_runs", label: "판 수", num: true, title: "그 옵션이 있던 판", value: (o) => o.with.runs, cell: (o) => ui.fmtInt(o.with.runs) },
    ];
    if (state.more) {
      if (priced) {
        cols.push(metricCol("run_value", "판당 가치", "판당 가치의 차이(있을 때 − 없을 때, div)와 비율"),
          { key: "interval", label: "시간당 95% 구간", num: true, title: "시간당 가치 차이의 구간(div/시간). 0을 포함하지 않으면 굵게",
            value: (o) => (o.interval ? o.interval[0] : null),
            cell: (o) => h("span", { class: o.clear ? "opt-clear" : "muted" }, fmtInterval(ui, o.interval)) });
      }
      cols.push({ key: "ranges", label: "수치 범위", title: "#에 들어간 수치의 범위(등록한 것들)", value: (o) => rangesText(o) || null,
        cell: (o) => rangesText(o) || h("span", { class: "muted", text: "-" }) },
      { key: "with_batches", label: "묶음", num: true, title: "그 옵션이 있던 묶음", value: (o) => o.with.batches, cell: (o) => ui.fmtInt(o.with.batches) });
    }
    const now = currentSort(ui, res);
    const table = ui.sortTable(TABLE, cols.filter(Boolean), rows, {
      sortKey: now.key, sortDir: now.dir, caption: "옵션별 비교", onSort,
      rowClass: (o) => ["row-pick", o.few ? "row-dim" : null, state.selected === o.id ? "is-picked" : null].filter(Boolean).join(" "),
    });
    // 줄의 다른 곳을 눌러도 열린다(끌어서 글을 고르는 중이면 그대로)
    table.addEventListener("click", (e) => {
      const tr = e.target.closest("tr.row-pick");
      if (!tr || e.target.closest("button, a")) return;
      const sel = window.getSelection ? window.getSelection() : null;
      if (sel && !sel.isCollapsed && String(sel).trim()) return;
      tr.querySelector(".opt-open").click();
    });
    return table;
  }

  // 차이와 구간을 0을 기준으로 한 가로 막대 하나로(숫자는 옆에 글자로도 있다)
  function intervalBar(ui, o, scale) {
    const { h } = ui;
    if (o.diff === null || !scale) return null;
    const pos = (v) => `${(50 + (Math.max(-scale, Math.min(scale, v)) / scale) * 50).toFixed(2)}%`;
    const bar = h("div", { class: "opt-iv", role: "img",
      "aria-label": `차이 ${fmtDiff(ui, o.diff)} div/시간` + (o.interval ? `, 구간 ${fmtInterval(ui, o.interval)}` : "") });
    bar.append(h("span", { class: "opt-iv-zero" }));
    if (o.interval) {
      const span = h("span", { class: "opt-iv-range" });
      span.style.setProperty("left", pos(o.interval[0]));
      span.style.setProperty("right", `calc(100% - ${pos(o.interval[1])})`);
      bar.append(span);
    }
    const dot = h("span", { class: "opt-iv-dot" });
    dot.style.setProperty("left", pos(o.diff));
    bar.append(dot);
    return h("figure", { class: "opt-iv-fig" },
      h("span", { class: "opt-iv-title muted small", "aria-hidden": "true", text: "시간당 가치의 차이(마름모)와 95% 구간(막대), div/시간 · 점선이 0" }), bar,
      h("figcaption", { class: "opt-iv-axis muted small" }, h("span", { text: `−${ui.fmtDiv(scale)}` }), h("span", { text: "0" }), h("span", { text: `+${ui.fmtDiv(scale)}` })));
  }

  // 상세의 한 줄: "차이 (비율) · 구간 … · 0을 포함하지 않음"
  function metricFact(ui, res, o, key) {
    const spec = METRIC[key];
    const m = spec.get(o);
    if (!m || m.diff === null || m.diff === undefined) return null;
    const fmt = (v) => spec.fmt(ui, v);
    const iv = m.interval ? `${Math.round(res.settings.level * 100)}% 구간 ${fmtInterval(ui, m.interval, fmt)}${m.clear ? " · 0을 포함하지 않음" : " · 0을 포함"}`
      : "구간: 한쪽 묶음이 2개 미만이라 계산하지 않음";
    return `${fmt(m.diff)} ${spec.unit} (${ratioPct(ui, m.ratio)}) · ${iv}`;
  }

  function optionDetail(ui, res, o, close) {
    const { h } = ui;
    const priced = res.priced;
    const n = trustOf(o, priced);
    const level = Math.round(res.settings.level * 100);
    const rowOf = (label, g) => [label, ui.fmtInt(g.runs), ui.fmtInt(g.batches), ui.fmtTime(g.seconds_per_run),
      ...(priced ? [`${ui.fmtDiv(g.divine_per_run)} div`, `${ui.fmtDiv(g.divine_per_hour)} div`] : [])];
    const heads = ["", "판", "묶음", "판당 시간", ...(priced ? ["판당 가치", "시간당 가치"] : [])];
    const table = h("table", { class: "data" }, h("caption", { class: "sr", text: "있는 판과 없는 판" }),
      h("thead", null, h("tr", null, heads.map((t, i) => h("th", { scope: "col", class: i ? "num" : null, text: t })))),
      h("tbody", null, [rowOf("있는 판", o.with), rowOf("없는 판", o.without)].map((cells) =>
        h("tr", null, cells.map((c, i) => (i ? h("td", { class: "num", text: c }) : h("th", { scope: "row", text: c })))))));
    const without = o.kind === "waystone" ? "경로석을 등록한 판 중 이 옵션이 없는 판" : "같은 리그의 판 중 이 옵션이 붙은 서판을 쓰지 않은 묶음의 판(서판 없는 묶음 포함)";
    const facts = [];
    const time = metricFact(ui, res, o, "run_time");
    if (time) facts.push(["판당 시간 차이", time]);
    if (priced) {
      const value = metricFact(ui, res, o, "run_value");
      if (value) facts.push(["판당 가치 차이", value]);
      facts.push(["시간당 가치 차이", `${fmtDiff(ui, o.diff)} div/시간` + (o.ratio !== null ? ` (${fmtRatio(o.ratio)})` : "")]);
      facts.push([`시간당 ${level}% 구간`, o.interval ? `${fmtInterval(ui, o.interval)} div/시간` + (o.clear ? " · 0을 포함하지 않음" : " · 0을 포함") : "한쪽 묶음이 2개 미만이라 계산하지 않음"]);
      facts.push(["시간당 카오스", `있을 때 ${ui.fmtChaos(o.with.chaos_per_hour)} · 없을 때 ${ui.fmtChaos(o.without.chaos_per_hour)}`]);
      facts.push(["가치 합", `있을 때 ${ui.fmtDiv(o.with.divine)} · 없을 때 ${ui.fmtDiv(o.without.divine)} div`]);
      if (o.top_excluded) {
        const t = o.top_excluded;
        facts.push(["참고: 가장 큰 판 하나씩 뺐을 때", `있을 때 ${ui.fmtDiv(t.with_divine_per_hour)} · 없을 때 ${ui.fmtDiv(t.without_divine_per_hour)} · 차이 ${fmtDiff(ui, t.diff)} div/시간`
          + ` (뺀 판 가치 ${ui.fmtDiv(t.with_run_divine)} / ${ui.fmtDiv(t.without_run_divine)} div. 통계에서 빼지는 않습니다)`]);
      }
    }
    facts.push(["맵 시간 합", `있을 때 ${ui.fmtTime(o.with.seconds)} · 없을 때 ${ui.fmtTime(o.without.seconds)}`]);
    if (rangesText(o)) facts.push(["수치 범위", `${rangesText(o)} (#에 들어간 값, 수치별로 나누지 않음)`]);
    const scale = priced ? Math.max(Math.abs(o.diff || 0), ...(o.interval ? o.interval.map(Math.abs) : [0])) * 1.1 : 0;
    return h("section", { class: "card opt-detail", "aria-label": "고른 옵션" },
      h("div", { class: "card-head" }, h("h3", { tabindex: "-1" }, o.label.replace(/\n/g, " / "), " ", kindTag(h, o)),
        h("button", { type: "button", class: "btn", onclick: close }, "닫기")),
      n === null ? null : h("p", null, "믿을 만함 ", trustDots(h, n), h("span", { class: "muted", text: ` ${TRUST[n]}` })),
      o.few ? h("p", { class: "sub", text: `있는 쪽 ${o.with.runs}판·묶음 ${o.with.batches}개, 없는 쪽 ${o.without.runs}판·묶음 ${o.without.batches}개. 기준: ${fewText(res.settings, o)}.` }) : null,
      h("div", { class: "table-wrap", tabindex: "0", role: "region", "aria-label": "있는 판과 없는 판" }, table),
      h("p", { class: "sub", text: `없는 판: ${without}.` }),
      h("details", { class: "fold", open: state.more }, h("summary", { text: "자세한 수치" }), h("div", { class: "fold-body" },
        priced ? intervalBar(ui, o, scale) : null,
        h("dl", { class: "opt-facts" }, facts.map(([k, v]) => h("div", null, h("dt", { text: k }), h("dd", { text: v })))))));
  }

  function combosBlock(ui, res) {
    const { h } = ui;
    const block = h("section", { class: "card opt-card", "aria-label": "서판 조합별 비교" },
      h("div", { class: "card-head" }, h("h3", { text: "서판 조합별 비교" }),
        h("p", { class: "sub", text: "서판 종류가 같으면 같은 조합입니다. 순서와 옵션은 보지 않습니다." })));
    if (!res.combos.length) {
      block.append(ui.emptyState("판이 있는 묶음이 없습니다.", null));
      return block;
    }
    const priced = res.priced;
    const cols = [
      { key: "label", label: "서판 조합", cls: "opt-name", value: (c) => c.label, cell: (c) => h("span", { title: c.batch_ids.map((id, i) => window.TrackerAPI.batchLabel(id, (c.batch_names || [])[i])).join(", ") }, c.label,
        c.few ? h("span", { class: "tag", text: "판이 적음" }) : null) },
      { key: "spr", label: "판당 시간", num: true, value: (c) => c.seconds_per_run, cell: (c) => ui.fmtSpan(c.seconds_per_run) },
      priced ? { key: "dph", label: "시간당 가치", num: true, value: (c) => c.divine_per_hour, cell: (c) => h("span", null, ui.fmtDiv(c.divine_per_hour), unit(h)) } : null,
      { key: "runs", label: "판 수", num: true, value: (c) => c.runs, cell: (c) => ui.fmtInt(c.runs) },
    ];
    if (state.more) {
      cols.push({ key: "batches", label: "묶음", num: true, value: (c) => c.batches, cell: (c) => ui.fmtInt(c.batches) },
        priced ? { key: "dpr", label: "판당 가치", num: true, value: (c) => c.divine_per_run, cell: (c) => `${ui.fmtDiv(c.divine_per_run)} div` } : null,
        priced ? { key: "cph", label: "시간당 카오스", num: true, value: (c) => c.chaos_per_hour, cell: (c) => ui.fmtChaos(c.chaos_per_hour) } : null,
        { key: "seconds", label: "맵 시간", num: true, value: (c) => c.seconds, cell: (c) => ui.fmtTime(c.seconds) },
        { key: "unanalyzed", label: "분석 안 된 판", num: true, title: "수치에서 뺀 판", value: (c) => c.unanalyzed_runs, cell: (c) => ui.fmtInt(c.unanalyzed_runs) });
    }
    block.append(ui.sortTable("combos", cols.filter(Boolean), res.combos, {
      sortKey: "runs", sortDir: "desc", caption: "서판 조합별 비교",
      rowClass: (c) => (c.few ? "row-dim" : null),
    }));
    return block;
  }

  // 대가별 비교(사용자 결정 2026-12-22): 판에 붙은 대가끼리 판을 모은 합계. 옵션 표에는 넣지 않는다
  function mastersBlock(ui, res) {
    const { h } = ui;
    const priced = res.priced, rows = res.by_master || [];
    const block = h("section", { class: "card opt-card", "aria-label": "대가별 비교" },
      h("div", { class: "card-head" }, h("h3", { text: "대가별 비교" }),
        h("p", { class: "sub", text: "판에 적힌 아틀라스 대가끼리 모은 판입니다. 맵 안에서 대가를 바꾸면 그 판부터 바뀐 대가로 적힙니다." })));
    if (!rows.some((g) => g.id !== null)) {
      block.append(ui.emptyState("대가가 적힌 판이 없습니다.", "게임 위 오버레이를 펼쳐 대가를 고르면 지금 맵 안인 판이나 다음에 시작하는 판부터 적힙니다. 지난 판은 [기록]에서 고칩니다."));
      return block;
    }
    const name = (g) => ui.masterName(res.masters, g.id) || "대가 모름";
    const cols = [
      { key: "name", label: "대가", cls: "opt-name", value: name, cell: (g) => h("span", null, name(g), g.few ? h("span", { class: "tag", text: "판이 적음" }) : null) },
      { key: "spr", label: "판당 시간", num: true, value: (g) => g.seconds_per_run, cell: (g) => ui.fmtSpan(g.seconds_per_run) },
      priced ? { key: "dpr", label: "판당 가치", num: true, value: (g) => g.divine_per_run, cell: (g) => h("span", null, ui.fmtDiv(g.divine_per_run), unit(h)) } : null,
      priced ? { key: "dph", label: "시간당 가치", num: true, value: (g) => g.divine_per_hour, cell: (g) => h("span", null, ui.fmtDiv(g.divine_per_hour), unit(h)) } : null,
      { key: "runs", label: "판 수", num: true, value: (g) => g.runs, cell: (g) => ui.fmtInt(g.runs) },
    ];
    block.append(ui.sortTable("masters", cols.filter(Boolean), rows, {
      sortKey: "runs", sortDir: "desc", caption: "대가별 비교", rowClass: (g) => (g.few ? "row-dim" : null),
    }));
    return block;
  }

  window.TrackerViews = window.TrackerViews || {};
  window.TrackerViews.options = { label: "옵션 비교", render, highlights };
})();
