/* 답한 그림([정리할 것] 아래 화면, #/answers). 사용자 결정 2026-12-25.
 *
 * 알아보지 못한 칸에 사용자가 한 번 답하면(아이템을 정하거나 '보상 아님') 그 그림을 기억해, 다음 분석부터 같은 그림은 묻지 않고
 * 같은 답으로 처리한다(tracker/remember.py). 이 화면은 기억한 답을 보여 주고, 잘못 답한 것을 지우게 한다. 리그와 상관없다.
 * 편집 서버로 열었을 때만 쓴다(api.editing). 화면에 넣는 글자는 모두 textContent로 넣는다.
 */
(function () {
  "use strict";

  const nameOf = (it) => (it.kind === "out" ? "보상 아님" : it.name);

  // 같은 그림에 답이 엇갈린 것끼리 묶는다: [[그림, ...]]. 엇갈린 묶음을 앞에, 나머지는 온 순서(최근에 답한 것부터)대로.
  // 엇갈린 상대(clash_with)는 하나만 오므로 이어진 것을 모두 따라간다
  function grouped(items) {
    const at = new Map(items.map((it) => [it.id, [it]]));
    for (const it of items) {
      const mine = at.get(it.id), other = at.get(it.clash_with);
      if (!other || other === mine) continue;
      mine.push(...other);
      for (const x of other) at.set(x.id, mine);
    }
    const all = [...new Set(items.map((it) => at.get(it.id)))].map((g) => items.filter((it) => g.includes(it)));
    return [...all.filter((g) => g.length > 1), ...all.filter((g) => g.length === 1)];
  }

  async function render(ctx) {
    const { h } = ctx;
    const edit = window.TrackerEdit;
    const api = ctx.api.editing && edit && edit.alive() ? ctx.api.editing : null;
    const items = api ? (await api.answers()).items : [];
    if (!ctx.alive()) return;
    window.TrackerAPI.title("답한 그림");
    const parts = [h("div", { class: "view-head" }, ctx.todoLink(), h("h2", { tabindex: "-1", text: "답한 그림" })),
      h("p", { class: "muted", text: "알아보지 못한 칸에 한 번 답한 그림들입니다. 다음에 캡처를 분석할 때 같은 그림이 나오면 묻지 않고 같은 답으로 처리합니다. 개수는 늘 새로 읽습니다." }),
      h("p", { class: "muted small", text: "잘못 답했으면 지우세요. 그 뒤의 분석부터 그 그림을 다시 묻습니다. 이미 처리한 칸은 바뀌지 않으니 그 판의 화면에서 고치세요." })];
    if (!api) {
      parts.push(h("p", { class: "notice server-off", text: ctx.api.mode === "http" ? window.TrackerAPI.SERVER_OFF
        : "이 화면은 오버레이의 [통계]로 열었을 때만 볼 수 있습니다." }));
    } else if (!items.length) {
      parts.push(h("p", { class: "notice", text: "아직 없습니다. [알아보지 못한 칸]에서 답하면 여기에 모입니다." }));
    } else {
      const row = (it, tag) => {
        const what = nameOf(it);
        const drop = edit.mark(h("button", { type: "button", class: "btn btn-small", text: "지우기", "aria-label": `${what} 답 지우기` }));
        drop.addEventListener("click", async () => {
          drop.disabled = true;
          try {
            const res = await api.answersForget(it.id);
            await render(ctx);
            edit.notify(res.message, () => api.answersRestore(it.id));
          } catch (err) {
            drop.disabled = !edit.alive();
            if (edit.alive()) edit.notify(err.message, null);
          }
        });
        return h(tag, { class: "an-row", "data-answer": String(it.id) }, h("img", { class: "an-pic", src: it.image_url, alt: "", width: "56", height: "56", loading: "lazy" }),
          h("div", { class: "an-what" }, h("b", { text: what }), h("span", { class: "muted small", text: `답한 칸 ${ctx.fmt.int(it.cells)}개` })),
          drop);
      };
      parts.push(h("ul", { class: "uk-cells an-list" }, grouped(items).map((g) => (g.length === 1 ? row(g[0], "li")
        : h("li", { class: "an-clash" }, h("p", null, h("b", { text: `같은 그림에 답이 엇갈립니다: ${g.map(nameOf).join(" / ")}. ` }),
          "그래서 어느 쪽도 쓰지 않고 계속 묻습니다. 틀린 쪽을 지우면 남은 답을 씁니다."), h("ul", null, g.map((it) => row(it, "li"))))))));
    }
    ctx.main.replaceChildren(...parts);
  }

  window.TrackerViews = window.TrackerViews || {};
  window.TrackerViews.answers = { label: "답한 그림", menu: "todo", render, global: true };
})();
