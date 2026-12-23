/* 글자 모양(#/glyphs): 칸의 개수 숫자와 등급 표시를 읽을 기준 모양을 이 PC의 캡처로 만든다.
 * 사용자 결정 2026-12-09, 2026-12-11.
 *
 * 흐름(편집 서버로 열었을 때만, api.editing):
 * 1. 이미 찍어 둔 보상 캡처에서 개수 자리(왼쪽 위)나 등급 표시 자리(오른쪽 아래)에 글자가 있어 보이는 칸을 서버가 찾는다
 *    (tracker/marks_learn.py scan). 화면을 새로 캡처하지 않는다.
 * 2. 사용자가 칸마다 보이는 숫자(와 등급 표시)를 적는다. 0~9를 모두 한 번 이상 볼 때까지 "아직 못 본 숫자"를 알린다.
 *    답을 적으면 아직 답이 없는 칸들을 다시 줄 세운다: 아직 이름이 붙지 않은 모양이 든 칸이 앞으로.
 * 3. [만들기]: 서버가 만들고, 답한 칸을 새 모양으로 다시 읽어 견준다. 틀리게 읽은 칸이나 견본 문제가 있으면 저장하지 않는다.
 *    저장하면 다른 칸을 읽은 결과를 보여 준다(눈으로 확인). 미뤄 둔 캡처는 [통계]를 다시 열면 분석한다.
 * 화면에 넣는 글자는 모두 textContent로 넣는다.
 */
(function () {
  "use strict";

  const ZOOM = 3;               // 글자 자리를 키워 보이는 배율
  const DIGITS = "0123456789";

  // short: 지난 [만들기]에서 견본을 쓰지 못해 빠진 숫자, unusable: 그때 글자를 가르지 못한 칸(모양 이름 붙이기에서 뺀다)
  const state = { answers: new Map(), result: null, cell: null, short: new Set(), unusable: new Set() };
  const key = (c) => `${c.capture_id}|${c.row}|${c.col}`;

  async function render(ctx) {
    const { h } = ctx;
    const editing = ctx.api.editing && window.TrackerEdit && window.TrackerEdit.alive() ? ctx.api.editing : null;
    document.title = "글자 모양 익히기 · 맵 런 통계";
    const head = h("div", { class: "view-head" }, ctx.todoLink(), h("h2", { tabindex: "-1", text: "글자 모양 익히기" }));
    const intro = h("div", { class: "notice" },
      h("p", { text: "보상 칸 왼쪽 위의 개수(숫자)와 오른쪽 아래의 등급 표시(II, XVII 등)를 읽으려면 이 PC의 화면에서 본 글자 모양이 필요합니다. "
        + "이미 찍어 둔 보상 캡처의 칸에 보이는 숫자를 적어 주면 그 칸에서 글자 모양을 만듭니다. 화면을 새로 캡처하지 않습니다." }),
      h("p", { class: "muted small", text: "해상도를 바꿔 칸 크기가 달라지면 다시 만들어야 합니다. 만든 모양은 이 PC의 데이터 폴더에만 저장됩니다." }));
    const status = await ctx.api.marks();
    if (!ctx.alive()) return;
    const parts = [head, intro, statusBlock(ctx, status)];
    if (!editing) {
      parts.push(h("p", { class: "notice warn", text: ctx.api.mode === "http"
        ? "편집 서버가 응답하지 않아 만들 수 없습니다. 오버레이의 [통계]로 다시 여세요."
        : "글자 모양은 오버레이의 [통계]로 연 편집 화면(이 PC 안의 편집 서버)에서 만듭니다." }));
      ctx.main.replaceChildren(...parts);
      return;
    }
    parts.push(...withoutBlocks(ctx, editing, status));
    const loading = h("p", { class: "muted", role: "status", text: "캡처에서 글자가 있어 보이는 칸을 찾는 중… (캡처 수에 따라 몇 초)" });
    ctx.main.replaceChildren(...parts, loading);
    // 받은 뒤에는 본문 전체를 다시 넣는다. app.js route의 "불러오는 중…"(slow)은 본문이 이미 바뀌었으면 덮지 않는다
    let res;
    try {
      res = await editing.marksCells(state.cell || undefined);
    } catch (err) {
      if (!ctx.alive()) return;
      ctx.main.replaceChildren(...parts, h("p", { class: "notice crit", text: err.message }));
      return;
    }
    if (!ctx.alive()) return;
    if (state.cell !== res.cell) {
      state.cell = res.cell;
      state.answers = new Map();
      state.result = null;
      for (const a of res.answers || []) state.answers.set(key(a), { count: a.count || "", mark: a.mark || "" });
    }
    ctx.main.replaceChildren(...parts, workArea(ctx, editing, res));
  }

  // ---- 상태

  function sourceText(c) {
    if (c.source === "data") return `이 PC에서 만듦${c.made_at ? ` (${c.made_at})` : ""}`;
    if (c.source === "program") return "프로그램에 든 것";
    return "없음";
  }

  function statusBlock(ctx, status) {
    const { h } = ctx;
    const block = h("section", { class: "block", "aria-label": "글자 모양 상태" },
      h("div", { class: "block-head" }, h("h3", { text: "칸 크기별 상태" })));
    if (!status || !status.cells || !status.cells.length) {
      block.append(h("p", { class: "muted small", text: "상태를 알 수 없습니다(통계를 다시 열면 보입니다)." }));
      return block;
    }
    const head = h("tr", null, ["칸 크기", "글자 모양", "캡처", "모양이 없어 분석을 미룬 캡처"].map((t, i) =>
      h("th", { scope: "col", class: i === 0 || i === 1 ? null : "num", text: t })));
    const rows = status.cells.map((c) => h("tr", null,
      h("td", { text: `${c.cell}px${c.setting ? " (지금 설정)" : ""}` }),
      h("td", null, c.source ? sourceText(c) : h("span", { class: "tag warn", text: c.without ? "없음 · 모양 없이 분석" : "없음" })),
      h("td", { class: "num", text: ctx.fmt.int(c.captures) }),
      h("td", { class: "num", text: c.source ? "-" : c.without ? `0 (다음 통계에서 ${ctx.fmt.int(c.waiting)}장 분석)` : ctx.fmt.int(c.waiting) })));
    block.append(h("div", { class: "table-wrap" }, h("table", { class: "data" },
      h("caption", { class: "sr", text: "칸 크기별 글자 모양" }), h("thead", null, head), h("tbody", null, rows))));
    return block;
  }

  // ---- 모양 없이 분석 (사용자 결정 2026-12-11: 미루되, 원하면 개수 모름으로 분석)

  const WITHOUT_WHAT = "아이템 종류는 아이콘으로 알아보고, 개수와 등급 표시(II, III 등)는 '모름'으로 남습니다. "
    + "개수는 [정리할 것]의 '알아보지 못한 칸'에서 직접 적을 수 있습니다. 등급으로만 갈리는 아이템(상위·완벽한 오브 등)은 아이템도 '모름'이 됩니다.";
  // 통계 규칙(report.collect, webdata): 분석이 끝난 판의 맵 시간은 합계에 들고, 개수를 모르는 칸은 가치에서 빠진다
  const WITHOUT_VALUE = "주의: 개수를 적기 전까지 이 판들은 맵 시간만 들어가고 가치는 0으로 계산되어, 묶음의 시간당 가치와 옵션 비교가 실제보다 낮게 나옵니다"
    + "(미루는 동안은 '아직 분석 안 된 판'으로 통계에서 빠집니다).";
  const WITHOUT_VALUE_SHORT = "개수를 적기 전까지 이 판들의 가치는 0으로 계산되어 시간당 가치가 실제보다 낮게 나옵니다.";
  const WITHOUT_WHEN = "분석은 다음에 통계를 열 때(오버레이의 [통계]) 합니다. 이 칸 크기로 뒤에 찍는 캡처도, 글자 모양을 만들 때까지 같은 방식으로 분석합니다.";
  const WITHOUT_AFTER = "나중에 글자 모양을 만들면 이 설정은 꺼지고, 그 뒤의 캡처부터 개수를 읽습니다. 이미 모양 없이 분석된 캡처는 저절로 다시 읽히지 않습니다"
    + "(다시 읽는 길은 명령 창의 stats --reanalyze뿐입니다: 모든 캡처를 다시 분석하고, 손으로 고친 보상 줄은 그대로 둡니다).";

  // 글자 모양이 없고 캡처가 있는 칸 크기마다: [모양 없이 분석] 또는 (고른 뒤) [다시 미루기]
  function withoutBlocks(ctx, editing, status) {
    const { h } = ctx;
    if (!status || !status.cells) return [];
    return status.cells.filter((c) => !c.source && c.captures).map((c) => {
      const box = h("section", { class: "block glyph-without", "aria-label": `칸 ${c.cell}px 모양 없이 분석` });
      const msg = h("p", { class: "small", role: "status" });
      const btn = h("button", { type: "button", class: "btn btn-small" });
      if (c.without) {
        box.append(h("div", { class: "block-head" }, h("h3", { text: `칸 ${c.cell}px: 글자 모양 없이 분석하는 중` })),
          h("p", { class: "small", text: `${WITHOUT_WHAT} ${c.waiting ? `분석을 기다리는 캡처 ${ctx.fmt.int(c.waiting)}장은 다음에 통계를 열 때 분석합니다. ` : ""}`
            + "글자 모양을 만들면 이 설정은 저절로 꺼집니다." }),
          h("p", { class: "small tip-warn", text: WITHOUT_VALUE_SHORT }),
          h("p", { class: "muted small", text: WITHOUT_AFTER }), h("div", { class: "toolbar glyph-bar" }, btn, msg));
        btn.textContent = "다시 미루기";
        btn.title = "이 칸 크기의 새 캡처를 글자 모양을 만들 때까지 다시 미룹니다(이미 분석된 것은 그대로)";
      } else {
        box.append(h("div", { class: "block-head" }, h("h3", { text: `칸 ${c.cell}px: 글자 모양 없이 분석하기(선택)` })),
          h("p", { class: "small", text: `글자 모양을 만들기 어렵다면(다른 해상도 등) 미룬 캡처 ${ctx.fmt.int(c.waiting)}장을 글자 모양 없이 분석할 수 있습니다. ${WITHOUT_WHAT}` }),
          h("p", { class: "small tip-warn", text: WITHOUT_VALUE }),
          h("p", { class: "muted small", text: `${WITHOUT_WHEN} ${WITHOUT_AFTER}` }), h("div", { class: "toolbar glyph-bar" }, btn, msg));
        btn.textContent = "모양 없이 분석";
      }
      btn.addEventListener("click", async () => {
        const on = !c.without;
        if (on && !window.confirm(`칸 ${c.cell}px의 캡처를 글자 모양 없이 분석할까요?\n\n${WITHOUT_WHAT}\n\n${WITHOUT_VALUE}\n\n${WITHOUT_WHEN}\n\n${WITHOUT_AFTER}`)) return;
        btn.disabled = true;
        msg.textContent = "저장하는 중…";
        try {
          await editing.marksWithout(c.cell, on);
        } catch (err) {
          btn.disabled = false;
          msg.textContent = err.message;
          return;
        }
        if (window.TrackerEdit) {
          window.TrackerEdit.notify(on ? `칸 ${c.cell}px은 글자 모양 없이 분석합니다. 다음에 통계를 열 때 분석합니다.`
            : `칸 ${c.cell}px의 새 캡처는 글자 모양을 만들 때까지 다시 미룹니다.`, null);
        }
        if (ctx.forget) ctx.forget();
        render(ctx);
      });
      return box;
    });
  }

  // ---- 답하기

  // 답에서 모양 번호에 글자를 붙인다(조각 수와 답의 글자 수가 같은 칸만). 아직 이름이 없는 모양이 든 칸을 앞으로
  function labels(cells) {
    const named = new Map();
    for (const c of cells) {
      const a = state.answers.get(key(c));
      if (!a || state.unusable.has(key(c))) continue;
      for (const line of ["count", "mark"]) {
        const text = (a[line] || "").toUpperCase();
        if (c[line] && text && c[line].shapes.length === text.length) {
          c[line].shapes.forEach((s, i) => named.set(`${line}:${s}`, text[i]));
        }
      }
    }
    return named;
  }

  function score(c, named) {
    let n = 0;
    for (const line of ["count", "mark"]) {
      if (!c[line] || c[line].units > (line === "count" ? 4 : 5)) continue;
      const fresh = new Set(c[line].shapes.filter((s) => !named.has(`${line}:${s}`)));
      n += fresh.size * (line === "count" ? 1 : 0.4);
    }
    return n;
  }

  const answered = (c) => { const a = state.answers.get(key(c)); return !!(a && (a.count || a.mark)); };

  // need: 숫자마다 몇 칸에서 봐야 하는지(확인하지 못한 칸 크기는 2. 서버가 답한 칸을 둘로 나눠 서로 읽어 보므로)
  function seen(need = 1) {
    const times = new Map(), roman = new Set();
    for (const a of state.answers.values()) {
      for (const ch of new Set(a.count || "")) times.set(ch, (times.get(ch) || 0) + 1);
      for (const ch of (a.mark || "").toUpperCase()) roman.add(ch);
    }
    return { digits: new Set([...times].filter(([, n]) => n >= need).map(([ch]) => ch)), roman };
  }

  function workArea(ctx, editing, res) {
    const { h } = ctx;
    const wrap = h("div", { class: "glyph-work" });
    if (res.cell === null || res.cell === undefined) {
      wrap.append(ctx.parts.emptyState("보상 캡처가 아직 없습니다.",
        "맵을 몇 판 돌고 보상을 캡처(F3이나 오버레이의 [캡처])한 뒤 다시 여세요. 숫자가 찍힌 아이템(화폐 등)이 여러 칸에 있으면 좋습니다."));
      return wrap;
    }
    const cells = res.cells.slice();
    const sub = `칸 ${res.cell}px · 최근 캡처 ${ctx.fmt.int(res.scanned)}장에서 글자가 있어 보이는 칸 ${ctx.fmt.int(cells.length)}개`
      + (res.unreadable ? ` · 읽지 못한 캡처 ${res.unreadable}장` : "");
    const progress = h("p", { class: "glyph-progress", role: "status", "aria-live": "polite" });
    const makeBtn = h("button", { type: "button", class: "btn", text: "만들기" });
    const resultSlot = h("div", { class: "glyph-result" });
    const list = h("ol", { class: "glyph-cells" });
    // 카드의 폭: 그림 셋(칸, 개수 자리, 등급 표시 자리)이 한 줄에 들어가게. 그림은 칸 크기에 따라 커진다
    const wide = (a) => (a ? (a[2] - a[0]) * ZOOM : 0);
    list.style.setProperty("--pics", `${res.cell * 2 + wide(res.areas.count) + wide(res.areas.mark) + PICS_EXTRA}px`);
    const cards = new Map();

    const update = () => {
      const s = seen(res.strict ? 2 : 1);
      const missing = [...DIGITS].filter((d) => !s.digits.has(d));
      const short = [...state.short].filter((d) => s.digits.has(d));
      const roman = ["I", "V", "X"].filter((r) => !s.roman.has(r));
      const n = [...state.answers.values()].filter((a) => a.count || a.mark).length;
      progress.textContent = (missing.length ? (res.strict
        ? `이 칸 크기(${res.cell}px)는 확인하지 못한 크기라 숫자마다 두 칸 이상에 적어야 합니다. 두 칸에서 아직 못 본 숫자: ${missing.join(", ")}`
        : `아직 못 본 숫자: ${missing.join(", ")}`)
        : short.length ? `숫자 ${short.join(", ")}은(는) 적은 칸에서 글자를 가르지 못했습니다. 그 숫자가 든 다른 칸에도 적고 다시 [만들기]`
          : "숫자 0~9를 모두 봤습니다. [만들기]를 누르세요.")
        + ` · 답한 칸 ${n}개`
        + (roman.length === 3 ? " · 등급 표시(선택): 아직 없음" : roman.length ? ` · 등급 표시(선택): ${roman.join(", ")} 아직` : " · 등급 표시 I, V, X 모두 봄");
      progress.classList.toggle("is-done", !missing.length && !short.length);
      makeBtn.disabled = missing.length > 0;
      makeBtn.title = missing.length ? `숫자 ${missing.join(", ")}이(가) 든 칸에도 답해 주세요` : "";
    };

    // 답이 없는 칸들을 다시 줄 세운다. from 뒤의 것만(사용자가 보고 있는 위쪽 칸은 움직이지 않게)
    const reorder = (from) => {
      const named = labels(cells);
      const nodes = [...list.children];
      const start = from ? nodes.indexOf(from) + 1 : 0;
      const tail = nodes.slice(start);
      const done = tail.filter((li) => answered(li.cell));
      const rest = tail.filter((li) => !answered(li.cell)).sort((a, b) => score(b.cell, named) - score(a.cell, named));
      for (const li of [...done, ...rest]) list.append(li);
    };

    for (const c of cells) {
      const li = card(ctx, res, c, () => { update(); });
      li.cell = c;
      cards.set(key(c), li);
      list.append(li);
    }
    // 처음: 이미 답한 칸(다시 만들 때 채운 것)을 앞에, 나머지는 새 모양이 많은 순
    {
      const named = labels(cells);
      const nodes = [...list.children];
      nodes.sort((a, b) => (answered(b.cell) - answered(a.cell)) || (score(b.cell, named) - score(a.cell, named)));
      for (const li of nodes) list.append(li);
    }
    list.addEventListener("change", (e) => {
      const li = e.target.closest("li");
      if (li) reorder(li);
    });
    list.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || !e.target.matches("input")) return;
      e.preventDefault();
      const li = e.target.closest("li");
      e.target.dispatchEvent(new Event("change", { bubbles: true }));
      const next = li && li.nextElementSibling;
      const input = next && next.querySelector("input");
      if (input) input.focus();
    });

    makeBtn.addEventListener("click", async () => {
      makeBtn.disabled = true;
      resultSlot.replaceChildren(h("p", { class: "muted", role: "status", text: "만드는 중… 답한 칸과 다른 칸을 새 모양으로 읽어 봅니다(몇 초)." }));
      const answers = cells.filter(answered).map((c) => {
        const a = state.answers.get(key(c));
        return { capture_id: c.capture_id, row: c.row, col: c.col, count: a.count || null, mark: (a.mark || "").toUpperCase() || null };
      });
      try {
        const out = await editing.marksMake(res.cell, answers);
        state.result = out;
        state.short = new Set(out.missing.count);
        state.unusable = new Set(out.unusable.map(key));
        reorder(null);
        resultSlot.replaceChildren(resultView(ctx, res, out, cards));
        if (out.saved) {     // 위의 상태 표와 '모양 없이 분석' 상자를 새로(다시 그리면 답한 칸이 흐트러지므로 그것만).
          // 다른 화면의 안내 줄도 다시 받게
          if (ctx.forget) ctx.forget();
          const fresh = await ctx.api.marks().catch(() => null);
          const old = ctx.main.querySelector('[aria-label="글자 모양 상태"]');
          if (fresh && old && ctx.alive()) {
            old.replaceWith(statusBlock(ctx, fresh));
            // 모양을 저장한 칸 크기의 [모양 없이 분석] 상자는 이제 없어야 한다(withoutBlocks는 모양이 없는 칸 크기만 그린다)
            const boxes = [...ctx.main.querySelectorAll(".glyph-without")];
            const next = withoutBlocks(ctx, editing, fresh);
            if (boxes.length) boxes[0].before(...next);
            boxes.forEach((b) => b.remove());
          }
        }
        if (out.saved && window.TrackerEdit) window.TrackerEdit.notify(`칸 ${res.cell}px 글자 모양을 저장했습니다.`, null);
      } catch (err) {
        resultSlot.replaceChildren(h("p", { class: "notice crit", text: err.message }));
      } finally {
        update();
      }
      resultSlot.scrollIntoView({ block: "nearest" });
    });

    const bar = h("div", { class: "actions glyph-bar" }, makeBtn);
    if (res.source === "data") {
      const del = h("button", { type: "button", class: "btn btn-danger btn-small", text: "이 PC에서 만든 글자 모양 지우기" });
      del.addEventListener("click", async () => {
        if (!window.confirm(`칸 ${res.cell}px 글자 모양을 지웁니다. 지운 뒤 새로 분석하는 캡처는 다시 만들 때까지 분석을 미룹니다.`)) return;
        try {
          const out = await editing.marksDelete(res.cell);
          if (window.TrackerEdit) window.TrackerEdit.notify(out.message, null);
          if (ctx.forget) ctx.forget();
          state.cell = null;
          await render(ctx);
        } catch (err) {
          resultSlot.replaceChildren(h("p", { class: "notice crit", text: err.message }));
        }
      });
      bar.append(del);
    }

    if (!cells.length) {
      wrap.append(ctx.parts.emptyState("글자가 있어 보이는 칸을 찾지 못했습니다.",
        "숫자가 찍힌 아이템(화폐 등)이 있는 보상을 캡처한 뒤 다시 여세요. 보상을 읽을 칸이 맞게 정해졌는지도 설정에서 확인하세요."));
      return wrap;
    }
    wrap.append(
      h("section", { class: "block", "aria-label": "칸에 보이는 글자 적기" },
        h("div", { class: "block-head" }, h("h3", { text: "칸에 보이는 글자 적기" }), h("p", { class: "muted small", text: sub })),
        h("p", { class: "small", text: "칸마다 왼쪽 위의 숫자를 그대로 적으세요(예: 34). 오른쪽 아래에 II, XVII 같은 표시가 보이면 그것도 적으면 좋습니다(선택). "
          + "글자가 아니거나 잘 안 보이면 비워 두세요. Enter를 누르면 다음 칸으로 갑니다. 아직 못 본 숫자가 있을 법한 칸이 앞에 옵니다." }),
        progress, bar, resultSlot, list));
    update();
    return wrap;
  }

  const PICS_EXTRA = 44;      // 그림의 테두리(2px씩 셋), 사이(8px씩 둘), 카드의 여백과 테두리(18px)와 남는 자리

  // 칸 하나: 칸 전체(작게)와 글자 자리(크게), 답 칸
  function card(ctx, res, c, onInput) {
    const { h } = ctx;
    const cap = res.captures[String(c.capture_id)];
    const a = state.answers.get(key(c)) || { count: "", mark: "" };
    const where = `${c.row + 1}행 ${c.col + 1}열`;
    const li = h("li", { class: "glyph-card" });
    const pics = h("div", { class: "glyph-pics" }, crop(h, cap, c, [0, 0, res.cell, res.cell], 2, res.cell));
    const inputs = h("div", { class: "glyph-inputs" });
    const field = (line, label, placeholder, pattern) => {
      const id = `g-${line}-${key(c).replace(/\|/g, "-")}`;
      const input = h("input", { id, type: "text", inputmode: line === "count" ? "numeric" : "text", autocomplete: "off", spellcheck: "false",
        class: "glyph-input", maxlength: line === "count" ? "4" : "5", placeholder, pattern, "aria-label": `${where} 칸의 ${label}` });
      input.value = a[line] || "";
      input.addEventListener("input", () => {
        const cur = state.answers.get(key(c)) || { count: "", mark: "" };
        cur[line] = input.value.trim();
        state.answers.set(key(c), cur);
        li.classList.toggle("is-answered", answered(c));
        onInput();
      });
      return h("label", { class: "glyph-field", for: id }, h("span", { class: "small muted", text: label }), input);
    };
    if (c.count) {
      pics.append(crop(h, cap, c, res.areas.count, ZOOM, res.cell, "개수 자리"));
      inputs.append(field("count", "개수", "숫자", "[0-9]*"));
    }
    if (c.mark) {
      pics.append(crop(h, cap, c, res.areas.mark, ZOOM, res.cell, "등급 표시 자리"));
      inputs.append(field("mark", "등급 표시", "예: II", "[IVXivx]*"));
    }
    li.append(pics, inputs, h("span", { class: "muted small", text: `캡처 #${c.capture_id} · ${where}` }));
    li.classList.toggle("is-answered", answered(c));
    return li;
  }

  // 캡처 이미지에서 칸의 일부(area: 칸 기준 [x0, y0, x1, y1])를 zoom배로 보인다(브라우저가 이미지를 키워 그릴 뿐)
  function crop(h, cap, c, area, zoom, cellSize, label) {
    const box = h("span", { class: "glyph-crop", "aria-hidden": label ? null : "true", role: label ? "img" : null, "aria-label": label || null });
    const [x0, y0, x1, y1] = area;
    box.style.setProperty("width", `${(x1 - x0) * zoom}px`);
    box.style.setProperty("height", `${(y1 - y0) * zoom}px`);
    if (!cap) {
      box.classList.add("is-missing");
      box.textContent = "그림 없음";
      return box;
    }
    const g = cap.grid;
    const cx = Math.round(g.x + c.col * g.pitch), cy = Math.round(g.y + c.row * g.pitch);
    const img = h("img", { src: cap.image_url, alt: "", loading: "lazy", decoding: "async",
      width: String(cap.width * zoom), height: String(cap.height * zoom) });
    img.style.setProperty("left", `${-(cx + x0) * zoom}px`);
    img.style.setProperty("top", `${-(cy + y0) * zoom}px`);
    img.addEventListener("error", () => { box.replaceChildren(); box.classList.add("is-missing"); box.textContent = "그림 없음"; });
    box.append(img);
    return box;
  }

  // ---- 만든 결과

  function resultView(ctx, res, out, cards) {
    const { h } = ctx;
    const box = h("div", { class: "glyph-result-body" });
    const n = out.answered;
    const line = `답한 칸을 새 모양으로 다시 읽으니 ${ctx.fmt.int(n.same + n.unknown + n.wrong)}칸 중 ${ctx.fmt.int(n.same)}칸이 답과 같았고, `
      + `${ctx.fmt.int(n.unknown)}칸은 모름, ${ctx.fmt.int(n.wrong)}칸은 다르게 읽었습니다(${out.seconds}초).`;
    if (out.saved) {
      box.append(h("p", { class: "notice" }, h("strong", { text: "저장했습니다. " }), line,
        out.waiting ? ` 분석을 기다리는 캡처 ${ctx.fmt.int(out.waiting)}장은 오버레이의 [통계]를 다시 누르면 분석합니다.` : "",
        out.without_off ? " 이 칸 크기의 '모양 없이 분석' 설정은 껐습니다(이미 모양 없이 분석된 캡처는 그대로입니다)." : ""));
    } else {
      const why = [];
      if (out.missing.count.length) why.push(`숫자 ${out.missing.count.join(", ")}의 견본이 없습니다(그 숫자를 적은 칸을 쓰지 못했을 수 있습니다. 아래 '쓰지 못한 칸')`);
      for (const p of out.problems) {
        if (p.why === "conflict") why.push(`'${p.letters}'를 적은 칸들의 글자 모양이 서로 많이 다릅니다. '${p.letters}'를 적은 칸의 답을 확인하세요`);
        else why.push(`'${p.letters[0]}'와 '${p.letters[1]}'의 모양이 거의 같습니다. 둘 중 하나를 적은 칸의 답을 확인하세요`);
      }
      if (n.wrong) why.push(`답한 칸 ${n.wrong}개를 답과 다르게 읽었습니다(아래 목록)`);
      if (out.crossed && out.crossed.short && !out.crossed.wrong) {
        why.push(`칸 ${res.cell}px는 아직 실제 화면으로 확인하지 못한 크기라 더 엄하게 봅니다. 답한 칸을 둘로 나눈 어느 쪽에도 0~9가 다 있어야 합니다. `
          + "숫자마다 두 칸 이상에 적고 다시 [만들기]를 누르세요(캡처가 모자라면 보상을 몇 번 더 캡처한 뒤)");
      }
      if (out.crossed && out.crossed.wrong) {
        why.push(`답한 칸의 절반으로 만든 모양이 나머지 절반 중 ${out.crossed.wrong}칸을 답과 다르게 읽었습니다(아래 목록). `
          + "같은 글자가 칸마다 다르게 보여 이 모양을 믿기 어렵습니다. 그 칸의 답을 확인하고, 더 많은 칸에 적어 다시 만들어 보세요");
      }
      box.append(h("div", { class: "notice warn" }, h("p", null, h("strong", { text: "저장하지 않았습니다. " }), line),
        h("ul", null, why.map((w) => h("li", { text: w })))));
    }
    const wrong = n.cells.filter((x) => x.result !== "same")
      .concat(out.crossed ? out.crossed.cells.map((x) => ({ ...x, crossed: true })) : []);
    if (wrong.length) {
      box.append(h("h4", { text: "다시 읽어 답과 같지 않은 칸" }),
        h("ul", { class: "glyph-list small" }, wrong.map((x) => h("li", null,
          linkTo(h, cards, x, `캡처 #${x.capture_id} ${x.row + 1}행 ${x.col + 1}열`),
          ` · ${x.line === "count" ? "개수" : "등급"} 답 ${x.answer}, 읽음 ${x.read === null ? "모름" : x.read}${x.crossed ? "(절반으로 만든 모양)" : ""}`))));
    }
    if (out.unusable.length) {
      box.append(h("details", null, h("summary", { text: `쓰지 못한 칸 ${out.unusable.length}개(글자를 가르지 못함)` }),
        h("ul", { class: "glyph-list small" }, out.unusable.map((x) => h("li", null,
          linkTo(h, cards, x, `캡처 #${x.capture_id} ${x.row + 1}행 ${x.col + 1}열`), ` · ${x.why}`)))));
    }
    const samples = Object.entries(out.samples.count || {}).map(([k, v]) => `${k}:${v}`).join(" ");
    const marks = Object.entries(out.samples.mark || {}).map(([k, v]) => `${k}:${v}`).join(" ");
    box.append(h("details", null, h("summary", { text: "만든 글자 모양 보기" }),
      h("p", { class: "muted small", text: `글자별 견본 수 — 숫자 ${samples || "-"} · 등급 ${marks || "-"}. '#' 흰 획, '·' 검은 테두리, 빈 칸은 보지 않는 자리.` }),
      h("div", { class: "glyph-shapes" }, ["count", "mark"].flatMap((lineName) => Object.entries(out.glyphs[lineName] || {}).map(([ch, rows]) =>
        h("figure", { class: "glyph-shape" }, h("figcaption", { text: ch }), h("pre", { text: rows.map((r) => r.replace(/\./g, "·")).join("\n") })))))));
    if (out.others) {
      const o = out.others;
      box.append(h("h4", { text: "답하지 않은 칸을 새 모양으로 읽은 것" }),
        h("p", { class: "small muted", text: `개수 자리에 글자가 있어 보이는 칸 ${ctx.fmt.int(o.read + o.unknown)}개 중 ${ctx.fmt.int(o.read)}개를 읽었고 ${ctx.fmt.int(o.unknown)}개는 모름입니다. `
          + (o.doubtful ? `${o.doubtful}개는 읽은 것보다 글자가 더 있어 보입니다(⚠). 그런 칸에 답을 적고 다시 만들면 나아질 수 있습니다. ` : "")
          + "그림과 읽은 값이 다르면 그 칸에 답을 적고 다시 만드세요." }));
      const grid = h("ul", { class: "glyph-others" });
      for (const x of o.cells) {
        const cap = res.captures[String(x.capture_id)];
        grid.append(h("li", { class: x.doubtful ? "is-doubtful" : null },
          crop(h, cap, x, res.areas.count, 2, res.cell, `캡처 #${x.capture_id} ${x.row + 1}행 ${x.col + 1}열의 개수 자리`),
          h("span", { class: "small", text: x.count === null ? "모름" : `${x.count}${x.doubtful ? " ⚠" : ""}` })));
      }
      box.append(grid);
    }
    return box;
  }

  function linkTo(h, cards, x, text) {
    const li = cards.get(key(x));
    if (!li) return h("span", { text });
    return h("button", { type: "button", class: "link-btn", text, onclick: () => {
      li.scrollIntoView({ block: "center" });
      const input = li.querySelector("input");
      if (input) input.focus();
    } });
  }

  window.TrackerViews = window.TrackerViews || {};
  window.TrackerViews.glyphs = { label: "글자 모양", menu: "todo", render, global: true };
})();
