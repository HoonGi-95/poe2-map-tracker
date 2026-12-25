/* 정규식([정규식], #/regex). 사용자 결정 2026-12-25.
 *
 * 게임 검색창에 붙여 넣을 정규식을 이름과 함께 모아 두고 복사한다. 목록은 이 PC의 데이터 폴더에만 있고 리그와 상관없다
 * (tracker/regexes.py). 게임 위 오버레이의 [더 보기] -> [정규식]이 같은 목록을 보인다.
 * 고치기는 편집 서버로 열었을 때만(api.editing). 읽기 전용 화면은 보기와 복사만.
 * 복사는 누른 그 한 번에 클립보드에 쓰기만 한다(읽지 않는다). 화면에 넣는 글자는 모두 textContent로 넣는다.
 */
(function () {
  "use strict";

  const KINDS = [["tablet", "서판"], ["waystone", "경로석"]];
  const length = (s) => Array.from(s).length;     // 글자 수(이모지도 하나로)
  const FORMAT = "한 줄에 하나씩 넣습니다. 이름을 붙이려면 이름과 정규식 사이에 탭을, 종류까지 적으려면 종류(서판이나 경로석), 이름, 정규식 사이에 탭을 넣으세요. "
    + "스프레드시트에서 복사하면 칸 사이가 탭이 됩니다. 탭이 없는 줄은 줄 전체가 정규식이고 이름은 저절로 붙습니다.";

  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (err) {     // 막혔으면 예전 방법으로 한 번
      const box = document.createElement("textarea");
      box.value = text;
      box.className = "sr";
      document.body.append(box);
      box.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      box.remove();
      return ok;
    }
  }

  async function render(ctx) {
    const { h } = ctx;
    const items = (await ctx.api.regexes()).items;
    if (!ctx.alive()) return;
    const edit = window.TrackerEdit;
    const api = ctx.api.editing && edit && edit.alive() ? ctx.api.editing : null;
    const said = h("p", { class: "small rx-said", role: "status", "aria-live": "polite" });
    const button = (text, run, cls, label) => {
      const b = h("button", { type: "button", class: `btn btn-small${cls ? ` ${cls}` : ""}`, text, "aria-label": label || null });
      b.addEventListener("click", () => run(b));
      return b;
    };
    // 대화 상자의 submit: 오류는 대화 상자가 보인다
    const send = async (body) => {
      const res = await api.regex(body);
      await render(ctx);
      edit.notify(res.message, null);
      return null;
    };
    const direct = async (body, focus) => {
      try {
        await send(body);
        const again = focus && ctx.main.querySelector(focus);
        if (again) again.focus({ preventScroll: true });
      } catch (err) {
        said.textContent = err.message;
      }
    };
    const kindField = (value) => ({ name: "kind", label: "종류", options: KINDS, value });
    const fields = (item) => [kindField(item.kind), { name: "name", label: "이름", value: item.name, max: 40, hint: "비우면 저절로 붙습니다." },
      { name: "text", label: "정규식", value: item.text, max: 2000 }];

    const row = (item, i, list) => h("li", { class: "rx-row", "data-regex": String(item.id) },
      h("div", { class: "rx-main" }, h("div", { class: "rx-name" }, h("b", { text: item.name }), h("span", { class: "muted small num", text: `${length(item.text)}자` })),
        h("code", { class: "rx-text", text: item.text })),
      h("div", { class: "rx-actions" },
        button("복사", async (b) => {
          const ok = await copy(item.text);
          said.textContent = ok ? `'${item.name}'을(를) 복사했습니다. 게임 검색창에 Ctrl+V로 붙여 넣으세요.` : "복사하지 못했습니다. 정규식을 끌어서 고른 뒤 Ctrl+C로 복사하세요.";
          b.textContent = ok ? "복사함" : "복사";
          if (ok) setTimeout(() => { b.textContent = "복사"; }, 1500);
        }, "btn-primary", `${item.name} 복사`),
        api ? [button("고치기", () => edit.dialog("정규식 고치기", { ok: "저장", fields: fields(item), submit: (v) => send(Object.assign({ op: "update", id: item.id }, v)) }), "", `${item.name} 고치기`),
          button("▲", () => direct({ op: "move", id: item.id, step: -1 }, `[data-regex="${item.id}"] .rx-up`), "rx-up", `${item.name} 위로`),
          button("▼", () => direct({ op: "move", id: item.id, step: 1 }, `[data-regex="${item.id}"] .rx-down`), "rx-down", `${item.name} 아래로`),
          button("삭제", () => edit.dialog("정규식 삭제", { text: `'${item.name}'을(를) 지웁니다. 되돌릴 수 없습니다.`, ok: "지우기", danger: true, submit: () => send({ op: "delete", id: item.id }) }), "btn-quiet", `${item.name} 삭제`)].map(edit.mark) : null));

    const parts = [h("div", { class: "view-head" }, h("h2", { tabindex: "-1", text: "정규식" })),
      h("p", { class: "muted", text: "게임 검색창에 붙여 넣을 정규식을 모아 두는 곳입니다. 게임 위 아이콘을 펼쳐 [더 보기] → [정규식]에서도 눌러 복사할 수 있습니다. 붙여 넣기는 직접 하세요." })];
    if (api) {
      parts.push(h("div", { class: "toolbar rx-tools" },
        ...[button("추가", () => edit.dialog("정규식 추가", { ok: "추가", fields: fields({ kind: "tablet", name: "", text: "" }), submit: (v) => send(Object.assign({ op: "add" }, v)) }), "btn-primary"),
        button("여러 줄 한꺼번에 넣기", () => edit.dialog("여러 줄 한꺼번에 넣기", { text: FORMAT, ok: "넣기",
          fields: [Object.assign(kindField("tablet"), { label: "종류를 적지 않은 줄의 종류" }), { name: "lines", label: "붙여 넣기", rows: 10 }],
          submit: (v) => send(Object.assign({ op: "lines" }, v)) }))].map(edit.mark)));
    } else {
      parts.push(h("p", { class: "notice server-off", text: ctx.api.mode === "http" ? `${window.TrackerAPI.SERVER_OFF} 그때까지는 보기만 합니다.`
        : "이 화면은 보기만 합니다. 고치려면 오버레이의 [통계]로 여세요." }));
    }
    parts.push(said);
    if (!items.length) parts.push(h("p", { class: "notice", text: api ? "아직 없습니다. [추가]를 누르거나 여러 줄을 한꺼번에 붙여 넣으세요." : "아직 없습니다." }));
    for (const [kind, label] of KINDS) {
      const list = items.filter((i) => i.kind === kind);
      if (list.length) parts.push(h("section", { class: "block", "aria-label": label }, h("div", { class: "block-head" }, h("h3", { text: label }), h("p", { class: "muted small", text: `${list.length}개` })),
        h("ol", { class: "rx-list" }, list.map(row))));
    }
    window.TrackerAPI.title("정규식");
    ctx.main.replaceChildren(...parts);
  }

  window.TrackerViews = window.TrackerViews || {};
  window.TrackerViews.regex = { label: "정규식", render, global: true };
})();
