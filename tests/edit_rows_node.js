/* web/edit.js의 목록 줄 [삭제]와 묶음 삭제 두 단계를 브라우저 없이 node로 돌려 본다(tests/test_edit_rows.py가 부른다).
 * 편집 서버 대신 가짜 TrackerAPI.editing이 받은 요청을 적어 두고, 아주 작은 가짜 DOM으로 단추·대화 상자를 누른다.
 * 결과는 JSON 한 줄. 인자: web 폴더. */
"use strict";
const fs = require("fs"), vm = require("vm"), path = require("path");

class Txt {
  constructor(t) { this.textContent = String(t); this.parent = null; }
  remove() { if (this.parent) { this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; } }
}

class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.children = []; this.parent = null; this.attrs = {}; this.listeners = {};
    this._text = ""; this.className = ""; this.value = ""; this.disabled = false; this.open = false; this.hidden = false; this.title = "";
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  set textContent(t) { this.children = []; this._text = String(t); }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  append(...kids) {
    for (const k0 of kids) {
      const k = typeof k0 === "string" ? new Txt(k0) : k0;
      if (k.parent) k.remove();
      k.parent = this;
      this.children.push(k);
    }
  }
  after(...kids) {
    const p = this.parent;
    let at = p.children.indexOf(this) + 1;
    for (const k of kids) { if (k.parent) k.remove(); k.parent = p; p.children.splice(at++, 0, k); }
  }
  before(...kids) {
    const p = this.parent;
    let at = p.children.indexOf(this);
    for (const k of kids) { if (k.parent) k.remove(); k.parent = p; p.children.splice(at++, 0, k); }
  }
  replaceChildren(...kids) { for (const c of this.children) c.parent = null; this.children = []; this._text = ""; this.append(...kids); }
  remove() { Txt.prototype.remove.call(this); }
  get isConnected() { let n = this; while (n.parent) n = n.parent; return n === document.body; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  dispatch(type) {
    const ev = { type, target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
    for (let n = this; n; n = n.parent) for (const f of (n.listeners && n.listeners[type]) || []) f(ev);
    return ev;
  }
  click() {
    if (this.disabled) return;
    this.dispatch("click");
    if (this.tagName === "BUTTON" && this.attrs.type === "submit") { const f = this.closest("form"); if (f) f.dispatch("submit"); }
  }
  focus() { document.activeElement = this; }
  matches(sel) {
    return sel.split(",").some((s) => {
      const [tag, ...cls] = s.trim().split(".");
      if (tag && tag.toUpperCase() !== this.tagName) return false;
      return cls.every((c) => this.className.split(/\s+/).includes(c));
    });
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => { for (const c of n.children) if (c instanceof El) { if (c.matches(sel)) out.push(c); walk(c); } };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { for (let n = this; n; n = n.parent) if (n instanceof El && n.matches(sel)) return n; return null; }
  showModal() { this.open = true; }
  close() { this.open = false; }
}

const document = { addEventListener: () => {}, body: new El("body"), activeElement: null, createElement: (t) => new El(t), getElementById: () => null, querySelector: () => null };

// app.js의 h와 같은 모양
function h(tag, attrs, ...kids) {
  const el = new El(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof El || kid instanceof Txt ? kid : new Txt(kid));
  }
  return el;
}

const calls = [];
let reloads = 0;
const editing = {
  edit: async (op, args) => { calls.push({ op, args }); return { edit: 41, message: "지웠습니다." }; },
  undo: async (id) => { calls.push({ op: "undo", id }); return { message: "되돌렸습니다." }; },
  ping: async () => ({}),
};
const sandbox = { console, setTimeout, clearTimeout, setInterval: () => 0, addEventListener: () => {}, document, location: { hash: "#/batch/5" } };
sandbox.window = sandbox;
const batchLabel = (id, name) => (name ? `${name} · 묶음 ${id}` : `묶음 ${id}`);       // api.js와 같게
sandbox.TrackerAPI = { editing, batchLabel, onLost: () => {}, SERVER_OFF: "꺼짐" };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(process.argv[2], "edit.js"), "utf8"), sandbox);
const TE = sandbox.TrackerEdit;

const main = new El("main");
document.body.append(main);
const ctx = {
  main, h, reload: async () => { reloads++; }, forget: () => {}, open: () => {},
  recordsHref: (league) => `#/records/${league}`, selected: () => ({ batch: null, run: null }),
  fmt: { time: (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`, div: (v) => v.toFixed(2), chaos: (v) => String(Math.round(v)),
    int: (v) => String(v), stamp: (v) => v },
};
const tick = () => new Promise((r) => setTimeout(r, 0));
const dialogs = () => document.body.children.filter((c) => c instanceof El && c.tagName === "DIALOG");
const top = () => { const d = dialogs(); return d[d.length - 1] || null; };
const okOf = (d) => d.querySelector("button.btn-danger") || d.querySelector("button.btn");
const cancelOf = (d) => d.querySelector("button.btn-quiet");
const titleOf = (d) => (d ? d.querySelector("h3").textContent : null);

const closed = { id: 5, status: "done", league: "Standard", run_count: 8, skipped_count: 1, unanalyzed_runs: 1, seconds: 3725, divine: 12.5, chaos: 1500,
  tablet_list: [{ name: "의식 서판" }], started_at: "2026-12-10 20:00:00", closed_at: "2026-12-10 21:30:00" };
const openB = Object.assign({}, closed, { id: 6, status: "open", closed_at: null });

(async () => {
  const out = {};

  // 편집 서버가 아니면 칸을 더하지 않는다
  sandbox.TrackerAPI = { editing: null, batchLabel, onLost: () => {}, SERVER_OFF: "꺼짐" };
  out.noName = TE.nameButton(closed, ctx);
  out.noEditing = TE.rowAction("batches", { league: "Standard" }, ctx);
  sandbox.TrackerAPI = { editing, batchLabel, onLost: () => {}, SERVER_OFF: "꺼짐" };

  // 묶음 목록
  const rowB = TE.rowAction("batches", { league: "Standard" }, ctx);
  out.openRow = rowB(openB);
  const btn = rowB(closed);
  document.body.append(btn);           // 줄 안에 있는 것처럼(대화 상자가 닫히면 초점이 돌아올 곳)
  out.button = { text: btn.textContent, label: btn.getAttribute("aria-label"), cls: btn.className };

  // 첫 확인에서 [취소]
  btn.click();
  out.step1 = { title: titleOf(top()), text: top().textContent, focus: document.activeElement.textContent, okText: okOf(top()).textContent };
  cancelOf(top()).click();
  await tick();
  out.afterCancel1 = { dialogs: dialogs().length, calls: calls.length };

  // 첫 확인에서 Esc
  btn.click();
  top().dispatch("cancel");
  await tick();
  out.afterEsc1 = { dialogs: dialogs().length, calls: calls.length };

  // 둘째 확인: 빈 칸·틀린 번호로는 [지우기]가 꺼져 있고 보내도 지우지 않는다. 그다음 [취소]
  btn.click();
  okOf(top()).click();
  await tick();
  const d2 = top();
  const input = d2.querySelector("input");
  out.step2 = { title: titleOf(d2), text: d2.textContent, okDisabled: okOf(d2).disabled, focusIsInput: document.activeElement === input, dialogs: dialogs().length };
  d2.querySelector("form").dispatch("submit");     // 빈 칸에서 Enter
  await tick();
  input.value = "55"; input.dispatch("input");
  out.wrong = { okDisabled: okOf(d2).disabled };
  d2.querySelector("form").dispatch("submit");     // 틀린 번호에서 Enter
  await tick();
  out.afterWrong = { calls: calls.length, open: d2.isConnected };
  cancelOf(d2).click();
  await tick();
  out.afterCancel2 = { dialogs: dialogs().length, calls: calls.length };

  // Enter 연타: 첫 확인을 넘기자마자 둘째 확인에 또 Enter
  btn.click();
  top().querySelector("form").dispatch("submit");
  await tick();
  top().querySelector("form").dispatch("submit");
  await tick();
  top().querySelector("form").dispatch("submit");
  await tick();
  out.enterSpam = { calls: calls.length, title: titleOf(top()) };
  cancelOf(top()).click();
  await tick();

  // 끝까지: 번호를 넣고 [지우기] -> batch.delete, 다시 그리기, 알림 줄의 [되돌리기]
  btn.click();
  okOf(top()).click();
  await tick();
  const d3 = top();
  d3.querySelector("input").value = " 5 "; d3.querySelector("input").dispatch("input");
  out.right = { okDisabled: okOf(d3).disabled };
  okOf(d3).click();
  await tick(); await tick();
  out.deleted = { calls: calls.slice(), dialogs: dialogs().length, reloads, hash: sandbox.location.hash };
  const toast = document.body.querySelector("div.edit-toast");
  out.toast = toast ? toast.textContent : null;
  const undoBtn = toast.querySelectorAll("button").find((b) => b.textContent === "되돌리기");
  undoBtn.click();
  await tick(); await tick();
  out.undone = { last: calls[calls.length - 1], reloads };

  // 묶음 상세의 판 목록
  calls.length = 0;
  out.openBatchRuns = TE.rowAction("batch", { league: "Standard", batch: openB, runs: [] }, ctx);
  const rowR = TE.rowAction("batch", { league: "Standard", batch: closed, runs: [] }, ctx);
  out.activeRun = rowR({ id: 31, number: 4, area: "MapX", status: "active" });
  const rb = rowR({ id: 30, number: 3, area: "MapCaldera", status: "completed" });
  document.body.append(rb);
  out.runButton = rb.getAttribute("aria-label");
  const before = reloads;
  rb.click();
  out.runDialog = { title: titleOf(top()), text: top().textContent, focus: document.activeElement.textContent, dialogs: dialogs().length };
  okOf(top()).click();
  await tick(); await tick();
  out.runDeleted = { calls: calls.slice(), reloaded: reloads - before, hash: sandbox.location.hash, dialogs: dialogs().length };

  // [묶음 고치기]의 [묶음 삭제]도 같은 두 단계
  calls.length = 0;
  const slot = h("div");
  main.replaceChildren(slot);
  TE.decorate("batch", { league: "Standard", batch: closed, runs: new Array(10).fill({}) }, Object.assign({}, ctx, { slot }));
  const del = main.querySelectorAll("button").find((b) => b.textContent === "묶음 삭제");
  del.click();
  out.detail1 = { title: titleOf(top()), text: top().textContent };
  okOf(top()).click();
  await tick();
  out.detail2 = { title: titleOf(top()), okDisabled: okOf(top()).disabled };
  top().querySelector("input").value = "5"; top().querySelector("input").dispatch("input");
  okOf(top()).click();
  await tick(); await tick();
  out.detailDeleted = { calls: calls.slice(), hash: sandbox.location.hash };

  // [이름 바꾸기]: 기록 중인 묶음에도 있다. Esc는 취소, 그대로 Enter면 요청 없이 닫고, 바꾸고 Enter면 저장, 비우면 지운다
  calls.length = 0;
  const named = Object.assign({}, openB, { name: "가짜 이름" });
  const nb = TE.nameButton(named, ctx);
  document.body.append(nb);
  const open = () => { nb.click(); return top().querySelector("input"); };
  const enter = async () => { top().querySelector("form").dispatch("submit"); await tick(); await tick(); };
  const field = open();
  out.rename = { button: nb.textContent, title: titleOf(top()), value: field.value, max: field.getAttribute("maxlength"), focus: document.activeElement === field };
  field.value = "안 저장함";
  top().dispatch("cancel");
  await tick();
  open();
  await enter();
  out.rename.quiet = { calls: calls.length, dialogs: dialogs().length };
  open().value = "새 이름";
  await enter();
  open().value = "";
  await enter();
  out.rename.calls = calls.slice();
  const row = TE.rowAction("batches", { league: "Standard" }, ctx)(Object.assign({}, closed, { name: "가짜 이름" }));
  document.body.append(row);
  row.click();
  out.rename.del = titleOf(top());
  cancelOf(top()).click();

  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
