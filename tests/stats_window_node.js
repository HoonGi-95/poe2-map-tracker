/* 통계 창의 화면 쪽 동작을 가짜 DOM으로 돌려 본다(tests/test_statswindow.py가 부른다): 처음 크기, 제목, 서버가 바뀐 것 알아보기,
 * 닫힘 알리기, 읽기 전용 화면의 다시 읽기. 결과는 JSON 한 줄. 인자: web 폴더, stats가 만든 폴더. */
"use strict";
const fs = require("fs"), path = require("path");
const { boot, makeWindow } = require("./fake_dom.js");
const [, , WEB, SITE] = process.argv;
const wait = (ms) => new Promise((r) => setTimeout(r, ms || 20));
const out = {};

function size(search, localStorage, screen) {
  const win = boot(SITE, ["data.js", "api.js"], { search, localStorage, screen });
  return win.resized;
}

function server(state) {
  const sent = [];
  const fetch = async (url, init) => {
    const u = new URL(url);
    sent.push({ path: u.pathname, query: Object.fromEntries(u.searchParams), init: init || {} });
    if (state.down) throw new Error("연결 못 함");
    return { ok: true, status: 200, json: async () => ({ ok: true, server: state.id, view: state.view, rev: state.rev || 0 }) };
  };
  const win = boot(WEB, ["api.js", "edit.js"], { token: "t0k", server: "aaaa", fetch, origin: "http://127.0.0.1:9/", hash: "#/batch/3", title: "poe2-tracker 통계" });
  const h = (tag, attrs, ...kids) => {
    const el = win.document.createElement(tag);
    if (attrs && attrs.text) el.textContent = attrs.text;
    el.append(...kids.filter((k) => k instanceof win.Node));
    return el;
  };
  const drawn = [];
  const ctx = { h, reload: async () => { drawn.push("reload"); }, forget: () => { drawn.push("forget"); } };
  win.TrackerEdit.decorate("home", null, ctx);
  return { win, sent, drawn, ctx };
}

(async () => {
  const kept = makeWindow().localStorage;
  out.first = size("?window=app", kept, { availWidth: 2560, availHeight: 1400 });
  out.second = size("?window=app", kept, { availWidth: 2560, availHeight: 1400 });
  out.small = size("?window=app", undefined, { availWidth: 1093, availHeight: 574 });
  out.tab = size("", undefined, { availWidth: 2560, availHeight: 1400 });

  const state = { id: "aaaa", view: "" };
  const { win, sent } = server(state);
  await wait();
  out.ping = sent[0].path === "/api/ping" && sent[0].query.server === "aaaa" && /^[0-9a-z]{8,40}$/.test(sent[0].query.page);
  win.TrackerAPI.title("요약");
  out.title = win.document.title;
  win.fire("focus");
  await wait();
  out.same = win.reloads;                       // 같은 서버면 그대로
  state.down = true;
  win.fire("focus");
  await wait();
  out.dead = [win.reloads, win.TrackerEdit.alive()];
  out.deadText = win.document.body.textContent.includes("편집 서버가 꺼졌습니다. 오버레이의 [통계]로 다시 여세요.");
  Object.assign(state, { down: false, id: "bbbb", view: "#/glyphs" });
  win.fire("focus");
  await wait();
  out.changed = [win.reloads, win.location.hash];

  const other = server({ id: "bbbb", view: "javascript:1" });
  await wait();
  out.badView = [other.win.reloads, other.win.location.hash];

  const closing = server({ id: "aaaa", view: "" });
  await wait();
  closing.win.fire("pagehide");
  const bye = closing.sent[closing.sent.length - 1];
  out.bye = [bye.path, bye.init.method, bye.init.keepalive, bye.init.headers["X-Tracker-Token"],
    JSON.parse(bye.init.body).page === closing.sent[0].query.page];

  // 기록이 바뀜: 보이면 다시 그리고, 가려졌으면 서버에 묻지도 그리지도 않다가 보일 때 한 번
  const st = { id: "aaaa", view: "", rev: 0 };
  const live = server(st);
  const see = async (how) => { live.win.document.visibilityState = how; live.win.fire("focus"); await wait(); };
  await see("visible");
  out.quiet = live.drawn.length;
  st.rev = 1;
  await see("visible");
  await see("visible");
  out.redrawn = live.drawn.slice();
  st.rev = 2;
  await see("hidden");
  out.hidden = [live.drawn.length, live.sent[live.sent.length - 1].query.look];
  const box = live.win.document.createElement("input");
  live.win.document.activeElement = box;
  await see("visible");
  out.typing = live.drawn.length;
  live.win.document.activeElement = live.win.document.body;
  await see("visible");
  out.after = live.drawn.length;
  live.win.TrackerEdit.decorate("glyphs", null, live.ctx);
  st.rev = 3;
  await see("visible");
  out.glyphs = live.drawn[live.drawn.length - 1];
  st.down = true;
  await see("visible");
  st.down = false;
  await see("visible");
  out.back = live.win.reloads;

  const still = boot(SITE, ["data.js", "api.js"], {});
  still.fire("focus");
  await wait();
  out.staticSame = still.reloads;
  const data = path.join(SITE, "data.js"), text = fs.readFileSync(data, "utf8");
  fs.writeFileSync(data, text.replace("2026-12-24 10:00:00", "2026-12-24 11:00:00"));
  still.fire("focus");
  await wait();
  out.staticNew = still.reloads;
  console.log(JSON.stringify(out));
})();
