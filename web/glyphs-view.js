/* 숫자 알려 주기(#/glyphs): 칸 왼쪽 위의 개수를 읽을 숫자 모양을 이 PC의 캡처로 익힌다. 사용자 결정 2026-12-11, 2026-12-24.
 *
 * 흐름(편집 서버로 열었을 때만, api.editing). 화면을 새로 캡처하지 않는다.
 * 1. 첫 화면: 왜 하는지와 칸 하나의 예.
 * 2. 한 칸씩 묻기: 아직 모르는 모양이 가장 많이 든 칸부터(plan). 0~9를 두 칸씩 봤거나, 남은 숫자가 있을 만한 칸이 없으면 끝낸다.
 * 3. 서버가 익히고(tracker/marks_learn.py make) 답한 칸을 다시 읽어 본다. 잘못 친 것 같은 칸(doubts)만 되묻는다.
 *    저장되면 서버가 미룬 캡처의 계산을 따로 프로세스로 띄우고, 화면은 도는 동안만 진행을 묻는다.
 * 숫자가 다 모이지 않아도 저장한다. 없는 숫자가 든 칸은 '모름'이 된다.
 * 칸 크기(px), 만든 모양, 모양 없이 분석, 지우기는 맨 아래 [자세히] 안에만 둔다.
 * 화면에 넣는 글자는 모두 textContent로 넣는다.
 */
(function () {
  "use strict";

  const TITLE = "숫자 알려 주기";
  const DIGITS = "0123456789".split("");
  const POLL_MS = 1000;           // 계산이 도는 동안만
  const GIVE_UP = 2;              // 같은 모양을 이만큼 건너뛰면 더 묻지 않는다(한 자리에만 나온 모양은 한 번)
  const LONE_TRIES = 2;           // 얻은 것 없이 이만큼 물었으면, 한 자리에만 나온 모양뿐인 칸은 더 묻지 않는다
  const TRIES = 4;                // 얻은 것 없이 이만큼 물었으면 남은 숫자는 캡처에 없는 것으로 본다

  const key = (c) => `${c.capture_id}|${c.row}|${c.col}`;
  // answers: 칸 -> {count, sure, before}. sure: 되물었을 때 확인한 답(저장되어 다음에도 묻지 않는다). before: 이번에 친 것이 아니라 전에 저장한 답.
  // settled: 서버가 이미 익히는 데 쓴 답(무엇을 익혔는지는 learned가 안다). learned: 이번에 저장해 익힌 숫자들(저장하기 전에는 null)
  // wasted: 저장하기 전까지 물었지만 얻은 것이 없던 칸 수. trail: 물어본 차례(이전 칸으로 돌아갈 때). fresh: 전에 익힌 것을 버리고 처음부터
  const blank = () => ({ cell: null, step: "intro", answers: new Map(), skipped: new Set(), trail: [], at: null, fresh: false, result: null, doubt: 0, learned: null, wasted: 0 });
  let state = blank();

  // ---- 무엇을 물을지

  // 서버가 익힌 숫자
  const taught = (res) => state.learned || (state.fresh ? [] : res.learned);

  // 숫자를 가르치는 답: 아직 서버에 보내지 않았고, 보이는 조각보다 자릿수가 적지 않다(411을 41로 친 것은 4도 1도 가르치지 못한다)
  const teaches = (a) => !a.settled && !(a.cell.shapes && a.count.length < a.cell.shapes.length);

  // 이미 익힌 숫자(전에 익힌 것과 이번에 친 것)
  function learned(res) {
    const out = new Set(taught(res));
    for (const a of state.answers.values()) if (teaches(a)) for (const ch of a.count) out.add(ch);
    return out;
  }

  // 숫자마다 두 칸에서 본다: 한 칸에서만 보면 잘못 친 것을 알아낼 길이 없다(두 칸이면 모양이 서로 어긋나 서버가 되묻는다)
  const TWICE = 2;

  // 물었지만 얻은 것이 없는 칸 수: 건너뛰었거나, 친 숫자를 모두 이미 두 칸에서 본 칸
  function futile(res) {
    const seen = new Map([...taught(res)].map((d) => [d, TWICE]));
    let n = state.wasted;
    for (const c of state.trail) {
      const a = state.answers.get(key(c)), digits = a && teaches(a) ? [...new Set(a.count)] : [];
      if (!digits.some((d) => (seen.get(d) || 0) < TWICE)) n += 1;
      for (const d of digits) seen.set(d, (seen.get(d) || 0) + 1);
    }
    return n;
  }

  // 다음에 물을 칸과 앞으로 물을 칸 수 어림. 아직 모르는 모양이 많은 칸부터, 그다음은 한 번만 본 숫자가 든 칸.
  // 같으면 다른 칸에도 자주 나오는 모양이 든 칸(아이콘 조각은 한 번만 나온다). 자주: 나온 자리의 수. 같은 아이템이 캡처마다
  // 같은 자리에 있으면 한 번으로 센다.
  // 남은 숫자가 있을 만한 칸이 없으면 next가 null이다: 물어도 얻는 것이 없었으면(wasted) 의심스러운 칸(doubtful)부터 뺀다
  function plan(res) {
    const known = learned(res), missing = DIGITS.filter((d) => !known.has(d));
    const seen = new Map(), name = new Map(), passed = new Map(), often = new Map();
    const add = (map, k) => map.set(k, (map.get(k) || 0) + 1);
    const spots = new Map();
    for (const d of taught(res)) seen.set(d, TWICE);
    for (const a of state.answers.values()) if (teaches(a)) for (const d of new Set(a.count)) add(seen, d);
    for (const c of res.cells) {
      const a = state.answers.get(key(c));
      for (const s of c.shapes) spots.set(s, (spots.get(s) || new Set()).add(`${c.row}|${c.col}`));
      // 조각이 숫자보다 적으면(글자가 닿음) 어느 조각이 무슨 숫자인지 몰라 물어본 것으로만 친다. 많으면 잘못 친 답이라 그 모양을 다른 칸에서 묻는다
      if (a) c.shapes.forEach((s, i) => { if (a.count.length === c.shapes.length) name.set(s, a.count[i]); else if (a.count.length > c.shapes.length) passed.set(s, GIVE_UP); });
      else if (state.skipped.has(key(c))) new Set(c.shapes).forEach((s) => add(passed, s));
    }
    for (const [s, at] of spots) often.set(s, at.size);
    const id = (s) => name.get(s) || s;
    // 숫자끼리 닿아 한 조각이 된 모양. 대개 아는 숫자들이라 나중에 묻는다
    const wide = new Set(res.wide);
    const lone = (s) => often.get(s) < 2 && !name.has(s) && !wide.has(s);
    const doubtful = (c) => c.shapes.every(lone);       // 옆에 아는 숫자나 자주 나오는 모양이 있으면 숫자다
    const guessed = new Set();      // guessed: 앞으로 물을 칸 수를 어림할 때, 새 숫자일 것으로 친 모양
    let wasted = futile(res);
    const need = (s) => {
      const n = seen.get(id(s)) || 0;
      if (n) return n < TWICE ? 0.5 : 0;
      if (missing.length <= guessed.size || wasted >= TRIES || (passed.get(s) || 0) >= (lone(s) ? 1 : GIVE_UP)) return 0;
      return wide.has(s) ? 0.1 : 1;
    };
    const asked = new Set([...state.answers.keys(), ...state.skipped]);
    const pick = () => {
      let found = null, top = 0;
      for (const c of res.cells) {
        if (asked.has(key(c)) || (wasted >= LONE_TRIES && doubtful(c))) continue;
        const useful = [...new Set(c.shapes)].filter(need);
        if (!useful.length) continue;
        const score = useful.reduce((n, s) => n + need(s), 0) + 0.1 * useful.reduce((n, s) => n + Math.min(often.get(s), 5), 0) / useful.length;
        if (score > top) { top = score; found = c; }
      }
      return found;
    };
    const next = pick(), most = TWICE * missing.length + DIGITS.filter((d) => seen.get(d) === 1).length;
    let left = 0;
    for (let c = next; c && left < most; c = pick()) {
      left += 1;
      asked.add(key(c));
      if (c.shapes.every((s) => need(s) < 0.5)) wasted += 1;
      for (const k of new Set(c.shapes.map(id))) {
        if (typeof k === "number" && !seen.has(k) && !wide.has(k)) guessed.add(k);      // 이름 없는 모양 하나를 남은 숫자 하나로 친다
        add(seen, k);
      }
    }
    return { next, left, missing };
  }

  // ---- 화면

  async function render(ctx) {
    const { h } = ctx;
    const editing = ctx.api.editing && window.TrackerEdit && window.TrackerEdit.alive() ? ctx.api.editing : null;
    window.TrackerAPI.title(TITLE);
    const head = h("div", { class: "view-head" }, ctx.todoLink(), h("h2", { tabindex: "-1", text: TITLE }));
    const status = await ctx.api.marks();
    if (!ctx.alive()) return;
    if (!editing) {
      ctx.main.replaceChildren(head, h("p", { class: "notice warn server-off", text: ctx.api.mode === "http"
        ? window.TrackerAPI.SERVER_OFF : "이 화면은 보기만 합니다. 오버레이의 [통계]로 연 화면에서 할 수 있습니다." }));
      return;
    }
    ctx.main.replaceChildren(head, h("p", { class: "muted", role: "status", text: "캡처에서 숫자가 찍힌 칸을 찾는 중입니다… (몇 초)" }));
    let res;
    try {
      res = await editing.marksCells(state.cell || undefined);
    } catch (err) {
      if (ctx.alive()) ctx.main.replaceChildren(head, h("p", { class: "notice crit", text: err.message }));
      return;
    }
    if (!ctx.alive()) return;
    if (state.cell !== res.cell || state.step === "intro") {
      state = Object.assign(blank(), { cell: res.cell });
      load(res);
    }
    const stage = h("div", { class: "teach" });
    const more = h("details", { class: "teach-more" }, h("summary", { text: "자세히" }));
    const view = { ctx, h, editing, res, stage, more, status };
    ctx.main.replaceChildren(head, stage, more);
    details(view);
    show(view);
  }

  function load(res) {
    for (const a of res.answers || []) if (a.count) state.answers.set(key(a), { count: String(a.count), sure: a.sure === true, before: true, settled: true, cell: a });
  }

  function show(v) {
    const steps = { intro, ask, saving, doubt, done };
    v.stage.replaceChildren(...steps[state.step](v).filter(Boolean));
    const focus = v.stage.querySelector("input") || v.stage.querySelector(".btn-primary");
    if (focus && state.step !== "intro") focus.focus();
  }

  function go(v, step) {
    state.step = step;
    show(v);
  }

  const button = (v, text, onclick, cls) => v.h("button", { type: "button", class: cls || "btn", text, onclick });

  // ---- A. 첫 화면

  function intro(v) {
    const { h, res } = v;
    if (res.cell === null || res.cell === undefined || (!res.cells.length && !res.learned.length)) {
      return [v.ctx.parts.emptyState(res.scanned ? "캡처에서 숫자가 찍힌 칸을 찾지 못했습니다." : "아직 캡처가 없습니다.",
        "맵을 몇 판 돌고 나와 F3으로 보상을 캡처한 뒤 다시 여세요. 여러 개씩 겹치는 아이템(화폐 등)이 있으면 좋습니다.")];
    }
    const { next, left, missing } = plan(res);
    const know = res.learned.length > 0;
    const start = (fresh) => {
      if (fresh) Object.assign(state, { fresh: true, answers: new Map() });
      ask1(v);
    };
    if (res.source === "program" || (know && !missing.length)) {
      return [h("p", { class: "teach-lead", text: "숫자를 이미 다 익혔습니다. 더 할 일이 없습니다." }),
        h("p", { class: "muted", text: "해상도를 바꿨거나 개수를 자주 틀리면 처음부터 다시 알려 주세요." }),
        res.cells.length ? h("div", { class: "toolbar" }, button(v, "처음부터 다시 알려 주기", () => start(true))) : null];
    }
    if (know && !next) {
      return [h("p", { class: "teach-lead", text: `${list(missing)}만 아직 모릅니다.` }),
        h("p", { text: "그 숫자가 찍힌 칸을 아직 캡처에서 찾지 못했습니다. 나오면 요약 화면에서 알려 드립니다. 지금은 할 일이 없습니다." }),
        h("div", { class: "toolbar" }, button(v, "처음부터 다시 알려 주기", () => start(true)))];
    }
    return [h("p", { class: "teach-once", text: know ? "거의 다 됐습니다" : "처음 한 번만" }),
      h("p", { class: "teach-lead", text: know ? `숫자 ${missing.length}개(${missing.join(", ")})만 더 알려 주세요. 알려 주시면 그 숫자 때문에 '모름'이던 칸을 다시 읽습니다.`
        : "프로그램은 아이템이 무엇인지는 알아보지만, 몇 개인지는 아직 못 읽습니다. 칸 왼쪽 위에 찍힌 숫자가 어떻게 생겼는지 한 번만 알려 주세요. 그다음부터는 알아서 읽습니다." }),
      next ? h("div", { class: "teach-example" }, picture(v, next, 4),
        h("p", { text: "노란 테두리 안의 숫자. 보이는 숫자를 그대로 치면 됩니다." })) : null,
      h("p", { text: `${res.waiting ? `캡처 ${v.ctx.fmt.int(res.waiting)}장이 계산을 기다리고 있습니다. ` : ""}칸 ${left}개쯤, 1~2분이면 끝납니다.` }),
      h("div", { class: "toolbar" }, button(v, "시작하기", () => start(false), "btn btn-primary")),
      h("p", { class: "muted small", text: "왜 직접 알려 줘야 하나요? 숫자 모양은 게임 화면에서 나온 것이라 프로그램에 넣어 나눠 주지 않습니다. 해상도에 따라 모양도 달라서 "
        + "이 PC의 화면으로 익힙니다. 해상도를 바꾸기 전에는 다시 할 일이 없습니다." })];
  }

  // ---- B. 한 칸씩 묻기

  function ask1(v) {
    state.at = plan(v.res).next;
    if (state.at) go(v, "ask");
    else if (state.answers.size) save(v);
    else go(v, "done");
  }

  function ask(v) {
    const { h, res } = v;
    const c = state.at, { left, missing } = plan(res), known = learned(res);
    const back = state.trail.length > 0;
    const old = state.answers.get(key(c));
    const input = h("input", { id: "teach-input", type: "text", inputmode: "numeric", autocomplete: "off", spellcheck: "false", maxlength: "4",
      class: "teach-input" });
    input.value = old ? old.count : "";
    const hint = h("p", { class: "small teach-hint", role: "status", "aria-live": "polite" });
    const next = () => {
      const count = input.value.trim();
      if (!/^[1-9][0-9]{0,3}$/.test(count)) {
        hint.textContent = count ? "보이는 숫자만 치세요(1~9999)." : "숫자를 치거나, 안 보이면 [숫자가 없거나 잘 안 보여요]를 누르세요.";
        input.focus();
        return;
      }
      state.answers.set(key(c), { count, sure: false, cell: c });
      state.skipped.delete(key(c));
      state.trail.push(c);
      ask1(v);
    };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); next(); } });
    return [h("p", { class: "teach-count", text: `${state.trail.length + 1}번째 칸${left > 1 ? ` · 앞으로 ${left - 1}칸쯤` : " · 마지막 칸"}` }),
      h("div", { class: "teach-ask" }, picture(v, c, 6),
        h("div", { class: "teach-form" },
          h("label", { for: "teach-input", class: "teach-q", text: "노란 테두리 안의 숫자는?" }), input, hint,
          h("div", { class: "toolbar" }, button(v, "다음 (Enter)", next, "btn btn-primary"),
            button(v, "숫자가 없거나 잘 안 보여요", () => {
              state.answers.delete(key(c));
              state.skipped.add(key(c));
              state.trail.push(c);
              ask1(v);
            })),
          h("div", { class: "toolbar" }, back ? button(v, "이전 칸", () => { state.at = state.trail.pop(); state.skipped.delete(key(state.at)); show(v); }, "btn btn-quiet btn-small") : null,
            state.answers.size ? button(v, "여기까지만 하고 계산하기", () => save(v), "btn btn-quiet btn-small") : null))),
      h("div", { class: "teach-digits" }, h("span", { class: "muted small", text: "지금까지 익힌 숫자" }),
        h("ul", null, DIGITS.map((d) => h("li", { class: known.has(d) ? "is-known" : null, "aria-label": `${d} ${known.has(d) ? "익힘" : "아직"}`, text: d })))),
      missing.length && known.size ? h("p", { class: "muted small", text: `${list(missing)} 남았습니다. 남은 숫자가 있을 만한 칸을 먼저 보여 드립니다.` })
        : !missing.length ? h("p", { class: "muted small", text: "0부터 9까지 다 나왔습니다. 잘못 친 것이 없는지 보려고 한 번만 나온 숫자를 한 칸씩 더 봅니다." }) : null];
  }

  // "7, 8, 9가" / "3이": 받침에 맞춰
  const list = (digits) => `${digits.join(", ")}${"013678".includes(digits[digits.length - 1]) ? "이" : "가"}`;
  const topic = (digits) => `${digits.join(", ")}${"013678".includes(digits[digits.length - 1]) ? "은" : "는"}`;
  const and = (digits) => digits.join(", ");

  // ---- 익히기

  async function save(v) {
    go(v, "saving");
    const answers = [...state.answers.values()].map((a) => ({ capture_id: a.cell.capture_id, row: a.cell.row, col: a.cell.col, count: a.count, sure: a.sure }));
    try {
      state.result = await v.editing.marksMake(state.cell, answers, state.fresh);
    } catch (err) {
      state.result = { error: err.message };
    }
    state.doubt = 0;
    if (state.result.saved) {
      // 이제부터 아는 숫자는 서버가 익힌 것이다. 믿지 못해 쓰지 않은 답의 숫자는 다른 칸에서 다시 묻는다
      state.wasted = futile(v.res);
      state.trail = [];
      state.learned = DIGITS.filter((d) => !state.result.missing.includes(d));
      for (const a of state.answers.values()) a.settled = true;
      if (v.ctx.forget) v.ctx.forget();     // 다른 화면의 안내도 다시 받게
      try { v.status = await v.ctx.api.marks(); } catch (err) { /* 상태 표만 옛것으로 남는다 */ }
    }
    if (!v.ctx.alive()) return;
    go(v, (state.result.doubts || []).length ? "doubt" : "done");
    details(v);
  }

  const saving = (v) => [v.h("p", { class: "teach-lead", role: "status", text: "알려 주신 숫자를 익히는 중입니다…" })];

  // 잘못 친 것 같은 칸만 다시 보여 준다
  function doubt(v) {
    const { h } = v;
    const d = state.result.doubts[state.doubt];
    const c = v.res.cells.find((x) => key(x) === key(d)) || d;
    const a = state.answers.get(key(d));
    const on = () => {
      state.doubt += 1;
      if (state.doubt < state.result.doubts.length) show(v);
      else save(v);
    };
    const input = h("input", { id: "teach-input", type: "text", inputmode: "numeric", autocomplete: "off", maxlength: "4", class: "teach-input" });
    input.value = a.count;
    const fix = () => {
      const count = input.value.trim();
      if (!/^[1-9][0-9]{0,3}$/.test(count)) { input.focus(); return; }
      a.count = count;
      a.sure = true;        // 다시 보고 친 것이다. 두 번 묻지 않는다
      a.before = false;
      on();
    };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); fix(); } });
    // 전에 저장한 답의 칸은 이번에 찾은 칸에 없을 수 있다(오래된 캡처). 그때는 테두리 없이 칸만 보인다
    const form = h("div", { class: "teach-form", hidden: true },
      h("label", { for: "teach-input", class: "teach-q", text: c.box ? "노란 테두리 안의 숫자는?" : "칸 왼쪽 위의 숫자는?" }), input,
      h("div", { class: "toolbar" }, button(v, "다음 (Enter)", fix, "btn btn-primary")));
    const choice = h("div", { class: "toolbar" },
      button(v, `${josa(d.answer)} 맞아요`, () => { a.sure = true; on(); }, "btn btn-primary"),
      button(v, "고칠게요", () => { form.hidden = false; choice.hidden = true; input.focus(); input.select && input.select(); }));
    const said = `${d.answer}${"013678".includes(d.answer.slice(-1)) ? "이라고" : "라고"}`;
    // read가 없으면 무슨 숫자인지는 몰라도 자릿수가 다르게 보인 것이다. seen: 보이는 숫자의 수(0이면 더 많은데 몇인지 모름)
    const looks = d.read ? `${d.read}처럼 보입니다` : d.seen ? `숫자가 ${d.seen}개로 보입니다` : "숫자가 더 많아 보입니다";
    return [h("p", { class: "teach-count", text: "한 번만 더 봐 주세요" }),
      h("div", { class: "teach-ask" }, picture(v, c, 6), h("div", { class: "teach-form" },
        // 자리가 모자라면 문장 사이에서만 줄을 바꾼다(style.css .teach-q span)
        h("p", { class: "teach-q" }, h("span", { text: a.before ? `전에 ${said} 알려 주셨는데 ${looks}.` : `${said} 치셨는데 ${looks}.` }),
          " ", h("span", { text: a.before ? "맞게 알려 주셨나요?" : "맞게 치셨나요?" })), choice, form))];
  }
  const josa = (n) => `${n}${"013678".includes(String(n).slice(-1)) ? "이" : "가"}`;

  // ---- C. 끝났을 때

  function done(v) {
    const { h } = v, r = state.result;
    if (!r || r.error || !r.saved) {
      return [h("p", { class: "notice warn", text: r && r.error ? r.error
        : "아직 숫자를 하나도 익히지 못했습니다. 배경이 어두운 칸의 숫자를 몇 개 더 알려 주시거나, 보상을 몇 번 더 캡처한 뒤 다시 해 주세요." }),
      h("div", { class: "toolbar" }, button(v, "처음부터 다시", () => { state = Object.assign(blank(), { cell: state.cell, fresh: true }); show(v); }))];
    }
    const work = h("p", { class: "teach-lead", role: "status", "aria-live": "polite", text: "숫자를 익혔습니다. 캡처를 계산하는 중입니다…" });
    const see = h("a", { class: "btn btn-primary", href: "#/", text: "결과 보기", hidden: true });
    follow(v, work, see);
    const more = r.missing.length > 0 && plan(v.res).next;
    const why = r.dropped.length || r.unusable.length ? "아직 익히지 못했습니다" : "캡처에서 아직 찾지 못했습니다";
    const holds = `${and(r.missing)}${r.missing.length > 1 ? " 가운데 하나라도" : josa(r.missing[0] || "").slice(1)} 든 칸은 그때까지 '모름'으로 둡니다.`;
    return [work,
      r.missing.length ? h("p", { text: `${topic(r.missing)} ${why}. ${more ? `아직 묻지 않은 칸이 캡처에 있습니다. 그런 칸을 더 알려 주시면 익힙니다. ${holds}`
        : `${holds} 나중에 나오면 요약 화면에서 알려 드립니다.`}` })
        : h("p", { text: "0부터 9까지 다 익혔습니다. 다음 캡처부터는 알아서 읽습니다." }),
      h("div", { class: "toolbar" }, see, more ? button(v, "숫자 더 알려 주기", () => ask1(v)) : null)];
  }

  async function follow(v, line, see) {
    const int = v.ctx.fmt.int;
    for (;;) {
      let w;
      try {
        w = await v.editing.marksWork();
      } catch (err) {
        w = { state: "failed" };
      }
      if (!v.ctx.alive() || state.step !== "done") return;
      if (w.state === "running") {
        if (w.total) line.textContent = `숫자를 익혔습니다. 캡처를 계산하는 중입니다… ${int(w.done)}/${int(w.total)}장`;
        await new Promise((r) => setTimeout(r, POLL_MS));
        continue;
      }
      if (v.ctx.forget) v.ctx.forget();
      see.hidden = false;
      const n = w.captures || 0, again = w.again || 0;
      line.textContent = w.state === "done"
        ? `다 됐습니다. ${n ? `캡처 ${int(n)}장을 계산했습니다.` : again ? `전에 읽지 못한 칸을 캡처 ${int(again)}장에서 다시 읽었습니다.` : "기다리던 캡처는 없습니다."}`
        : w.state === "map" ? "숫자를 익혔습니다. 지금은 맵 안이라 계산을 미룹니다. 은신처에서 [통계]를 누르면 계산합니다."
          : w.state === "data" ? "숫자를 익혔습니다. 아이템 데이터를 아직 받지 못해 계산을 미룹니다. 다 받은 뒤 [통계]를 누르면 계산합니다."
            : w.state === "idle" ? "숫자를 익혔습니다. 은신처에서 [통계]를 누르면 계산합니다."
              : "숫자를 익혔습니다. 다만 캡처를 계산하지 못했습니다. 은신처에서 [통계]를 누르면 다시 계산합니다.";
      return;
    }
  }

  // ---- 그림: 칸 전체를 키우고 숫자 자리에 노란 테두리

  function picture(v, c, zoom) {
    const box = crop(v.h, v.res.captures[String(c.capture_id)], c, [0, 0, v.res.cell, v.res.cell], zoom, "숫자가 찍힌 칸");
    if (c.box) {
      const [x0, y0, x1, y1] = c.box, frame = v.h("span", { class: "teach-frame", "aria-hidden": "true" });
      for (const [name, n] of [["left", x0 - 1], ["top", y0 - 1], ["width", x1 - x0 + 2], ["height", y1 - y0 + 2]]) frame.style.setProperty(name, `${n * zoom}px`);
      box.append(frame);
    }
    return box;
  }

  // 캡처 이미지에서 칸의 일부(area: 칸 기준 [x0, y0, x1, y1])를 zoom배로 보인다(브라우저가 이미지를 키워 그릴 뿐)
  function crop(h, cap, c, area, zoom, label) {
    const box = h("span", { class: "glyph-crop", role: "img", "aria-label": label });
    const [x0, y0, x1, y1] = area;
    box.style.setProperty("width", `${(x1 - x0) * zoom}px`);
    box.style.setProperty("height", `${(y1 - y0) * zoom}px`);
    const none = () => { box.replaceChildren(); box.classList.add("is-missing"); box.textContent = "그림 없음"; };
    if (!cap) { none(); return box; }
    const g = cap.grid;
    const cx = Math.round(g.x + c.col * g.pitch), cy = Math.round(g.y + c.row * g.pitch);
    const img = h("img", { src: cap.image_url, alt: "", decoding: "async", width: String(cap.width * zoom), height: String(cap.height * zoom) });
    img.style.setProperty("left", `${-(cx + x0) * zoom}px`);
    img.style.setProperty("top", `${-(cy + y0) * zoom}px`);
    img.addEventListener("error", none);
    box.append(img);
    return box;
  }

  // ---- [자세히]: 칸 크기별 상태, 만든 모양, 지우기, 모양 없이 분석

  function details(v) {
    const { h, res } = v, r = state.result && state.result.saved ? state.result : null;
    const parts = [statusBlock(v.ctx, v.status), ...withoutBlocks(v.ctx, v.editing, v.status)];
    if (r) parts.push(madeBlock(v, r));
    if (res.source === "data") {
      const msg = h("p", { class: "small", role: "status" });
      parts.push(h("div", { class: "toolbar" }, window.TrackerEdit.mark(button(v, "익힌 숫자 지우기", async () => {
        if (!window.confirm("이 PC에서 익힌 숫자를 지울까요? 지운 뒤에 찍는 캡처는 숫자를 다시 알려 줄 때까지 계산을 미룹니다.")) return;
        try {
          const out = await v.editing.marksDelete(res.cell);
          if (window.TrackerEdit) window.TrackerEdit.notify(out.message, null);
          if (v.ctx.forget) v.ctx.forget();
          state = blank();
          await render(v.ctx);
        } catch (err) {
          msg.textContent = err.message;
        }
      }, "btn btn-danger btn-small")), msg));
    }
    v.more.replaceChildren(v.more.firstChild, ...parts);
  }

  function madeBlock(v, r) {
    const { h } = v, int = v.ctx.fmt.int, n = r.answered;
    const box = h("section", { class: "block", "aria-label": "익힌 숫자" }, h("div", { class: "block-head" }, h("h3", { text: "익힌 숫자" })),
      h("p", { class: "small", text: `알려 준 칸을 다시 읽으니 ${int(n.same)}칸은 같았고 ${int(n.unknown)}칸은 모름입니다.`
        + (r.dropped.length ? ` ${and(r.dropped)}은(는) 칸마다 모양이 달라 보여 이번에는 쓰지 않았습니다.` : "")
        + (r.careful ? " 숫자가 다 모이지 않았거나 확인이 덜 된 화면 크기라, 조금이라도 다르면 '모름'으로 둡니다." : "") }));
    if (r.unusable.length) {
      box.append(h("p", { class: "small", text: `쓰지 못한 칸 ${r.unusable.length}개` }),
        h("ul", { class: "glyph-list small" }, r.unusable.map((x) => h("li", { text: `캡처 #${x.capture_id} ${x.row + 1}행 ${x.col + 1}열 · ${x.why}` }))));
    }
    box.append(h("div", { class: "glyph-shapes" }, Object.entries(r.glyphs).map(([ch, rows]) =>
      h("figure", { class: "glyph-shape" }, h("figcaption", { text: `${ch} (${r.samples[ch] || "전에 익힘"})` }), h("pre", { text: rows.map((s) => s.replace(/\./g, "·")).join("\n") })))));
    if (r.others) {
      const grid = h("ul", { class: "glyph-others" });
      for (const x of r.others.cells) {
        grid.append(h("li", null, crop(h, v.res.captures[String(x.capture_id)], x, [0, 0, v.res.cell, Math.round(v.res.cell * 0.45)], 2, `캡처 #${x.capture_id} ${x.row + 1}행 ${x.col + 1}열의 숫자 자리`),
          h("span", { class: "small", text: x.count === null ? "모름" : String(x.count) })));
      }
      box.append(h("p", { class: "small", text: `알려 주지 않은 칸 ${int(r.others.read + r.others.unknown)}개를 읽은 결과입니다. ${int(r.others.unknown)}개는 모름입니다. 그림과 다르면 처음부터 다시 알려 주세요.` }), grid);
    }
    return box;
  }

  function statusBlock(ctx, status) {
    const { h } = ctx;
    const block = h("section", { class: "block", "aria-label": "칸 크기별 상태" },
      h("div", { class: "block-head" }, h("h3", { text: "칸 크기별 상태" })),
      h("p", { class: "muted small", text: "게임 해상도가 다르면 인벤토리 칸의 크기(px)가 다르고, 숫자도 따로 익힙니다." }));
    if (!status || !status.cells || !status.cells.length) return block;
    const source = (c) => (c.source === "data" ? `익힘${c.made_at ? ` (${c.made_at})` : ""}` : c.source === "program" ? "프로그램에 든 것"
      : c.without ? "모양 없이 분석" : "아직");
    block.append(h("div", { class: "table-wrap" }, h("table", { class: "data" }, h("caption", { class: "sr", text: "칸 크기별 상태" }),
      h("thead", null, h("tr", null, ["칸 크기", "숫자", "캡처", "기다리는 캡처"].map((t, i) => h("th", { scope: "col", class: i < 2 ? null : "num", text: t })))),
      h("tbody", null, status.cells.map((c) => h("tr", null, h("td", { text: `${c.cell}px${c.setting ? " (지금 설정)" : ""}` }), h("td", { text: source(c) }),
        h("td", { class: "num", text: ctx.fmt.int(c.captures) }), h("td", { class: "num", text: ctx.fmt.int(c.waiting) })))))));
    return block;
  }

  // 모양 없이 분석 (사용자 결정 2026-12-11: 미루되, 원하면 개수 모름으로 분석)
  // 통계 규칙(report.collect, webdata): 분석이 끝난 판의 맵 시간은 합계에 들고, 개수를 모르는 칸은 가치에서 빠진다
  const WITHOUT_VALUE = "값이 0으로 나옵니다. 개수를 적기 전까지 이 판들은 맵 시간만 들어가고 가치는 0으로 계산되어, 묶음의 시간당 가치와 옵션 비교가 실제보다 낮게 나옵니다.";
  const WITHOUT_WHAT = "아이템 종류만 알아보고 개수와 등급은 '모름'으로 남깁니다. 개수는 [정리할 것]의 '알아보지 못한 칸'에서 직접 적을 수 있습니다.";
  const WITHOUT_WHEN = "은신처에서 다음에 [통계]를 누를 때 분석합니다. 나중에 숫자를 알려 주면 이 설정은 꺼지고, 손대지 않은 모름 칸은 다시 읽습니다.";

  function withoutBlocks(ctx, editing, status) {
    const { h } = ctx;
    if (!status || !status.cells) return [];
    return status.cells.filter((c) => !c.source && c.captures).map((c) => {
      const msg = h("p", { class: "small", role: "status" });
      const btn = h("button", { type: "button", class: "btn btn-small", text: c.without ? "다시 미루기" : "모양 없이 분석" });
      if (window.TrackerEdit) window.TrackerEdit.mark(btn);
      btn.addEventListener("click", async () => {
        const on = !c.without;
        if (on && !window.confirm(`칸 ${c.cell}px의 캡처를 숫자를 읽지 않고 분석할까요?\n\n${WITHOUT_VALUE}\n\n${WITHOUT_WHAT}\n\n${WITHOUT_WHEN}`)) return;
        btn.disabled = true;
        try {
          await editing.marksWithout(c.cell, on);
        } catch (err) {
          btn.disabled = false;
          msg.textContent = err.message;
          return;
        }
        if (window.TrackerEdit) window.TrackerEdit.notify(on ? "숫자를 읽지 않고 분석합니다. 다음에 [통계]를 누를 때 합니다." : "새 캡처는 숫자를 알려 줄 때까지 다시 미룹니다.", null);
        if (ctx.forget) ctx.forget();
        render(ctx);
      });
      return h("section", { class: "block glyph-without", "aria-label": `칸 ${c.cell}px 모양 없이 분석` },
        h("div", { class: "block-head" }, h("h3", { text: `모양 없이 분석${c.without ? "하는 중" : ""} (칸 ${c.cell}px)` })),
        h("p", { class: "small tip-warn", text: WITHOUT_VALUE }), h("p", { class: "small", text: WITHOUT_WHAT }),
        h("p", { class: "muted small", text: WITHOUT_WHEN }), h("div", { class: "toolbar" }, btn, msg));
    });
  }

  window.TrackerViews = window.TrackerViews || {};
  window.TrackerViews.glyphs = { label: TITLE, menu: "todo", render, global: true };
})();
