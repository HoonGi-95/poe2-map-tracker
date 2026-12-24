/* 통계 화면(web/app.js, api.js, edit.js)을 브라우저 없이 node로 돌리는 작은 가짜 DOM(tests/stats_views_node.js가 쓴다).
 * 화면 코드가 쓰는 만큼만 있다: 요소 만들기·붙이기·지우기, 속성·class·dataset·style, 단순한 CSS 고르기(태그, #id, .class,
 * [속성], [속성="값"], 자손 띄어쓰기, 쉼표 목록), 이벤트 올려 보내기, 대화 상자(showModal/close), location.hash와 hashchange,
 * localStorage·sessionStorage, getSelection. 그림 그리기·크기 재기는 없다. */
"use strict";
const fs = require("fs"), vm = require("vm"), path = require("path");

function makeWindow(opts) {
  opts = opts || {};
  class Node {
    constructor() { this.parentNode = null; }
    get parentElement() { return this.parentNode instanceof Element ? this.parentNode : null; }
    remove() { if (this.parentNode) this.parentNode._removeChild(this); }
    get nextSibling() { const p = this.parentNode; if (!p) return null; const i = p.childNodes.indexOf(this); return p.childNodes[i + 1] || null; }
    get previousSibling() { const p = this.parentNode; if (!p) return null; const i = p.childNodes.indexOf(this); return p.childNodes[i - 1] || null; }
    get nextElementSibling() { let n = this.nextSibling; while (n && !(n instanceof Element)) n = n.nextSibling; return n; }
    get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === document; }
  }
  class Text extends Node {
    constructor(t) { super(); this.data = String(t); }
    get textContent() { return this.data; }
    set textContent(t) { this.data = String(t); }
  }
  const camel = (s) => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
  const kebab = (s) => s.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
  class Element extends Node {
    constructor(tag) {
      super();
      this.tagName = tag.toUpperCase(); this.childNodes = []; this.attrs = {}; this.listeners = {};
      this.value = ""; this.disabled = false; this.hidden = false; this.title = "";
      const el = this;
      this.style = { props: {}, setProperty(k, v) { this.props[k] = v; }, removeProperty(k) { delete this.props[k]; } };
      this.classList = {
        add: (...c) => { const s = new Set(el.className.split(/\s+/).filter(Boolean)); c.forEach((x) => s.add(x)); el.className = [...s].join(" "); },
        remove: (...c) => { el.className = el.className.split(/\s+/).filter((x) => x && !c.includes(x)).join(" "); },
        contains: (c) => el.className.split(/\s+/).includes(c),
        toggle: (c, on) => { const want = on === undefined ? !el.classList.contains(c) : !!on; if (want) el.classList.add(c); else el.classList.remove(c); return want; },
      };
      this.dataset = new Proxy({}, {
        get: (_, k) => (typeof k === "string" ? el.getAttribute(`data-${kebab(k)}`) ?? undefined : undefined),
        set: (_, k, v) => { el.setAttribute(`data-${kebab(k)}`, v); return true; },
      });
    }
    get className() { return this.attrs.class || ""; }
    set className(v) { if (v) this.attrs.class = String(v); else delete this.attrs.class; }
    get id() { return this.attrs.id || ""; }
    set id(v) { this.attrs.id = String(v); }
    get open() { return "open" in this.attrs; }
    set open(v) { if (v) this.attrs.open = ""; else delete this.attrs.open; }
    get children() { return this.childNodes.filter((c) => c instanceof Element); }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
    setAttribute(k, v) { if (k === "class") this.className = v; else this.attrs[k] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    hasAttribute(k) { return k in this.attrs; }
    removeAttribute(k) { delete this.attrs[k]; }
    get textContent() { return this.childNodes.map((c) => c.textContent).join(""); }
    set textContent(t) { this.replaceChildren(); if (String(t)) this.append(String(t)); }
    _adopt(k) { const n = typeof k === "string" ? new Text(k) : k; if (n.parentNode) n.parentNode._removeChild(n); n.parentNode = this; return n; }
    _removeChild(n) { this.childNodes = this.childNodes.filter((c) => c !== n); n.parentNode = null; }
    append(...kids) { for (const k of kids) this.childNodes.push(this._adopt(k)); if (this._onAppend) for (const k of kids) this._onAppend(k); }
    prepend(...kids) { this.childNodes.unshift(...kids.map((k) => this._adopt(k))); }
    after(...kids) {
      const p = this.parentNode;
      for (const k0 of kids.reverse()) { const k = p._adopt(k0); p.childNodes.splice(p.childNodes.indexOf(this) + 1, 0, k); }
    }
    before(...kids) { const p = this.parentNode; for (const k0 of kids) { const k = p._adopt(k0); p.childNodes.splice(p.childNodes.indexOf(this), 0, k); } }
    replaceWith(...kids) { const p = this.parentNode; this.after(...kids); p._removeChild(this); }
    replaceChildren(...kids) { for (const c of this.childNodes) c.parentNode = null; this.childNodes = []; this.append(...kids); }
    contains(n) { for (; n; n = n.parentNode) if (n === this) return true; return false; }
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
    removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter((x) => x !== f); }
    dispatchEvent(ev) {
      ev.target = ev.target || this;
      for (let n = this; n && !ev._stop; n = n.parentNode) {
        ev.currentTarget = n;
        for (const f of (n.listeners && n.listeners[ev.type]) || []) f.call(n, ev);
      }
      return !ev.defaultPrevented;
    }
    click() {
      if (this.disabled) return;
      const ev = new Event("click");
      this.dispatchEvent(ev);
      if (ev.defaultPrevented) return;
      if (this.tagName === "A" && this.attrs.href && this.attrs.href.startsWith("#")) window.location.hash = this.attrs.href;
      if (this.tagName === "BUTTON" && (this.attrs.type || "submit") === "submit") { const f = this.closest("form"); if (f) f.dispatchEvent(new Event("submit")); }
    }
    focus() { document.activeElement = this; }
    blur() { if (document.activeElement === this) document.activeElement = document.body; }
    showModal() { this.open = true; }
    close() { if (!this.open) return; this.open = false; this.dispatchEvent(new Event("close")); }
    select() {}
    scrollIntoView() {}
    getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0, right: 0, bottom: 0 }; }
    matches(sel) { return parseList(sel).some((chain) => matchChain(this, chain)); }
    closest(sel) { for (let n = this; n instanceof Element; n = n.parentNode) if (n.matches(sel)) return n; return null; }
    querySelectorAll(sel) {
      const chains = parseList(sel), out = [];
      const walk = (n) => { for (const c of n.childNodes) if (c instanceof Element) { if (chains.some((ch) => matchChain(c, ch, this))) out.push(c); walk(c); } };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }
  class Event {
    constructor(type, init) { this.type = type; Object.assign(this, init || {}); this.defaultPrevented = false; this.target = null; }
    preventDefault() { this.defaultPrevented = true; }
    stopPropagation() { this._stop = true; }
  }

  // 고르기: "a b.c[d='e'], f" -> [[{tag, id, classes, attrs}, ...], ...]
  function parseList(sel) {
    return sel.split(",").map((s) => s.trim()).filter(Boolean).map((s) => s.split(/\s+/).map(parseCompound));
  }
  function parseCompound(s) {
    const c = { tag: null, id: null, classes: [], attrs: [] };
    const re = /([a-zA-Z][\w-]*)|#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:="([^"]*)")?\]/g;
    let m, used = 0;
    while ((m = re.exec(s))) {
      if (m.index !== used) throw new Error(`fake_dom: 고르기를 읽지 못함: ${s}`);
      used = re.lastIndex;
      if (m[1]) c.tag = m[1].toUpperCase();
      else if (m[2]) c.id = m[2];
      else if (m[3]) c.classes.push(m[3]);
      else c.attrs.push([m[4], m[5]]);
    }
    if (used !== s.length) throw new Error(`fake_dom: 고르기를 읽지 못함: ${s}`);
    return c;
  }
  function matchOne(el, c) {
    if (c.tag && el.tagName !== c.tag) return false;
    if (c.id && el.id !== c.id) return false;
    if (!c.classes.every((x) => el.classList.contains(x))) return false;
    return c.attrs.every(([k, v]) => (v === undefined ? el.hasAttribute(k) : el.getAttribute(k) === v));
  }
  function matchChain(el, chain, scope) {
    if (!matchOne(el, chain[chain.length - 1])) return false;
    let i = chain.length - 2;
    for (let n = el.parentNode; i >= 0 && n instanceof Element && n !== scope; n = n.parentNode) if (matchOne(n, chain[i])) i--;
    return i < 0;
  }

  function storage(init) {
    const m = new Map(Object.entries(init || {}));
    return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), dump: () => Object.fromEntries(m) };
  }

  const document = new Element("#document");
  document.body = new Element("body");
  document.head = new Element("head");
  const html = new Element("html");
  html.append(document.head, document.body);
  document.childNodes.push(html);
  html.parentNode = document;
  document.activeElement = document.body;
  document.title = opts.title || "";
  document.visibilityState = "visible";
  document.createElement = (t) => new Element(t);
  document.createElementNS = (_, t) => new Element(t);
  document.createTextNode = (t) => new Text(t);
  document.getElementById = (id) => document.querySelector(`#${id}`);

  const winListeners = {};
  let hash = opts.hash || "";
  const location = {
    get hash() { return hash; },
    set hash(v) {
      const next = String(v).startsWith("#") ? String(v) : `#${v}`;
      if (next === hash) return;
      hash = next;
      setTimeout(() => { for (const f of winListeners.hashchange || []) f(new Event("hashchange")); }, 0);
    },
    get href() { return `${opts.origin || "file:///site/index.html"}${hash}`; },
    search: opts.search || "",
    reload() { window.reloads++; },
  };
  let selection = "";
  const window = {
    reloads: 0, resized: [], screen: opts.screen, resizeTo: (w, h) => { window.resized.push([w, h]); },
    fire: (t) => { for (const f of winListeners[t] || []) f(new Event(t)); },
    document, location, Node, Element, Text, Event,
    console, setTimeout, clearTimeout, setInterval: () => 0, clearInterval: () => {}, Promise, URL, URLSearchParams, JSON,
    localStorage: opts.localStorage || storage(), sessionStorage: opts.sessionStorage || storage(),
    getSelection: () => ({ isCollapsed: !selection, toString: () => selection }),
    setSelection: (t) => { selection = t; },
    CSS: { escape: (s) => String(s).replace(/["\\]/g, "\\$&") },
    ResizeObserver: class { observe() {} disconnect() {} },
    addEventListener: (t, f) => { (winListeners[t] = winListeners[t] || []).push(f); },
    fetch: opts.fetch,
  };
  window.window = window;
  window.self = window;
  window.storage = storage;
  return window;
}

/* web/index.html과 같은 틀을 만들고 스크립트를 차례로 돌린다. files: 돌릴 파일 이름(dir 안). meta: 편집 토큰(있으면 http 구현).
 * <script>를 head에 붙이면(api.js의 static이 묶음 파일을 읽을 때) 그 파일을 dir에서 읽어 돌린 뒤 onload를 부른다. */
function boot(dir, files, opts) {
  opts = opts || {};
  const win = makeWindow(opts);
  const { document } = win;
  const h = (tag, attrs, ...kids) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    el.append(...kids);
    return el;
  };
  if (opts.token) document.head.append(h("meta", { name: "tracker-edit-token", content: opts.token }));
  if (opts.server) document.head.append(h("meta", { name: "tracker-server", content: opts.server }), h("meta", { name: "tracker-rev", content: "0" }));
  const item = (name, label, slot) => {
    const li = h("li", slot ? { "data-slot": name } : {}, h("a", { href: `#/${name === "home" ? "" : name}`, "data-view": name }, label));
    li.hidden = !!slot;
    return li;
  };
  const todo = item("todo", "정리할 것");
  todo.firstChild.append(h("span", { class: "badge" }));
  const tabs = h("nav", { id: "tabs" }, h("ul", {}, item("home", "요약"), item("records", "기록"), item("options", "옵션 비교", true), item("deaths", "사망", true), item("regex", "정규식", true), todo));
  document.body.append(
    h("header", {}, tabs, h("div", { id: "basis" }), h("p", { id: "marks-note" }), h("p", { id: "league-note" })),
    h("main", { id: "main" }), h("footer", { id: "foot" }));
  const ctx = vm.createContext(win);
  win.loaded = [];
  document.head._onAppend = (el) => {
    if (!el || el.tagName !== "SCRIPT" || !el.attrs.src) return;
    win.loaded.push(el.attrs.src);
    setTimeout(() => {
      try {
        vm.runInContext(fs.readFileSync(path.join(dir, el.attrs.src.split("?")[0]), "utf8"), ctx, { filename: el.attrs.src });
      } catch (err) {
        if (el.onerror) el.onerror(err);
        return;
      }
      if (el.onload) el.onload();
    }, 0);
  };
  // <script>의 src는 속성으로도 프로퍼티로도 쓴다(api.js는 script.src = ...)
  const origCreate = document.createElement;
  document.createElement = (t) => {
    const el = origCreate(t);
    if (el.tagName === "SCRIPT") Object.defineProperty(el, "src", { get: () => el.attrs.src, set: (v) => { el.attrs.src = String(v); } });
    return el;
  };
  for (const f of files) vm.runInContext(fs.readFileSync(path.join(dir, f), "utf8"), ctx, { filename: f });
  return win;
}

module.exports = { makeWindow, boot };
