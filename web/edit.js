/* 통계 화면에서 잘못 들어간 기록을 고친다(편집 서버로 열었을 때만, docs/web-api.md "편집").
 *
 * 묶음, 판, 보상을 더하고 지울 수도 있다(사용자 요청 2026-12-10).
 * app.js가 화면을 그린 뒤 window.TrackerEdit.decorate(view, res, ctx)를 부르면 그 화면에 고치기 단추를 붙인다.
 * app.js가 넣을 자리(ctx.slot)와 이미 읽은 응답을 준다(추가로 읽지 않는다).
 * - 기록의 묶음 목록 아래(batches): 묶음 추가. 카드마다 묶음 삭제
 * - 기록의 [묶음 고치기](batch): 판 추가, 서판 붙이기·떼기, 묶음 삭제. 판 줄마다 판 삭제
 * - 기록의 [캡처 화면과 고치기](run): 맵 시간 고치기, 사망 표시, 다른 묶음으로 옮기기, 판 삭제, 보상 줄 추가·개수·아이템 정하기·삭제
 * - 정리할 것(todo): 최근에 고친 것과 되돌리기
 * 목록 카드·줄 끝의 [삭제]는 app.js가 그릴 때 window.TrackerEdit.rowAction(view, res, ctx)로 받는다.
 * 지우기는 한 번 묻는다(화면 안의 대화 상자). 묶음 지우기만 두 번 묻는다(2026-12-11, deleteBatch).
 * 고친 뒤에는 아래 알림 줄에 [되돌리기]가 있고, 지난 편집은 [편집 기록]에서
 * 되돌린다. 기록 중인(열린) 묶음과 맵 안의 판은 고치지 않는다(서버도 거절한다).
 * 다른 파일의 화면(알아보지 못한 칸, unknown-view.js)은 스스로 고치고 TrackerEdit.notify로 알림 줄을 쓴다.
 * 화면이 읽어 둔 응답은 어느 쪽에서 고쳤든 api.js의 쓰는 요청이 보낸 뒤 버리게 한다(TrackerAPI.afterWrite).
 * app.js는 그런 화면에서도 decorate를 불러 바닥줄과 ping이 돌게 한다.
 * 서버는 화면이 닫히면 꺼진다(닫힐 때 보내는 bye). 듣지 못했으면 1분마다 보내는 ping이 10분 동안 없을 때 꺼진다.
 * [통계]를 다시 누르면 새 서버가 같은 포트로 뜨고 프로그램은 이 창을 앞으로 가져온다. 그때 ping으로 서버가 바뀐 것을 알고 다시 읽는다.
 * 창을 열어 둔 채 게임을 하면 새 판이 생긴다. 보이는 동안의 ping이 바뀐 것(rev)을 알려 주면 보던 자리에서 다시 그린다. 가려진 동안은
 * 1분마다 ping만 보내고 그리지 않으며, 다시 보일 때 한 번 확인한다.
 */
(function () {
  "use strict";

  const PING_MS = 60 * 1000;
  const PAGE = Array.from({ length: 4 }, () => Math.random().toString(36).slice(2, 8).padEnd(6, "0")).join("");   // 이 화면의 표시
  let ctx = null;             // 마지막 decorate의 ctx(app.js의 도우미)
  let shown = null;           // 마지막 decorate의 화면 이름
  let alive = true;           // 편집 서버가 응답하는지
  let ended = false;          // [편집 끝내기]로 껐는지
  let rev = null;             // 마지막으로 들은 기록의 rev
  let stale = false;          // 기록이 바뀌었는데 아직 다시 그리지 않음
  let checking = null;        // 묻는 중인 ping
  let toast = null;
  let covered = false;        // 꺼졌다는 알림을 본문의 같은 안내 때문에 감췄는지

  const api = () => window.TrackerAPI.editing;
  const h = (...a) => ctx.h(...a);

  const label = (b) => window.TrackerAPI.batchLabel(b.id, b.name);

  // 편집 서버가 꺼지면 누를 수 없는 단추들: 서버에 무엇을 시키는 단추는 모두 data-edit를 단다(이 파일의 button()은 저절로).
  // 다른 파일의 화면은 TrackerEdit.mark로 단다
  const mark = (b) => { b.setAttribute("data-edit", ""); return b; };

  // ---- 대화 상자(브라우저의 confirm 대신 화면 안의 <dialog>)

  // fields: [{name, label, value, type, hint, options:[[값, 글]], rows}]. submit(values) -> Promise(결과). 결과를 돌려주면 닫는다.
  // 서버가 거절하면(EditError) 그 글을 상자 안에 보이고 닫지 않는다
  function dialog(title, opts) {
    const box = document.createElement("dialog");
    box.className = "edit-dialog";
    box.setAttribute("aria-labelledby", "edit-dialog-title");
    const form = document.createElement("form");
    form.method = "dialog";
    const err = h("p", { class: "form-error", role: "alert" });
    const inputs = {};
    const body = [h("h3", { id: "edit-dialog-title", text: title })];
    if (opts.text) body.push(h("p", { class: "dialog-text", text: opts.text }));
    if (opts.extra) body.push(opts.extra(inputs));
    for (const f of opts.fields || []) {
      const id = `edit-f-${f.name}`;
      let input;
      if (f.options) {
        input = h("select", { id, name: f.name }, f.options.map(([v, t]) => h("option", { value: String(v), text: t })));
        if (f.value !== undefined) input.value = String(f.value);
      } else if (f.rows) {
        input = h("textarea", { id, name: f.name, rows: String(f.rows), spellcheck: "false" });
        input.value = f.value || "";
      } else {
        input = h("input", { id, name: f.name, type: f.type || "text", autocomplete: "off", spellcheck: "false" });
        if (f.value !== undefined && f.value !== null) input.value = String(f.value);
        if (f.placeholder) input.placeholder = f.placeholder;
        if (f.min !== undefined) input.min = String(f.min);
        if (f.max) input.setAttribute("maxlength", String(f.max));
      }
      inputs[f.name] = input;
      body.push(h("div", { class: "field" }, h("label", { for: id, text: f.label }), input,
        f.hint ? h("p", { class: "muted small", text: f.hint }) : null));
    }
    const ok = h("button", { type: "submit", class: `btn${opts.danger ? " btn-danger" : ""}`, value: "ok", text: opts.ok || "확인" });
    const cancel = h("button", { type: "button", class: "btn btn-quiet", text: "취소" });
    body.push(err, h("div", { class: "dialog-actions" }, opts.view ? null : cancel, ok));     // 보기만 하는 창에는 취소할 것이 없다
    form.append(...body);
    box.append(form);
    document.body.append(box);
    const opener = document.activeElement;
    // opts.ready(values): 참이 될 때까지 확인 단추를 끈다(끈 단추로는 Enter도 보내지지 않는다)
    const values = () => {
      const v = {};
      for (const [k, el] of Object.entries(inputs)) v[k] = el.value;
      return v;
    };
    const ready = () => !opts.ready || opts.ready(values());
    if (opts.ready) {
      ok.disabled = !ready();
      form.addEventListener("input", () => { ok.disabled = !ready(); });
    }
    return new Promise((resolve) => {
      const close = (value) => {
        box.close();
        box.remove();
        // 고친 뒤 화면을 다시 그려 누른 단추가 없어졌으면 화면 제목으로(초점이 페이지 맨 앞으로 사라지지 않게)
        const back = opener && opener.isConnected && opener !== document.body ? opener : ctx.main.querySelector("h2");
        if (back) back.focus({ preventScroll: true });
        resolve(value);
      };
      cancel.addEventListener("click", () => close(null));
      box.addEventListener("cancel", (e) => { e.preventDefault(); close(null); });
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (ok.disabled || !ready()) return;
        ok.disabled = true;
        err.textContent = "";
        try {
          const got = await opts.submit(values());
          if (got !== undefined) close(got);
        } catch (ex) {
          err.textContent = (ex && ex.message) || String(ex);
        } finally {
          ok.disabled = !ready();
        }
      });
      box.showModal();
      // 지우기는 [취소]에 초점(Enter만 눌러서 지나가지 않게). 입력 칸이 있는 지우기(묶음 번호 넣기)는 그 칸에
      const first = form.querySelector(opts.danger && !(opts.fields || []).length ? "button.btn-quiet" : "input, select, textarea");
      if (opts.view) ok.focus({ preventScroll: true });
      else if (first) first.focus();
    });
  }

  const confirmDelete = (title, text, run) => dialog(title, { text, ok: "지우기", danger: true, submit: run });

  // ---- 판·묶음 지우기(상세 화면의 단추와 목록 줄 끝의 [삭제]가 같이 쓴다)

  const UNDO_WHERE = "되돌릴 수 있습니다: 지운 뒤 화면 아래 알림 줄의 [되돌리기], 또는 맨 아래 [편집 기록]에서.";

  // 판 하나는 한 번 묻는다(2026-12-10 결정 그대로)
  function deleteRun(r, goto) {
    return confirmDelete(`판 ${r.number} 삭제`,
      `${r.area_name || r.area} 판과 그 캡처 기록, 보상을 통계에서 지웁니다. 로그를 다시 읽어도 되살리지 않습니다. 캡처 이미지 파일은 지우지 않습니다. ${UNDO_WHERE}`,
      () => call("run.delete", { run: r.id }, goto));
  }

  // 지울 묶음의 요약(첫 확인에 보인다). total: 지워지는 판 모두(통계에서 뺀 판 포함)
  function batchFacts(b, total) {
    const fmt = ctx.fmt;
    const left = [];
    if (b.skipped_count) left.push(`캡처 없어 뺀 판 ${fmt.int(b.skipped_count)}`);
    if (b.unanalyzed_runs) left.push(`아직 분석 안 된 판 ${fmt.int(b.unanalyzed_runs)}`);
    const row = (k, v) => [h("dt", { text: k }), h("dd", { text: v })];
    return h("dl", { class: "edit-facts" },
      row("판", `${fmt.int(total)}개 (통계에 든 판 ${fmt.int(b.run_count)}${left.length ? `, ${left.join(", ")}` : ""})`),
      row("맵 시간", fmt.time(b.seconds)),
      row("가치", b.divine === null || b.divine === undefined ? "시세 없음" : `${fmt.div(b.divine)} div · ${fmt.chaos(b.chaos)} 카오스`),
      row("서판", `${fmt.int((b.tablet_list || []).length)}장`),
      row("기간", `${stamp(b.started_at)} ~ ${stamp(b.closed_at) || "닫지 않음"}`));
  }

  // 묶음은 판 하나보다 위험이 커서 두 번 묻는다(사용자 결정 2026-12-11).
  // 1/2: 무엇이 지워지는지(판 수, 맵 시간, 가치, 서판)를 보이고 [다음]. 초점은 [취소]라 Enter만으로는 넘어가지 않는다.
  // 2/2: 묶음 번호를 직접 넣어야 [지우기]가 켜진다. Enter 연타나 같은 자리 두 번 누르기로는 지나가지 않는다.
  async function deleteBatch(b, total, goto) {
    const next = await dialog(`${label(b)} 삭제 (1/2)`, {
      text: `이 묶음과 그 판, 캡처 기록, 보상, 서판을 통계에서 지웁니다. 캡처 이미지 파일은 지우지 않습니다. ${UNDO_WHERE}`,
      extra: () => batchFacts(b, total),
      ok: "다음", danger: true,
      submit: async () => true,
    });
    if (!next) return null;
    const want = String(b.id);
    return dialog(`${label(b)} 삭제 (2/2)`, {
      text: `정말 지우려면 묶음 번호 ${want}을(를) 넣으세요. ${UNDO_WHERE}`,
      fields: [{ name: "confirm", label: "묶음 번호" }],
      ok: "지우기", danger: true,
      ready: (v) => String(v.confirm || "").trim() === want,
      submit: () => call("batch.delete", { batch: b.id }, goto),
    });
  }

  // 목록 줄 끝의 [삭제]: 작게, 줄에 마우스를 올리거나 줄 안에 초점이 있을 때 뚜렷해진다(style.css .row-del)
  function rowButton(label, onClick) {
    const b = button("삭제", onClick, "btn-danger row-del");
    b.setAttribute("aria-label", label);
    b.title = label;
    return b;
  }

  // ---- 고친 뒤: 알림 줄(되돌리기)과 다시 그리기

  // undoId: 편집 기록의 번호, 또는 되돌리는 함수(편집 기록에 남지 않는 것. {message}를 돌려준다)
  function showToast(text, undoId, kind) {
    if (!toast) {
      toast = h("div", { class: "edit-toast", role: "status", "aria-live": "polite" });
      document.body.append(toast);
    }
    const parts = [h("span", { text })];
    if (undoId) {
      const b = h("button", { type: "button", class: "btn btn-small", text: "되돌리기" });
      b.addEventListener("click", () => undo(undoId, b));
      parts.push(mark(b));
    }
    const x = h("button", { type: "button", class: "btn btn-small btn-quiet", "aria-label": "알림 닫기", text: "닫기" });
    x.addEventListener("click", () => { toast.hidden = true; });
    parts.push(x);
    toast.className = `edit-toast${kind ? ` ${kind}` : ""}`;
    toast.replaceChildren(...parts);
    toast.hidden = covered = false;
    settle();
  }

  // 서버가 꺼진 뒤: 본문에 꺼졌다는 안내(.server-off)가 있으면 알림 줄은 감추고, 그런 안내가 없는 화면으로 가면 다시 보인다
  function settle() {
    if (alive || !toast) return;
    if (document.querySelector("#main .server-off")) {
      covered = covered || !toast.hidden;
      toast.hidden = true;
    } else if (covered) {
      toast.hidden = covered = false;
    }
  }

  async function done(result, goto) {
    showToast(result.message, result.edit);
    if (goto && location.hash !== goto) {
      ctx.forget();                     // 리그 목록(묶음 수)도 다시 읽게
      location.hash = goto;             // hashchange가 다시 그린다
    }
    else await ctx.reload();
    return result;
  }

  async function undo(id, btn) {
    if (btn) btn.disabled = true;
    try {
      const res = await (typeof id === "function" ? id() : api().undo(id));
      showToast(res.message, null);
      await ctx.reload();
    } catch (err) {
      showToast(err.message, null, "warn");
      if (btn) btn.disabled = false;
    }
  }

  const call = (op, args, goto) => api().edit(op, args).then((res) => done(res, typeof goto === "function" ? goto(res) : goto));

  // ---- 입력 도우미

  // "5:30", "330", "1:02:03" -> 초
  function toSeconds(text) {
    const t = String(text || "").trim();
    if (!/^\d+(:\d{1,2}){0,2}$/.test(t)) return t;
    return t.split(":").reduce((acc, p) => acc * 60 + Number(p), 0);
  }

  const stamp = (ts) => (ts ? ts.slice(0, 16) : "");

  function bar(...kids) {
    return h("div", { class: "edit-bar", role: "group", "aria-label": "기록 고치기" }, h("span", { class: "edit-label", text: "고치기" }), ...kids);
  }

  function button(text, onClick, cls) {
    const b = h("button", { type: "button", class: `btn btn-small${cls ? ` ${cls}` : ""}`, text });
    b.disabled = !alive;
    b.addEventListener("click", onClick);
    return mark(b);
  }

  function lockedNote(text) {
    return h("div", { class: "edit-bar locked" }, h("span", { class: "edit-label", text: "고치기" }), h("span", { class: "muted small", text }));
  }

  const OPEN_NOTE = "기록 중인 묶음은 고치지 않습니다. 게임에서 기록을 끈(Ctrl+F3) 뒤 통계를 다시 여세요.";

  // 시세 항목에서 아이템 고르기: 찾기 칸 + 결과 목록. 고른 것은 inputs.item(값 "분류\t아이디")에 둔다
  function itemPicker(initial) {
    return (inputs) => {
      const q = h("input", { type: "search", id: "edit-item-q", autocomplete: "off", placeholder: "이름 일부(한국어나 영어)" });
      const list = h("ul", { class: "item-pick", role: "listbox", "aria-label": "찾은 아이템" });
      const chosen = h("p", { class: "small", "aria-live": "polite", text: initial ? `지금: ${initial}` : "아직 고르지 않음" });
      const hidden = h("input", { type: "hidden", name: "item" });
      inputs.item = hidden;
      let timer = null, seq = 0;
      const search = async () => {
        const my = ++seq;
        const text = q.value.trim();
        if (!text) { list.replaceChildren(); return; }
        try {
          const res = await api().items(text);
          if (my !== seq) return;
          list.replaceChildren(...(res.items.length ? res.items.map((it) => {
            const li = h("li", null, h("button", { type: "button", class: "pick", role: "option" }, it.name,
              h("span", { class: "muted small", text: ` ${it.category}` })));
            li.querySelector("button").addEventListener("click", () => {
              hidden.value = `${it.category}\t${it.id}`;
              chosen.textContent = `고름: ${it.name} (${it.category})`;
              for (const el of list.querySelectorAll("[aria-selected]")) el.removeAttribute("aria-selected");
              li.querySelector("button").setAttribute("aria-selected", "true");
            });
            return li;
          }) : [h("li", { class: "muted small", text: "시세 항목에 그런 이름이 없습니다." })]));
        } catch (err) {
          list.replaceChildren(h("li", { class: "form-error", text: err.message }));
        }
      };
      q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 200); });
      q.addEventListener("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); });
      return h("div", { class: "field" }, h("label", { for: "edit-item-q", text: "아이템(poe.ninja 시세 항목에서 찾기)" }), q, list, chosen, hidden);
    };
  }

  function pickedItem(values) {
    const [category, id] = String(values.item || "").split("\t");
    if (!id) throw new Error("아이템을 목록에서 고르세요.");
    return { category, item_id: id };
  }

  // ---- 화면별

  function batchesView(res) {
    const slot = ctx.slot;
    const add = button("묶음 추가", () => dialog("묶음 추가", {
      text: "빈 묶음을 만듭니다(닫힌 묶음). 판은 그 묶음의 [묶음 고치기]에서 추가하거나 다른 묶음에서 옮겨 옵니다. 다른 묶음과 시간이 겹치면 안 됩니다.",
      ok: "추가",
      fields: [
        { name: "started_at", label: "시작 시각", placeholder: "YYYY-MM-DD HH:MM" },
        { name: "closed_at", label: "끝 시각", placeholder: "YYYY-MM-DD HH:MM" },
      ],
      submit: (v) => call("batch.add", { league: res.league, started_at: v.started_at, closed_at: v.closed_at },
        (r) => { ctx.open("edit"); return `#/batch/${r.batch}`; }),
    }));
    slot.append(h("p", null, add));
  }

  function batchView(res) {
    const b = res.batch;
    const slot = ctx.slot;
    if (b.status === "open") { slot.append(lockedNote(OPEN_NOTE)); return; }
    const addRun = button("판 추가", () => dialog("판 추가", {
      text: "캡처 없이 손으로 판을 넣습니다(완료 판, '손으로 추가'로 보입니다). 보상은 추가한 판의 [캡처 화면과 고치기]에서 넣습니다.",
      ok: "추가",
      fields: [
        { name: "area", label: "맵 이름" },
        { name: "started_at", label: "시작 시각", value: stamp(b.started_at), placeholder: "YYYY-MM-DD HH:MM" },
        { name: "seconds", label: "맵 안에 있던 시간", placeholder: "분:초 (예: 5:30) 또는 초", hint: "맵 안에 있던 시간만" },
        { name: "died", label: "끝난 방식", options: [["", "살아서 나옴"], ["1", "사망"]] },
      ],
      submit: (v) => call("run.add", { batch: b.id, area: v.area, started_at: v.started_at, seconds: toSeconds(v.seconds), died: v.died === "1" },
        (r) => { ctx.open("run"); return `#/run/${r.run}`; }),
    }));
    const attach = button("서판 붙이기", () => attachTablet(res));
    const del = button("묶음 삭제", () => deleteBatch(b, res.runs.length, ctx.recordsHref(res.league)), "btn-danger");
    const tablets = b.tablet_list.length ? h("ul", { class: "edit-list" }, b.tablet_list.map((t) => h("li", null,
      h("span", { text: t.name }), t.id ? button("떼기", () => confirmDelete("서판 떼기", `${label(b)}에서 '${t.name}'을(를) 뗍니다.`,
        () => call("tablet.detach", { tablet: t.id }))) : null))) : null;
    // 이 묶음의 판 모두의 대가를 한 번에(판마다는 고른 판의 [캡처 화면과 고치기]에서). 판마다 고른 것을 덮으므로 창에서 고르게 한다
    const masters = button("모든 판의 대가", () => dialog("이 묶음의 모든 판의 대가 바꾸기", {
      text: "이 묶음의 판에 적힌 대가를 모두 고른 것으로 바꿉니다. 알림 줄의 [되돌리기]로 판마다 앞의 값으로 돌아갑니다.",
      ok: "모두 바꾸기",
      fields: [{ name: "master", label: "대가", options: [...(res.masters || []).map((m) => [m.id, m.name]), ["", "모름"]] }],
      submit: (v) => call("runs.master", { batch: b.id, master: v.master || null }),
    }));
    masters.disabled = masters.disabled || !res.runs.length;
    slot.append(bar(addRun, attach, masters, del, tablets ? h("span", { class: "edit-sub" }, h("span", { class: "muted small", text: "붙은 서판:" }), tablets) : null));
  }

  // 묶음 이름: 제목 옆의 [이름 바꾸기]. 이름은 기록하는 쪽(watch)이 쓰지 않는 칸이라 기록 중인 묶음에도 붙일 수 있다
  const NAME_MAX = 40;
  function renameBatch(b) {
    const old = b.name || "";
    return dialog(`묶음 ${b.id} 이름 바꾸기`, {
      ok: "저장",
      fields: [{ name: "name", label: "이름", value: old, max: NAME_MAX, hint: `${NAME_MAX}자까지. 비우면 이름을 지우고 번호로만 보입니다.` }],
      submit: (v) => (v.name.trim() === old ? Promise.resolve(null) : call("batch.name", { batch: b.id, name: v.name })),
    });
  }

  async function attachTablet(res) {
    const b = res.batch;
    let known = [];
    try {
      known = (await api().tablets(res.league)).tablets;
    } catch (err) {
      known = [];
    }
    const options = [["", "(아래에 원문 붙여 넣기)"]].concat(known.map((t) => [t.id, `${t.name}${t.mods.length ? ` · ${t.mods.slice(0, 2).join(" / ")}` : ""}${t.batch_id ? ` (${label({ id: t.batch_id, name: t.batch_name })})` : ""}`]));
    return dialog(`${label(b)}에 서판 붙이기`, {
      text: "전에 등록한 서판을 고르거나, 게임에서 서판에 마우스를 올리고 Ctrl+C로 복사한 원문을 붙여 넣습니다.",
      ok: "붙이기",
      fields: [
        { name: "tablet", label: "등록한 서판", options, value: known.length ? known[0].id : "" },
        { name: "text", label: "서판 원문(위에서 '붙여 넣기'를 골랐을 때)", rows: 6 },
      ],
      submit: (v) => call("tablet.attach", v.tablet ? { batch: b.id, tablet: v.tablet } : { batch: b.id, text: v.text }),
    });
  }

  // 사망 표시를 켜고 끈다: 누르면 바로(되돌리기는 알림 줄)
  const diedButton = (r) => button(r.died ? "사망 표시 지우기" : "사망으로 표시", () => call("run.died", { run: r.id, died: !r.died }));

  function runView(res) {
    const r = res.run;
    const { slot, rewards, batch, siblings } = ctx;
    if (batch.status === "open") { slot.append(lockedNote(OPEN_NOTE)); return; }
    if (r.status === "active") { slot.append(lockedNote("맵 안에 있는 판은 고치지 않습니다.")); return; }
    const secs = button("맵 시간 고치기", () => dialog("맵 안에 있던 시간 고치기", {
      ok: "고치기",
      fields: [{ name: "seconds", label: "맵 안에 있던 시간", value: ctx.fmt.time(r.seconds), placeholder: "분:초 (예: 5:30) 또는 초" }],
      submit: (v) => call("run.seconds", { run: r.id, seconds: toSeconds(v.seconds) }),
    }));
    const others = siblings.filter((x) => x.id !== r.batch_id && x.status !== "open");
    const move = button("다른 묶음으로", () => dialog("다른 묶음으로 옮기기", {
      text: others.length ? "같은 리그의 닫힌 묶음으로 옮깁니다." : "옮길 수 있는 닫힌 묶음이 없습니다.",
      ok: "옮기기",
      fields: others.length ? [{ name: "batch", label: "옮길 묶음", options: others.slice().reverse().map((x) => [x.id, `${label(x)} · ${stamp(x.started_at)} · 판 ${x.run_count}`]) }] : [],
      submit: (v) => (v.batch ? call("run.move", { run: r.id, batch: v.batch }) : Promise.resolve(null)),
    }));
    move.disabled = move.disabled || !others.length;
    const del = button("판 삭제", () => deleteRun(r, `#/batch/${r.batch_id}`), "btn-danger");
    // 대가: 누르면 바로 바뀐다(되돌리기는 알림 줄). 지금 것은 눌린 채로 끈다
    const known = res.masters || [];
    const choices = [...known.map((m) => [m.id, m.name]), [null, "모름"]];
    if (r.master !== null && !known.some((m) => m.id === r.master)) choices.unshift([r.master, r.master]);     // 설정에서 뺀 대가
    const masters = h("span", { class: "edit-sub", role: "group", "aria-label": "이 판의 대가" }, h("span", { class: "muted small", text: "대가:" }),
      choices.map(([id, name]) => {
        const on = r.master === id;
        const pick = button(name, () => call("run.master", { run: r.id, master: id }), on ? "is-on" : null);
        pick.setAttribute("aria-pressed", String(on));
        pick.disabled = pick.disabled || on;
        return pick;
      }));
    slot.append(bar(secs, move, diedButton(r), del, masters));
    if (r.status === "completed" && res.rewards) rewards.append(rewardsBlock(res));
  }

  // 정리할 것: 최근에 고친 것 다섯과 되돌리기. 나머지는 [모두 보기]로 편집 기록 창에서
  const RECENT = 5;
  // 편집 기록 한 줄 끝: 되돌린 것과 되돌리지 않는 옛 기록이면 표시, 아니면 [되돌리기] 단추(make)
  function undoSlot(e, make) {
    if (e.undone_at) return h("span", { class: "tag", text: "되돌림" });
    // 2026-12-23에 뺀 단계(초반·후반)를 고친 옛 기록: 서버도 되돌리지 않는다
    if (e.op === "batch.phase") return h("span", { class: "tag", title: "단계는 이제 쓰지 않는 구분이라 되돌리지 않습니다. 통계에는 영향이 없습니다.", text: "쓰지 않음" });
    return make();
  }
  async function todoView() {
    const slot = ctx.slot;
    let edits;
    try {
      edits = (await api().edits()).edits;
    } catch (err) {
      slot.replaceChildren(h("p", { class: "sub", text: err.message }));
      return;
    }
    if (!edits.length) { slot.replaceChildren(h("p", { class: "sub", text: "고친 기록이 없습니다." })); return; }
    const all = button(edits.length > RECENT ? `모두 보기(${edits.length}개)` : "편집 기록 열기", showLog);
    slot.replaceChildren(h("ol", { class: "edit-log edit-recent" }, edits.slice(0, RECENT).map((e) => h("li", { class: e.undone_at ? "undone" : null },
      h("span", { class: "num muted", text: stamp(e.at) }), " ", h("span", { text: e.summary }),
      undoSlot(e, () => button("되돌리기", (ev) => undo(e.id, ev.currentTarget)))))), h("p", null, all));
  }

  function rewardName(w) {
    if (w.item_id) return w.name;
    return h("span", null, h("span", { class: "tag warn", text: "알아보지 못한 칸" }), w.guess ? h("span", { class: "muted", text: ` 후보 ${w.guess}` }) : null);
  }

  function rewardsBlock(res) {
    const r = res.run;
    const rows = res.rewards.slice().sort((a, c) => (a.item_id ? 1 : 0) - (c.item_id ? 1 : 0) || (a.name || "").localeCompare(c.name || ""));
    const add = button("보상 추가", () => dialog("보상 추가", {
      text: "poe.ninja 시세 항목에 있는 아이템만 넣습니다(골드, 레어 아이템 등은 넣지 않습니다).",
      ok: "넣기",
      extra: itemPicker(null),
      fields: [{ name: "count", label: "개수", type: "number", value: 1, min: 1 }],
      submit: (v) => call("reward.add", Object.assign({ run: r.id, count: v.count }, pickedItem(v))),
    }));
    const table = h("table", { class: "data edit-rewards" },
      h("caption", { class: "sr", text: "보상 줄" }),
      h("thead", null, h("tr", null, ["아이템", "개수", "칸", "", ""].map((t, i) => h("th", { scope: "col", class: i === 1 ? "num" : null, text: t })))),
      h("tbody", null, rows.map((w) => h("tr", null,
        h("td", null, rewardName(w)),
        h("td", { class: "num", text: w.count === null ? "모름" : ctx.fmt.int(w.count) }),
        h("td", { class: "muted small nowrap", title: "캡처에서 보상을 읽는 영역의 행·열", text: w.row >= 0 ? `${w.row + 1}행 ${w.col + 1}열${(w.rows || 1) * (w.cols || 1) > 1 ? ` (${w.cols}x${w.rows}칸)` : ""}` : "-" }),
        h("td", null, w.source === "manual" ? h("span", { class: "tag edited", text: "손으로 추가" }) : w.source === "edited" ? h("span", { class: "tag edited", text: "수정됨" })
          : w.remembered ? h("span", { class: "tag", title: "전에 같은 그림에 답한 아이템입니다. 틀렸으면 여기서 고치고, [정리할 것] → [답한 그림]에서 그 답을 지우세요.", text: "답한 그림" }) : null),
        h("td", { class: "edit-actions" },
          button(w.item_id ? "아이템 바꾸기" : "아이템 정하기", () => dialog(w.item_id ? "아이템 바꾸기" : "알아보지 못한 칸의 아이템 정하기", {
            text: w.row >= 0 ? `캡처의 ${w.row + 1}행 ${w.col + 1}열 칸입니다.` : null,
            ok: "정하기",
            extra: itemPicker(w.item_id ? w.name : w.guess && `후보 ${w.guess}`),
            fields: [{ name: "count", label: "개수", type: "number", value: w.count === null ? "" : w.count, min: 1 }],
            submit: (v) => call("reward.item", Object.assign({ reward: w.id, count: v.count }, pickedItem(v))),
          })),
          button("개수", () => dialog("개수 고치기", {
            ok: "고치기",
            fields: [{ name: "count", label: `${w.name || "알아보지 못한 칸"}의 개수`, type: "number", value: w.count === null ? "" : w.count, min: 1 }],
            submit: (v) => call("reward.count", { reward: w.id, count: v.count }),
          })),
          button("삭제", () => confirmDelete("보상 줄 삭제", `${w.name || "알아보지 못한 칸"} ${w.count === null ? "" : `${w.count}개`}를 이 판의 보상에서 지웁니다. 다시 분석해도 이 칸은 다시 채우지 않습니다.`,
            () => call("reward.delete", { reward: w.id })), "btn-danger"))))));
    return h("section", { class: "block" },
      h("div", { class: "block-head" }, h("h3", { text: "보상 줄 고치기" }),
        h("p", { class: "muted small", text: "캡처에서 읽은 줄과 손으로 넣은 줄입니다. 손으로 고친 줄은 다시 분석해도 바뀌지 않습니다." })),
      h("p", { class: "edit-add" }, add),
      rows.length ? h("div", { class: "table-wrap", tabindex: "0", role: "region", "aria-label": "보상 줄" }, table) : h("p", { class: "muted", text: "보상 줄이 없습니다." }));
  }

  // ---- 바닥줄: 편집 기록, 편집 끝내기

  async function showLog() {
    let edits = [];
    try {
      edits = (await api().edits()).edits;
    } catch (err) {
      showToast(err.message, null, "warn");
      return;
    }
    const list = edits.length ? h("ol", { class: "edit-log" }, edits.map((e) => h("li", { class: e.undone_at ? "undone" : null },
      h("span", { class: "num muted", text: stamp(e.at) }), " ", h("span", { text: e.summary }),
      undoSlot(e, () => {
        const b = mark(h("button", { type: "button", class: "btn btn-small", text: "되돌리기" }));
        b.addEventListener("click", async () => {
          b.closest("dialog").close();
          b.closest("dialog").remove();
          await undo(e.id, null);
        });
        return b;
      })))) : h("p", { class: "muted", text: "고친 기록이 없습니다." });
    return dialog("편집 기록", {
      text: "최근 것부터 200개. 나중에 고친 것부터 되돌려야 하는 경우가 있습니다(같은 것을 두 번 고쳤을 때).",
      ok: "닫기", view: true, extra: () => list, submit: async () => null,
    });
  }

  function footer() {
    const foot = document.getElementById("foot");
    if (!foot || foot.querySelector(".edit-foot")) return;
    const log = mark(h("button", { type: "button", class: "btn btn-small", text: "편집 기록" }));
    log.addEventListener("click", showLog);
    const stop = mark(h("button", { type: "button", class: "btn btn-small btn-quiet", text: "편집 끝내기" }));
    stop.addEventListener("click", async () => {
      try {
        const res = await api().shutdown();
        ended = true;
        dead(res.message);
      } catch (err) {
        dead(err.message);
      }
    });
    foot.append(h("p", { class: "edit-foot" }, log, " ", stop,
      h("span", { class: "muted small edit-foot-note", text: " 편집 서버는 이 화면을 닫으면 저절로 꺼집니다." })));
  }

  function dead(text) {
    alive = false;
    for (const b of document.querySelectorAll("[data-edit], .uk-actions button")) b.disabled = true;
    for (const x of document.querySelectorAll(".edit-foot-note")) x.hidden = true;      // 이미 꺼졌다
    showToast(text || window.TrackerAPI.SERVER_OFF, null, "warn");
  }

  const meta = (name) => {
    const el = document.querySelector(`meta[name="${name}"]`);
    return el ? el.getAttribute("content") : null;
  };

  // 서버에 한 번 물어본다. 닿으면 참, 꺼졌으면 거짓, 이미 묻는 중이면 그 답
  function check() {
    if (!checking) checking = look().finally(() => { checking = null; });
    return checking;
  }

  async function look() {
    const mine = meta("tracker-server");
    let res = null;
    try {
      res = await api().ping(PAGE, mine, document.visibilityState !== "hidden");
    } catch (err) {
      if (alive) dead(null);
      return false;
    }
    if (!mine || !res.server) return true;
    if (res.server !== mine || !alive) {        // 새 서버로 바뀌었거나, 끊겼다가 다시 응답한다
      if (res.server !== mine && /^#\//.test(res.view || "")) window.location.hash = res.view;
      window.location.reload();
      return true;
    }
    if (rev === null) rev = meta("tracker-rev");
    if (String(res.rev) !== rev) { rev = String(res.rev); stale = true; }
    if (stale) redraw();
    return true;
  }

  // 바뀐 기록을 다시 그린다. 사용자가 적거나 고르는 중이면 두었다가 다음 확인 때 다시 본다
  function redraw() {
    if (document.visibilityState === "hidden" || document.querySelector("dialog[open]")) return;
    if (/^(INPUT|SELECT|TEXTAREA)$/.test((document.activeElement || {}).tagName || "")) return;
    stale = false;
    if (shown === "unknown" || shown === "glyphs") ctx.forget();     // 고른 칸과 적은 답을 지우지 않는다. 다음 화면부터 새 기록
    else ctx.reload();
  }

  function refreshButton() {
    const btn = document.getElementById("refresh");
    if (!btn) return;
    btn.hidden = false;
    btn.addEventListener("click", async () => {
      await check();
      if (alive) { stale = false; await ctx.reload(); }
    });
  }

  function heartbeat() {
    refreshButton();
    check();
    setInterval(() => { if (!ended) check(); }, PING_MS);   // 끊긴 뒤에도 본다. 새 서버가 떴으면 이 창을 이어 쓴다
    window.addEventListener("focus", check);
    window.TrackerAPI.onLost(() => { if (alive) check(); });    // 요청 하나가 닿지 못했다. 정말 꺼졌는지 바로 확인한다
    document.addEventListener("visibilitychange", () => { if (document.visibilityState !== "hidden") check(); });
    window.addEventListener("pagehide", () => { if (alive) api().bye(PAGE); });
  }

  let started = false;
  window.TrackerEdit = Object.freeze({
    decorate(view, res, c) {
      ctx = c;
      shown = view;
      if (!started) { started = true; footer(); heartbeat(); }
      settle();
      if (!api()) return;
      if (view === "batches") batchesView(res);
      else if (view === "batch") batchView(res);
      else if (view === "run") runView(res);
      else if (view === "todo") todoView();
    },
    /** 서버에 닿는지 지금 확인한다(Promise: 꺼졌으면 거짓). 아직 화면을 그린 적이 없으면 확인하지 않고 참 */
    check: () => (started ? check() : Promise.resolve(true)),
    /** 화면을 decorate 없이 바꿨을 때: 꺼졌다는 안내가 두 번 보이지 않게 맞춘다 */
    settle,
    /** 편집 서버가 응답하는지(꺼졌으면 다른 화면도 고치기 단추를 내놓지 않는다) */
    alive: () => alive,
    /** 서버에 무엇을 시키는 단추에 단다: 서버가 꺼지면 눌리지 않는다. 그 단추를 돌려준다 */
    mark,
    /** 다른 화면이 쓰는 대화 상자(위 dialog). 화면을 그린 뒤(decorate)에만 */
    dialog: (title, opts) => dialog(title, opts),
    /** 고친 뒤의 알림 줄. editId(또는 되돌리는 함수)가 있으면 [되돌리기](되돌린 뒤 지금 화면을 다시 그린다) */
    notify(text, editId) {
      if (ctx) showToast(text, editId);
    },
    /** [사망] 목록의 한 줄(deaths-view.js)에 붙일 단추들. 사망한 판만 온다 */
    deathActions(r, c) {
      ctx = c;
      if (!api()) return [];
      const undied = diedButton(Object.assign({}, r, { died: true }));
      undied.setAttribute("aria-label", `${r.area_name || r.area} 사망 표시 지우기`);
      return [undied, rowButton(`${r.area_name || r.area} 판 삭제`, () => deleteRun(r, null))];
    },
    /** 고른 묶음의 제목 옆 [이름 바꾸기]. 붙이지 않을 화면이면 null */
    nameButton(b, c) {
      ctx = c;
      return api() ? button("이름 바꾸기", () => renameBatch(b), "btn-quiet") : null;
    },
    // 목록 카드·판 줄 끝: (줄) -> [삭제] 단추나 null. 붙이지 않을 화면이면 null. 지금 고른 묶음을 지우면 기록의 첫 묶음으로,
    // 고른 판을 지우면 그 묶음으로 간다(지운 것의 주소에 남아 '찾는 기록이 없습니다'가 되지 않게).
    // 기록 중인 묶음과 맵 안의 판에는 단추를 두지 않는다(고치기 단추와 같은 규칙, 서버도 거절한다)
    rowAction(view, res, c) {
      ctx = c;
      if (!api()) return null;
      if (view === "batches") {
        return (b) => (b.status === "open" ? null
          : rowButton(`${label(b)} 삭제`, () => deleteBatch(b, b.run_count + b.skipped_count + b.unanalyzed_runs,
            c.selected().batch === b.id ? c.recordsHref(res.league) : null)));
      }
      if (view === "batch") {
        if (res.batch.status === "open") return null;
        return (r) => (r.status === "active" ? null : rowButton(`판 ${r.number} 삭제`, () => deleteRun(r, c.selected().run === r.id ? `#/batch/${res.batch.id}` : null)));
      }
      return null;
    },
  });
})();
