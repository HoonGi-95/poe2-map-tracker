/* 알아보지 못한 칸 몰아서 보기([정리할 것] 아래 화면, #/unknown, #/unknown/<리그>). 사용자 결정 2026-12-11.
 *
 * 판마다 흩어진 칸(분석에서 아이템이나 개수를 알아보지 못한 칸)을 한 화면에 모아, 같아 보이는 칸끼리 묶어 보여 준다.
 * 묶기는 tracker/unknown_cells.py가 한다(그림이 비슷한 칸, 개수만 모르는 칸은 같은 아이템끼리). 이 화면은 보여 주고
 * 사용자가 고른 것을 편집으로 보낼 뿐이고, 스스로 아이템을 채우지 않는다.
 *
 * 정리(편집 서버로 열었을 때만, api.editing):
 * - 아이템 정하기: 시세 항목에서 찾아 고르고 개수(비우면 칸마다 읽은 개수) -> rewards.item
 * - 개수 정하기(개수만 모르는 칸): 칸마다 개수 -> rewards.count
 * - 보상 아님: 보상 줄 지우기와 같다(휴지통, 되돌리기) -> rewards.delete
 * - 건너뛰기: 이 창에서만 숨긴다(저장하지 않는다)
 * 체크를 뺀 칸은 정리에서 빠진다. 고친 뒤에는 아래 알림 줄의 [되돌리기](edit.js)로 되돌린다.
 *
 * 칸 그림은 캡처 이미지를 칸 자리만 보이게 잘라 보인다(브라우저가 이미지를 줄여 그릴 뿐, 따로 만든 그림이 없다).
 * 화면에 넣는 글자는 모두 textContent로 넣는다.
 */
(function () {
  "use strict";

  const PAGE = 20;            // 처음에 그리는 묶음 수. [더 보기]로 늘린다
  const THUMBS = 40;          // 한 묶음에서 처음 보이는 칸 수
  const THUMB = 56;           // 칸 그림의 크기(px)

  // 리그가 바뀌면 새로. skipped: 건너뛴 칸 id, excluded: 체크를 뺀 칸 id, all: 칸을 모두 펼친 묶음 key
  const state = { league: null, shown: PAGE, skipped: new Set(), excluded: new Set(), all: new Set() };

  const baseName = (guess) => (guess ? guess.replace(/ 외 \d+종$/, "") : "");

  async function render(ctx) {
    const { h } = ctx;
    const res = await ctx.api.unknown(ctx.league);
    if (!ctx.alive()) return;
    if (state.league !== res.league) {
      Object.assign(state, { league: res.league, shown: PAGE, skipped: new Set(), excluded: new Set(), all: new Set() });
    }
    ctx.showLeague(res.league);
    window.TrackerAPI.title(`알아보지 못한 칸 · ${ctx.leagueLabel(res.league)}`);
    const editing = ctx.api.editing && window.TrackerEdit && window.TrackerEdit.alive() ? ctx.api.editing : null;
    const ui = { ctx, h, res, editing, redraw: () => render(ctx) };

    const head = h("div", { class: "view-head" }, ctx.todoLink(), h("h2", { tabindex: "-1", text: "알아보지 못한 칸" }));
    const intro = h("div", { class: "notice" },
      h("p", { text: "판마다 알아보지 못한 칸을 모았습니다. 그림이 비슷한 칸끼리, 개수만 모르는 칸은 같은 아이템끼리 모아 두었습니다." }),
      h("p", { class: "muted small", text: "모아 둔 것은 고르기 쉽게 보여 줄 뿐이고 아이템을 저절로 채우지 않습니다. 다른 것이 섞였으면 체크를 빼세요. "
        + "poe.ninja 시세 항목에 없는 것(골드, 레어 아이템 등)은 '보상 아님'으로 치웁니다. 이 칸들은 원래 가치 0으로 계산되므로, 치워도 가치는 그대로이고 칸 수만 줄어듭니다. "
        + "경로석·서판·주얼과 여러 칸짜리 장비는 저절로 빠집니다. 여기 남아 있으면 아이콘을 아직 받지 않았거나 확실하지 않은 것이니 똑같이 치우면 됩니다." }));
    const parts = [head, intro];
    if (!editing) {
      parts.push(h("p", { class: "notice warn server-off", text: ctx.api.mode === "http"
        ? `${window.TrackerAPI.SERVER_OFF} 그때까지는 보기만 합니다.`
        : "이 화면은 보기만 합니다. 고치려면 오버레이의 [통계]로 연 편집 화면(이 PC 안의 편집 서버)에서 하세요." }));
    }
    if (res.locked) {
      parts.push(h("p", { class: "notice", text: `기록 중인 묶음(${res.locked_batches.map((b) => batchLabel(res, b)).join(", ")})의 알아보지 못한 칸 ${ctx.fmt.int(res.locked)}개는 여기에 넣지 않았습니다. 게임에서 기록을 끈(Ctrl+F3) 뒤 통계를 다시 열면 보입니다.` }));
    }

    const groups = res.groups.map((g) => Object.assign({}, g, { cells: g.cells.filter((c) => !state.skipped.has(c.id)) }))
      .filter((g) => g.cells.length);
    const left = groups.reduce((a, g) => a + g.cells.length, 0);
    parts.push(h("div", { class: "tiles" },
      ctx.parts.tile("알아보지 못한 칸", ctx.fmt.int(res.cells), `비슷한 것끼리 ${ctx.fmt.int(res.groups.length)}무리`),
      ctx.parts.tile("남은 칸", ctx.fmt.int(left), state.skipped.size ? `건너뛴 칸 ${ctx.fmt.int(state.skipped.size)}` : null),
      ctx.parts.tile("그림 없는 칸", ctx.fmt.int(res.no_image), "캡처 이미지를 읽지 못함",
        res.no_image > 0 ? "그림 없이 골라야 합니다" : null)));
    if (state.skipped.size) {
      parts.push(h("p", { class: "actions" }, h("button", { type: "button", class: "btn btn-small", onclick: () => { state.skipped.clear(); ui.redraw(); } },
        `건너뛴 칸 ${ctx.fmt.int(state.skipped.size)}개 다시 보기`)));
    }
    if (!groups.length) {
      parts.push(ctx.parts.emptyState(res.cells ? "남은 칸이 없습니다." : "알아보지 못한 칸이 없습니다.",
        res.cells ? "건너뛴 칸은 위 단추로 다시 볼 수 있습니다." : "캡처를 분석한 판에서 알아보지 못한 칸이 생기면 여기에 모입니다."));
      ctx.main.replaceChildren(...parts);
      return;
    }
    const list = h("div", { class: "uk-list" });
    groups.slice(0, state.shown).forEach((g) => list.append(groupCard(ui, g)));
    parts.push(list);
    if (groups.length > state.shown) {
      parts.push(h("div", { class: "pager" }, h("span", { class: "muted small", text: `${ctx.fmt.int(groups.length)}무리 중 ${ctx.fmt.int(state.shown)}무리 보임 · ` }),
        h("button", { type: "button", class: "btn btn-small", onclick: () => { state.shown += PAGE; ui.redraw(); } }, `${PAGE}무리 더 보기`)));
    }
    ctx.main.replaceChildren(...parts);
  }

  // ---- 묶음 하나

  const batchLabel = (res, id) => window.TrackerAPI.batchLabel(id, (res.batch_names || {})[id]);

  function title(g) {
    if (g.kind === "count") return `개수를 모르는 칸 ${g.cells.length}개 · ${g.name}`;
    if (!g.image) return "그림을 읽지 못한 칸";
    return g.cells.length > 1 ? `같아 보이는 칸 ${g.cells.length}개` : "칸 하나";
  }

  function groupCard(ui, g) {
    const { h, ctx, res, editing } = ui;
    const card = h("section", { class: "block uk-group", "aria-label": title(g) });
    const sub = [];
    if (g.kind === "item" && g.guess) sub.push(`인식기 1순위 후보: ${g.guess}`);
    if (g.kind === "item" && !g.guess) sub.push("후보 없음");
    sub.push(`묶음 ${g.batches}개에 걸침`);
    card.append(h("div", { class: "block-head" }, h("h3", { text: title(g) }), h("p", { class: "muted small", text: sub.join(" · ") })));

    const openAll = state.all.has(g.key) || g.cells.length <= THUMBS;
    const shown = openAll ? g.cells : g.cells.slice(0, THUMBS);
    const counts = new Map();     // 개수 묶음: 칸 id -> 입력 칸
    const status = h("p", { class: "uk-status small", role: "status", "aria-live": "polite" });
    const picked = () => g.cells.filter((c) => !state.excluded.has(c.id));
    const pickedNote = h("span", { class: "muted small" });
    const updateNote = () => {
      const n = picked().length, hidden = g.cells.length - shown.length;
      const hiddenPicked = g.cells.slice(shown.length).filter((c) => !state.excluded.has(c.id)).length;
      pickedNote.textContent = `고른 칸 ${ctx.fmt.int(n)}개` + (hidden && hiddenPicked ? ` (아직 보이지 않는 ${ctx.fmt.int(hiddenPicked)}칸 포함)` : "");
    };

    const cells = h("ul", { class: "uk-cells" });
    for (const c of shown) {
      const cap = res.captures[String(c.capture_id)];
      const where = h("a", { class: "link small", href: `#/run/${c.run_id}`, title: "그 판의 화면으로", text: `${batchLabel(res, c.batch_id)} · 판 ${c.run || "?"}` });
      const info = c.count === null ? "개수 모름" : `${ctx.fmt.int(c.count)}개`;
      const box = editing ? h("input", { type: "checkbox", class: "uk-check", "aria-label": `${batchLabel(res, c.batch_id)} 판 ${c.run || "?"}의 ${c.row + 1}행 ${c.col + 1}열 칸을 정리에 넣기` }) : null;
      if (box) {
        box.checked = !state.excluded.has(c.id);
        box.addEventListener("change", () => {
          if (box.checked) state.excluded.delete(c.id); else state.excluded.add(c.id);
          li.classList.toggle("is-out", !box.checked);
          updateNote();
        });
      }
      let countInput = null;
      if (editing && g.kind === "count") {
        countInput = h("input", { type: "number", min: "1", class: "uk-count", "aria-label": `${c.row + 1}행 ${c.col + 1}열 칸의 개수`, placeholder: "개수" });
        counts.set(c.id, countInput);
      }
      const tip = `${c.row + 1}행 ${c.col + 1}열` + (c.guess ? ` · 후보 ${c.guess}` : "") + (c.distance ? ` · 대표와 다른 정도 ${c.distance}` : "");
      const li = h("li", { class: `uk-cell${state.excluded.has(c.id) ? " is-out" : ""}`, title: tip },
        h("label", { class: "uk-pick" }, box, thumb(h, cap, c)),
        h("span", { class: "uk-cap" }, where, h("span", { class: "muted small", text: g.kind === "count" ? "" : info })),
        countInput);
      cells.append(li);
    }
    card.append(cells);
    if (!openAll) {
      card.append(h("p", { class: "small" }, h("span", { class: "muted", text: `${ctx.fmt.int(g.cells.length - shown.length)}칸 더 있습니다. ` }),
        h("button", { type: "button", class: "btn btn-small", onclick: () => { state.all.add(g.key); ui.redraw(); } }, "모두 보기")));
    }
    if (!editing) return card;

    // ---- 정리 단추
    const send = async (button, op, args) => {
      for (const b of card.querySelectorAll(".uk-actions button")) b.disabled = true;
      status.textContent = "고치는 중…";
      status.classList.remove("form-error");
      try {
        const out = await editing.edit(op, args);
        window.TrackerEdit.notify(out.message, out.edit);
        await ui.redraw();
      } catch (err) {
        status.textContent = (err && err.message) || String(err);
        status.classList.add("form-error");
        for (const b of card.querySelectorAll(".uk-actions button")) b.disabled = !window.TrackerEdit.alive();
      }
    };
    const ids = () => picked().map((c) => c.id);
    const actions = h("div", { class: "uk-actions edit-bar", role: "group", "aria-label": "이 칸들 정리" });
    if (g.kind === "count") {
      const save = h("button", { type: "button", class: "btn btn-small", text: "개수 저장" });
      save.addEventListener("click", () => {
        const pairs = [];
        for (const c of picked()) {
          const input = counts.get(c.id);
          if (input && input.value.trim()) pairs.push([c.id, input.value.trim()]);
        }
        if (!pairs.length) { status.textContent = "개수를 넣은 칸이 없습니다(보이는 칸의 칸 밑에 넣습니다)."; status.classList.add("form-error"); return; }
        send(save, "rewards.count", { counts: pairs });
      });
      actions.append(save);
    } else {
      const pick = itemPicker(ui, baseName(g.guess), () => { status.textContent = ""; status.classList.remove("form-error"); });
      const count = h("input", { type: "number", min: "1", class: "uk-count uk-count-all", id: `uk-n-${g.key}`, placeholder: "비우면 읽은 개수",
        title: "비우면 칸마다 읽은 개수를 그대로 씁니다. 넣으면 고른 칸 모두 이 개수" });
      const set = h("button", { type: "button", class: "btn btn-small", text: "정하기" });
      set.addEventListener("click", () => {
        if (!pick.value()) { status.textContent = "아이템을 찾아 목록에서 고르세요."; status.classList.add("form-error"); return; }
        send(set, "rewards.item", Object.assign({ rewards: ids(), count: count.value.trim() || null }, pick.value()));
      });
      actions.append(pick.el, h("span", { class: "field uk-n" }, h("label", { for: `uk-n-${g.key}`, text: "개수" }), count), set);
    }
    const notReward = h("button", { type: "button", class: "btn btn-small btn-danger", text: "보상 아님" });
    notReward.addEventListener("click", () => send(notReward, "rewards.delete", { rewards: ids() }));
    const skip = h("button", { type: "button", class: "btn btn-small btn-quiet", text: "건너뛰기" });
    skip.addEventListener("click", () => { for (const c of g.cells) state.skipped.add(c.id); ui.redraw(); });
    actions.append(notReward, skip);
    card.append(h("div", { class: "uk-foot" }, pickedNote, actions, status));
    updateNote();
    return card;
  }

  // 캡처 이미지에서 그 칸만 보이게: 이미지를 줄여 그 칸이 THUMB px가 되게 하고 칸 자리만큼 옮긴다(칸 위치는 tracker/grid.py의
  // Grid.origin과 같은 계산). 같은 캡처의 칸은 같은 이미지 주소라 브라우저가 한 번 읽는다
  function thumb(h, cap, c) {
    const box = h("span", { class: "uk-thumb", "aria-hidden": "true" });
    if (!cap) {
      box.classList.add("is-missing");
      box.textContent = "그림 없음";
      return box;
    }
    const g = cap.grid, cell = Math.round(g.pitch);
    const scale = THUMB / (cell * Math.max(c.rows || 1, c.cols || 1));      // 여러 칸짜리는 통째로 보이게 줄인다
    const x = Math.round(g.x + c.col * g.pitch), y = Math.round(g.y + c.row * g.pitch);
    const img = h("img", { src: cap.image_url, alt: "", loading: "lazy", decoding: "async",
      width: String(Math.round(cap.width * scale)), height: String(Math.round(cap.height * scale)) });
    img.style.setProperty("left", `${-Math.round(x * scale)}px`);
    img.style.setProperty("top", `${-Math.round(y * scale)}px`);
    img.addEventListener("error", () => { box.replaceChildren(); box.classList.add("is-missing"); box.textContent = "그림 없음"; });
    box.append(img);
    return box;
  }

  // 시세 항목에서 아이템 찾기(편집 서버의 /api/items). 처음 칸에 초점이 갈 때 후보 이름으로 한 번 찾는다
  let pickerSeq = 0;
  function itemPicker(ui, initial, onPick) {
    const { h, editing } = ui;
    const id = `uk-q-${++pickerSeq}`;
    const q = h("input", { type: "search", id, autocomplete: "off", placeholder: "아이템 이름 일부(한국어나 영어)" });
    q.value = initial || "";
    const list = h("ul", { class: "item-pick uk-results", role: "listbox", "aria-label": "찾은 아이템" });
    const chosen = h("span", { class: "small", "aria-live": "polite", text: "아직 고르지 않음" });
    let value = null, timer = null, seq = 0, searched = false;
    const search = async () => {
      const my = ++seq;
      const text = q.value.trim();
      searched = true;
      if (!text) { list.replaceChildren(); return; }
      try {
        const res = await editing.items(text);
        if (my !== seq) return;
        list.replaceChildren(...(res.items.length ? res.items.slice(0, 12).map((it) => {
          const b = h("button", { type: "button", class: "pick", role: "option" }, it.name, h("span", { class: "muted small", text: ` ${it.category}` }));
          b.addEventListener("click", () => {
            value = { category: it.category, item_id: it.id };
            chosen.textContent = `고름: ${it.name}`;
            for (const el of list.querySelectorAll("[aria-selected]")) el.removeAttribute("aria-selected");
            b.setAttribute("aria-selected", "true");
            if (onPick) onPick(value);
          });
          return h("li", null, b);
        }) : [h("li", { class: "muted small", text: "시세 항목에 그런 이름이 없습니다." })]));
      } catch (err) {
        list.replaceChildren(h("li", { class: "form-error", text: err.message }));
      }
    };
    q.addEventListener("focus", () => { if (!searched && q.value.trim()) search(); });
    q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 200); });
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer); search(); } });
    const el = h("div", { class: "field uk-item" }, h("label", { for: id, text: "아이템(시세 항목에서 찾기)" }), q, list, chosen);
    return { el, value: () => value };
  }

  window.TrackerViews = window.TrackerViews || {};
  window.TrackerViews.unknown = { label: "알아보지 못한 칸", menu: "todo", render };
})();
