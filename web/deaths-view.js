/* 사망한 판([사망], #/deaths/<리그>). 사용자 결정 2026-12-25.
 *
 * 죽어서 끝난 판의 목록(경로석 옵션이 한눈에 보이게)과, 경로석 옵션마다 들어간 판 수·사망한 판 수·사망률.
 * 계산은 tracker/deaths_report.py. 캡처하지 않아 통계에서 뺀 판도 여기에는 나온다.
 * 고치기(사망 표시 지우기, 판 삭제)는 편집 서버로 열었을 때만이고 edit.js의 것을 쓴다(TrackerEdit.deathActions).
 * 화면에 넣는 글자는 모두 textContent로 넣는다(경로석 옵션은 사용자가 복사한 글이다).
 */
(function () {
  "use strict";

  const PAGE = 30;        // 목록을 처음 보일 때의 줄 수

  // 묶음과 옵션 비교에 아직 들지 않는 판의 표시(판 표의 말과 같게)
  const STATE = {
    skipped: ["캡처 없음", "캡처가 없어 묶음과 옵션 비교에는 들지 않는 판"],
    pending: ["캡처 전", "끝났지만 아직 캡처하지 않은 판"],
    unanalyzed: ["분석 전", "아직 분석하지 않은 캡처가 있어 묶음과 옵션 비교에 들지 않는 판. 분석하면 들어갑니다"],
  };

  const ranges = (o) => (o.ranges || []).map(([lo, hi]) => (lo === hi ? `${lo}` : `${lo}–${hi}`)).join(", ");

  async function render(ctx) {
    const { h, fmt, parts } = ctx;
    const res = await ctx.api.deaths(ctx.league);
    if (!ctx.alive()) return;
    ctx.showLeague(res.league);
    window.TrackerAPI.title(`사망 · ${ctx.leagueLabel(res.league)}`);
    const pct = (c) => (c.rate === null ? "-" : `${Math.round(c.rate * 100)}%`);
    const fewTag = (c) => (c.few ? h("span", { class: "tag warn", title: `판이 ${res.min_runs}개보다 적어 우연일 수 있습니다`, text: "판 적음" }) : null);

    const edit = window.TrackerEdit;
    const actions = ctx.api.editing && edit && edit.alive() ? (d) => edit.deathActions(d, ctx.editCtx()) : null;

    const row = (d) => {
      const w = d.waystone_info;
      const short = w ? [w.tier !== null && w.tier !== undefined ? `${w.tier}등급` : null, w.rarity].filter(Boolean).join(" ") : null;
      const master = d.master ? parts.masterName(res.masters, d.master) : null;
      return h("li", { class: "death", "data-run": String(d.id) },
        h("div", { class: "death-head" },
          h("a", { class: "link", href: `#/run/${d.id}` }, h("b", { text: d.area_name || d.area })),
          h("span", { class: "muted small num", text: [fmt.short(d.ended_at || d.started_at), `맵 안 ${fmt.span(d.seconds)}`].join(" · ") }),
          STATE[d.state] ? h("span", { class: "tag", title: STATE[d.state][1], text: STATE[d.state][0] }) : null,
          d.old ? h("span", { class: "tag", title: "사망을 기록하기 전의 판이라 사망률에는 넣지 않습니다", text: "이 기능 전의 판" }) : null,
          actions && !d.batch_open ? h("span", { class: "death-actions" }, actions(d)) : null),
        h("p", { class: "muted small", text: [`${window.TrackerAPI.batchLabel(d.batch_id, d.batch_name)}의 판 ${d.number}`,
          d.tablets.length ? `서판: ${d.tablets.join(" + ")}` : "서판 없음", master ? `대가 ${master}` : null].filter(Boolean).join(" · ") }),
        w ? h("div", { class: "death-stone" }, h("p", null, h("b", { text: `경로석 ${short || ""}`.trim() }),
          (w.summary || []).length ? h("span", { class: "muted small", text: ` · ${w.summary.map(([k, v]) => `${k} ${v}`).join(" · ")}` }) : null),
        w.mods.length ? h("ul", { class: "mods" }, w.mods.map((m) => h("li", { text: m.replace(/\n/g, " / ") }))) : h("p", { class: "muted small", text: "옵션 없음" }))
          : h("p", { class: "muted small", text: "경로석 모름(등록하지 않은 판)" }));
    };

    const title = h("div", { class: "view-head" }, h("h2", { tabindex: "-1", text: "사망" }));
    const old = res.old_runs ? h("p", { class: "muted small", text: `사망률에는 이 기능이 들어온 뒤의 판만 넣습니다. 그 전의 판 ${fmt.int(res.old_runs)}개는 뺐습니다(그때는 죽은 판을 기록에서 지웠습니다).` }) : null;
    const party = h("p", { class: "notice warn" }, h("strong", { text: "주의. " }),
      "게임이 적은 사망 줄로 판단하므로 파티원의 죽음이 내 죽음으로 세어질 수 있습니다. 틀린 판은 사망 표시를 지우세요.");
    if (!res.all.runs && !res.deaths.length) {
      ctx.main.replaceChildren(...[title, parts.emptyState("아직 기록이 없습니다.", "이제부터 끝난 판에서 사망한 판과 그 경로석 옵션이 여기에 모입니다."), old].filter(Boolean));
      return;
    }
    const line = (label, c) => h("li", null, h("b", { text: label }), h("span", { class: "num", text: ` ${fmt.int(c.runs)}판 중 ${fmt.int(c.died)}판 사망 (${pct(c)})${c.revived ? ` · 죽었다 살아 나옴 ${fmt.int(c.revived)}판` : ""} ` }), fewTag(c));
    const totals = h("ul", { class: "death-totals" }, line("모두", res.all), line("경로석 등록", res.waystone), line("경로석 모름", res.no_waystone));

    const cols = [
      { key: "label", label: "경로석 옵션", cls: "opt-name", value: (o) => o.label, cell: (o) => h("span", null, o.label.replace(/\n/g, " / "), " ", fewTag(o)) },
      { key: "runs", label: "들어간 판", num: true, title: "그 옵션이 붙은 경로석으로 들어간 판(살아 나온 판과 사망한 판)", value: (o) => o.runs, cell: (o) => fmt.int(o.runs) },
      { key: "died", label: "사망", num: true, title: "그 가운데 죽어서 끝난 판. 사망률은 이것만 셉니다", value: (o) => o.died, cell: (o) => fmt.int(o.died) },
      { key: "revived", label: "죽었다 살아 나옴", num: true, title: "죽었지만 부활하거나 같은 맵에 다시 들어가 살아서 끝낸 판. 사망률에는 넣지 않습니다", value: (o) => o.revived, cell: (o) => fmt.int(o.revived) },
      { key: "rate", label: "사망률", num: true, title: "판이 적은 옵션은 뒤로 보냅니다", value: (o) => (o.few ? o.rate - 2 : o.rate), cell: (o) => pct(o) },
      { key: "ranges", label: "수치 범위", title: "#에 들어간 수치의 범위", value: (o) => ranges(o) || null, cell: (o) => ranges(o) || "-" },
    ];
    const table = res.options.length ? parts.sortTable("deaths-options", cols, res.options, { sortKey: "rate", sortDir: "desc", caption: "경로석 옵션별 사망률", rowClass: (o) => (o.few ? "row-dim" : "") })
      : h("p", { class: "muted", text: "등록한 경로석에서 읽은 옵션이 없습니다." });

    const list = h("ol", { class: "deaths" }, res.deaths.slice(0, PAGE).map(row));
    const more = res.deaths.length > PAGE ? h("button", { type: "button", class: "link-btn", text: `나머지 ${fmt.int(res.deaths.length - PAGE)}판도 보기` }) : null;
    if (more) more.addEventListener("click", () => { more.remove(); list.append(...res.deaths.slice(PAGE).map(row)); });
    const block = (label, sub, ...kids) => h("section", { class: "block", "aria-label": label }, h("div", { class: "block-head" }, h("h3", { text: label }), sub ? h("p", { class: "muted small", text: sub }) : null), ...kids);

    ctx.main.replaceChildren(...[title, party, totals, old,
      block("경로석 옵션별 사망률", "사망률은 죽어서 끝난 판만 셉니다. 여러 옵션이 함께 붙으므로, 사망이 꼭 그 옵션 때문이라고 할 수는 없습니다.", table),
      block("사망한 판", `${fmt.int(res.deaths.length)}판`, res.deaths.length ? list : h("p", { class: "muted", text: "사망한 판이 없습니다." }), more)].filter(Boolean));
  }

  window.TrackerViews = window.TrackerViews || {};
  window.TrackerViews.deaths = { label: "사망", render };
})();
