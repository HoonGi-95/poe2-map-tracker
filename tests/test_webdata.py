"""stats가 만드는 통계 화면의 데이터(tracker/webdata.py). 사용자의 data/가 아니라 임시 폴더와 가짜 기록으로 시험한다."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tracker import report, webdata
from tracker.store import Store

from test_rewards import Batches, FakeWorld, Game, Prices, analyze, cell, table

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CELLS = Batches.CELLS       # chaos 3, exalted 100, 모름 1칸


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.store = Store(":memory:", "Standard")
        self.game = Game(self.store)
        self.world = FakeWorld(self.store, self.tmp)
        self.world.toggle("2026-12-09 19:59:00")                    # 묶음 1
        self.game.run("20:00:00", "20:30:00", "MapCrypt", 1)        # 캡처, 분석
        self.world.actions.capture()
        self.game.run("20:31:00", "20:40:00", "MapAugury", 2)       # 캡처 없음 -> 닫을 때 뺀 판
        self.world.toggle("2026-12-09 20:41:00")
        analyze(self.store, CELLS)
        self.world.toggle("2026-12-09 20:59:00")                    # 묶음 2(열림)
        self.game.run("21:00:00", "21:10:00", "MapSump", 3)         # 캡처했지만 분석 전
        self.world.actions.capture()
        self.game.run("21:11:00", "21:20:00", "MapCrypt", 4)        # 캡처 전(pending)
        self.prices = Prices({"Currency": table({"chaos": 0.2, "exalted": 0.01})})
        self.basis = self.prices.basis(self.store)
        self.out = os.path.join(self.tmp, "stats")

    def builder(self, basis=None, minimum=0.0, current="Standard"):
        return webdata.Builder(self.store.db, self.basis if basis is None else basis, current, minimum,
                               self.world.image_dir, webdata.url_path(self.world.image_dir, self.out))

    def build(self, basis=None, minimum=0.0, current="Standard"):
        """시험용: 묶음마다 만든 것을 한데 모은다 {batches, batch, run, leagues}(실제로는 묶음 하나씩 쓰고 버린다)."""
        b = self.builder(basis, minimum, current)
        lists, run_batch, batch, run = {}, {}, {}, {}
        for head in b.batches():
            summary, batch_resp, run_resps = b.batch_files(head)
            lists.setdefault(head["league"] or "", (head["league"], []))[1].append(summary)
            batch[str(head["id"])] = batch_resp
            run.update(run_resps)
            run_batch.update({rid: head["id"] for rid in run_resps})
        return dict(b.index(lists, run_batch), batch=batch, run=run)


class Responses(Base):
    def test_batch_summary_matches_report(self):
        data = self.build()
        rows = report.collect(self.store.db, self.basis)["Standard"]
        listed = data["batches"]["Standard"]["batches"]
        self.assertEqual([b["id"] for b in listed], [1, 2])
        for b, row in zip(listed, rows):
            self.assertEqual(b["run_count"], len(row.counted))
            self.assertAlmostEqual(b["seconds"], row.seconds)
            self.assertAlmostEqual(b["divine"], row.divine)
            self.assertAlmostEqual(b["chaos"], row.chaos)
            self.assertEqual(b["divine_per_hour"], row.per_hour(row.divine))
            self.assertEqual(b["unknown_cells"], row.unknown)
            self.assertEqual(b["unanalyzed_runs"], row.unanalyzed)
            self.assertEqual(b["skipped_count"], row.skipped)
        one, two = listed
        self.assertEqual((one["status"], one["run_count"], one["seconds"]), ("done", 1, 1800))
        self.assertAlmostEqual(one["divine"], 3 * 0.2 + 100 * 0.01)
        self.assertAlmostEqual(one["divine_per_hour"], one["divine"] * 2)
        self.assertEqual((two["status"], two["run_count"], two["unanalyzed_runs"]), ("open", 0, 1))

    def test_batch_detail_lists_skipped_and_pending_runs(self):
        data = self.build()
        runs = data["batch"]["1"]["runs"]
        self.assertEqual([(r["number"], r["area"], r["status"]) for r in runs],
                         [(1, "MapCrypt", "completed"), (2, "MapAugury", "skipped")])
        runs = data["batch"]["2"]["runs"]
        self.assertEqual([(r["area"], r["status"], r["analyzed"]) for r in runs],
                         [("MapSump", "completed", False), ("MapCrypt", "pending", False)])
        items = data["batch"]["1"]["items"]
        self.assertEqual([(i["item_id"], i["count"]) for i in items], [("exalted", 100), ("chaos", 3)])
        self.assertEqual(data["batch"]["2"]["items"], [])            # 분석 전 판은 합계에 들지 않는다

    def test_run_detail_has_capture_image_and_unknown_cells(self):
        data = self.build()
        run_id = data["batch"]["1"]["runs"][0]["id"]
        res = data["run"][str(run_id)]
        cap, = res["captures"]
        name = self.store.db.execute("SELECT image FROM captures WHERE id=?", (cap["id"],)).fetchone()[0]
        self.assertEqual(cap["image_url"], "../captures/" + name)    # 복사하지 않고 captures 폴더를 가리킨다
        self.assertEqual((cap["width"], cap["height"]), (106, 106))  # PNG 머리에서 읽음
        self.assertEqual(cap["grid"]["cols"], 2)
        self.assertEqual(res["unknown"], [{"id": res["unknown"][0]["id"], "capture_id": cap["id"], "row": 1,
                                           "col": 0, "kind": "item", "name": None, "guess": "후보", "count": 1,
                                           "rows": 1, "cols": 1}])
        self.assertEqual(res["run"]["unknown_cells"], 1)
        skipped = data["batch"]["1"]["runs"][1]["id"]
        self.assertEqual(data["run"][str(skipped)]["captures"], [])

    def test_missing_image_falls_back_to_grid_size(self):
        shutil.rmtree(self.world.image_dir)
        data = self.build()
        cap = data["run"][str(data["batch"]["1"]["runs"][0]["id"])]["captures"][0]
        self.assertGreater(cap["width"], 0)

    def test_no_prices_gives_counts_only(self):
        self.prices.down = True
        self.prices.cache.clear()
        data = self.build(basis=self.prices.basis(self.store))
        b = data["batches"]["Standard"]
        self.assertEqual(b["prices"]["state"], "none")
        self.assertIsNone(b["batches"][0]["divine"])
        self.assertIn("network down", b["prices"]["error"])
        self.assertEqual(data["batch"]["1"]["items"][0]["count"], 100)

    def test_stale_prices_are_marked(self):
        self.prices.down = True
        data = self.build(basis=self.prices.basis(self.store))
        p = data["batches"]["Standard"]["prices"]
        self.assertEqual((p["state"], p["stale_categories"], p["from"]), ("stale", ["Currency"], "2026-12-09 22:00:00"))

    def test_min_unit_price(self):
        data = self.build(minimum=0.05)
        self.assertAlmostEqual(data["batches"]["Standard"]["batches"][0]["divine"], 0.6)
        excluded = {i["item_id"]: i["excluded"] for i in data["batch"]["1"]["items"]}
        self.assertEqual(excluded, {"exalted": True, "chaos": False})

    def test_current_league_without_batches_is_listed(self):
        data = self.build(current="Rise")
        self.assertEqual(data["leagues"]["current"], "Rise")
        self.assertIn({"name": "Rise", "batches": 0}, data["leagues"]["leagues"])
        self.assertEqual(data["batches"]["Rise"]["batches"], [])

    def test_tablet_and_waystone_text(self):
        self.store.db.execute("INSERT INTO tablets (league, batch_id, registered_at, text, same_key) VALUES"
                              " ('Standard', 1, 'now', '서판 원문 A', 'a'), ('Standard', 1, 'now', '서판 원문 B', 'b')")
        self.store.db.execute("UPDATE runs SET waystone='경로석 원문' WHERE area='MapCrypt' AND batch_id=1")
        data = self.build()
        self.assertEqual(data["batch"]["1"]["batch"]["tablets"], "서판 원문 A\n\n서판 원문 B")
        self.assertIsNone(data["batch"]["2"]["batch"]["tablets"])
        self.assertEqual(data["batch"]["1"]["runs"][0]["waystone"], "경로석 원문")
        # 해석 결과가 없는 서판은 이름 '서판'만, 경로석은 None(화면은 원문만 보인다)
        self.assertEqual([t["name"] for t in data["batch"]["1"]["batch"]["tablet_list"]], ["서판", "서판"])
        self.assertEqual(data["batch"]["2"]["batch"]["tablet_list"], [])
        self.assertIsNone(data["batch"]["1"]["runs"][0]["waystone_info"])

    def test_interpreted_tablets_and_waystones(self):
        """등록할 때 저장한 해석 결과(tablets.info, runs.waystone_info)를 이름·옵션 요약으로 싣는다."""
        from test_register import LABELS, RARE_WAY, RITUAL_TAB
        from tracker import itemtext
        tab, way = itemtext.parse(RITUAL_TAB, LABELS), itemtext.parse(RARE_WAY, LABELS)
        self.store.db.execute("INSERT INTO tablets (league, batch_id, registered_at, text, same_key, info) VALUES"
                              " ('Standard', 1, 'now', ?, 'a', ?), ('Standard', 1, 'now', 'x', 'b', '{not json')",
                              (RITUAL_TAB, json.dumps(tab, ensure_ascii=False)))
        self.store.db.execute("UPDATE runs SET waystone=?, waystone_info=? WHERE area='MapCrypt' AND batch_id=1",
                              (RARE_WAY, json.dumps(way, ensure_ascii=False)))
        data = self.build()
        batch = data["batch"]["1"]["batch"]
        first, broken = batch["tablet_list"]
        self.assertEqual(first["name"], itemtext.tablet_label(tab))
        self.assertEqual((first["rarity"], first["type"], first["uses"]),
                         (tab["rarity_text"], tab["tablet_type"], tab["uses"]))
        self.assertEqual(first["mods"], [m["text"] for m in tab["mods"]])
        self.assertEqual(broken["name"], "서판")                       # 읽지 못한 해석 결과는 버리고 원문만
        self.assertEqual(data["batches"]["Standard"]["batches"][0]["tablet_list"], batch["tablet_list"])
        run = data["batch"]["1"]["runs"][0]
        w = run["waystone_info"]
        self.assertEqual((w["tier"], w["rarity"]), (way["tier"], way["rarity_text"]))
        self.assertEqual(w["summary"], [[s[0], s[2]] for s in way["summary"]])
        self.assertEqual(w["mods"], [m["text"] for m in way["mods"]])
        self.assertEqual(data["run"][str(run["id"])]["run"]["waystone_info"], w)
        self.assertEqual(batch["waystones"], {"registered": 1, "runs": 1, "tier_min": way["tier"], "tier_max": way["tier"]})
        # 분석 전 판만 있는 묶음 2: 합계에 든 판이 없으니 등록 0
        self.assertEqual(data["batch"]["2"]["batch"]["waystones"],
                         {"registered": 0, "runs": 0, "tier_min": None, "tier_max": None})


class Site(Base):
    def write(self):
        return webdata.write_site(self.out, os.path.join(ROOT, "web"), self.builder(), "2026-12-10 12:00:00")

    def read(self, name):
        text = open(os.path.join(self.out, name), encoding="utf-8").read()
        mark = "] = " if name.startswith("batch-") else "TRACKER_DATA = "
        return json.loads(text[text.index(mark) + len(mark):].strip().rstrip(";"))

    def test_files_and_page(self):
        index = self.write()
        self.assertEqual(sorted(os.listdir(self.out)), ["answers-view.js", "api.js", "app.js", "batch-1.js", "batch-2.js", "data.js", "deaths-view.js", "deaths.js",
                                                        "glyphs-view.js", "icon.png", "index.html", "options-view.js",
                                                        "options.css", "options.js", "regex-view.js",
                                                        "style.css", "unknown-view.js", "unknown.js"])
        page = open(index, encoding="utf-8").read()
        self.assertIn('<script src="data.js"></script>', page)
        self.assertNotIn("mock-data.js", page)                     # 모의 데이터는 넣지 않는다
        original = open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8").read()
        csp = [line for line in original.splitlines() if "Content-Security-Policy" in line][0]
        self.assertIn(csp, page)                                   # CSP는 그대로
        data = self.read("data.js")
        self.assertEqual(data["generated_at"], "2026-12-10 12:00:00")
        # 처음 읽는 파일은 목록 수준만: 묶음 상세·판 상세·캡처·원문은 묶음 파일에
        self.assertNotIn("batch", data)
        self.assertNotIn("run", data)
        text = open(os.path.join(self.out, "data.js"), encoding="utf-8").read()
        self.assertNotIn("captures/", text)
        self.assertEqual(sorted(data["run_batch"].values()), [1, 1, 2, 2])
        one = self.read("batch-1.js")
        self.assertEqual(one["batch"]["batch"]["id"], 1)
        self.assertEqual(len(one["runs"]), 2)
        for name in ("data.js", "batch-1.js", "batch-2.js"):
            text = open(os.path.join(self.out, name), encoding="utf-8").read()
            for external in ("http://", "https://"):
                self.assertNotIn(external, text)

    def test_tab_slot_for_other_views(self):
        """머리줄 탭에 다른 화면(옵션 분석)의 자리가 숨겨진 채 있고, app.js가 등록된 화면을 찾는다."""
        index = self.write()
        with open(index, encoding="utf-8") as f:
            page = f.read()
        self.assertIn('<nav id="tabs"', page)
        self.assertRegex(page, r'<li data-slot="options" hidden><a href="#/options" data-view="options">')
        with open(os.path.join(self.out, "app.js"), encoding="utf-8") as f:
            app = f.read()
        self.assertIn("window.TrackerViews", app)
        # 바깥으로 가는 주소가 없다(SVG 이름공간 글자만 있다. 요청이 아니다)
        for line in app.splitlines():
            if "http://" in line or "https://" in line:
                self.assertIn('const SVG = "http://www.w3.org/2000/svg";', line)

    def test_matches_the_combined_build(self):
        self.write()
        whole = self.build()
        self.assertEqual(self.read("data.js")["batches"], whole["batches"])
        for bid in ("1", "2"):
            got = self.read(f"batch-{bid}.js")
            self.assertEqual(got["batch"], whole["batch"][bid])
            for rid, res in got["runs"].items():
                self.assertEqual(res, whole["run"][rid])

    def test_old_batch_files_are_removed(self):
        os.makedirs(self.out, exist_ok=True)
        open(os.path.join(self.out, "batch-77.js"), "w").close()          # 지운 묶음의 예전 파일
        open(os.path.join(self.out, "batch-notes.txt"), "w").close()      # 우리 것이 아닌 파일은 둔다
        self.write()
        names = os.listdir(self.out)
        self.assertNotIn("batch-77.js", names)
        self.assertIn("batch-notes.txt", names)

    def test_list_is_written_last(self):
        # 쓰는 중에 멈추면(묶음 2를 만들다 실패) 예전 목록(data.js)이 그대로 남아 새 묶음 파일과 섞여 깨지지 않는다
        self.write()
        before = open(os.path.join(self.out, "data.js"), encoding="utf-8").read()
        b = self.builder()
        original = b.batch_files
        def failing(head, *rest):
            if head["id"] == 2:
                raise RuntimeError("멈춤")
            return original(head, *rest)
        b.batch_files = failing
        with self.assertRaises(RuntimeError):
            webdata.write_site(self.out, os.path.join(ROOT, "web"), b, "later")
        self.assertEqual(open(os.path.join(self.out, "data.js"), encoding="utf-8").read(), before)
        self.assertFalse([n for n in os.listdir(self.out) if n.endswith(".tmp")])

    def test_reads_the_database_one_batch_at_a_time(self):
        queries = []
        self.store.db.set_trace_callback(queries.append)
        self.addCleanup(self.store.db.set_trace_callback, None)
        # 옵션 분석(options.js)은 리그 전체의 판을 필요한 열만 한 번 훑는다(tests/test_options_report.py). 여기서는 뺀다
        original = webdata.write_options
        webdata.write_options = lambda *args: None
        self.addCleanup(setattr, webdata, "write_options", original)
        # 모름 칸 몰아 보기(unknown.js)도 리그마다 모름 칸만 한 번 골라 읽는다(tests/test_unknown_cells.py). 여기서는 뺀다
        unknown = webdata.write_unknown
        webdata.write_unknown = lambda *args: None
        self.addCleanup(setattr, webdata, "write_unknown", unknown)
        # 사망한 판(deaths.js)도 리그 전체의 판을 필요한 열만 한 번 훑는다(tests/test_deaths.py). 여기서는 뺀다
        deaths = webdata.write_deaths
        webdata.write_deaths = lambda *args: None
        self.addCleanup(setattr, webdata, "write_deaths", deaths)
        self.write()
        # 판 번호를 한 번 훑는 것 말고는, 판·캡처·보상·서판을 묶음 하나의 것만 읽는다(번호나 묶음 id로)
        whole = [q for q in queries if "FROM runs" in q and "ORDER BY batch_id" in q]
        self.assertEqual(len(whole), 1)
        self.assertTrue(whole[0].startswith("SELECT batch_id, id FROM runs"))
        for q in queries:
            if q in whole:
                continue
            if any(f"FROM {t}" in q for t in ("runs", "rewards", "captures", "tablets")):
                self.assertTrue("batch_id=" in q or " IN (" in q, q)

    def test_rewrite_replaces_the_data(self):
        self.write()
        before = len(self.read("data.js")["run_batch"])
        self.game.run("21:21:00", "21:30:00", "MapSump", 5)
        self.write()
        self.assertEqual(len(self.read("data.js")["run_batch"]), before + 1)
        self.assertIn("MapSump", open(os.path.join(self.out, "batch-2.js"), encoding="utf-8").read())
        self.assertFalse([n for n in os.listdir(self.out) if n.endswith(".tmp")])

    @unittest.skipUnless(shutil.which("node"), "node가 없음")
    def test_static_api_in_node(self):
        """web/api.js의 static 구현이 data.js의 응답을 그대로 돌려주는지(브라우저 없이 node로)."""
        self.write()
        script = """
const fs = require("fs"), vm = require("vm");
const ctx = { window: { addEventListener() {} }, URL, URLSearchParams, setTimeout, console };
ctx.window.location = { href: "file:///x", search: "" };
const dir = process.argv[1];
const loaded = [];
// 브라우저 대신: <script src>를 붙이면 같은 폴더의 파일을 읽어 돌리고 onload(없으면 onerror)를 부른다
ctx.document = {
  createElement: () => ({}),
  head: { append(s) {
    loaded.push(s.src);
    setTimeout(() => {
      try { vm.runInContext(fs.readFileSync(dir + "/" + s.src, "utf8"), ctx); } catch (e) { s.onerror(); return; }
      s.onload();
    }, 0);
  } },
};
vm.createContext(ctx);
ctx.window.document = ctx.document;
vm.runInContext("var window = this.window; var document = this.document;", ctx);
vm.runInContext(fs.readFileSync(dir + "/data.js", "utf8"), ctx);
vm.runInContext(fs.readFileSync(dir + "/api.js", "utf8"), ctx);
const api = ctx.window.TrackerAPI;
(async () => {
  const out = { mode: api.mode, generated: api.generatedAt };
  out.leagues = await api.leagues();
  out.list = (await api.batches()).batches.map((b) => b.id);
  out.other = await api.batches("Nope");
  out.batch = (await api.batch("1")).batch.run_count;
  out.run = (await api.run(String(Object.keys(ctx.window.TRACKER_DATA.run_batch)[0]))).run.area;
  out.again = (await api.batch(1)).batch.id;
  try { await api.batch(99); } catch (e) { out.missing = [e.status, e.message]; }
  try { await api.run("__proto__"); } catch (e) { out.proto = e.status; }
  try { await api.batch("1/../../x"); } catch (e) { out.path = e.status; }
  fs.unlinkSync(dir + "/batch-2.js");
  try { await api.batch(2); } catch (e) { out.gone = [e.status, e.message]; }
  out.loaded = loaded;
  console.log(JSON.stringify(out));
})();
"""
        got = subprocess.run(["node", "-e", script, self.out], capture_output=True, text=True, encoding="utf-8",
                             timeout=30)
        self.assertEqual(got.returncode, 0, got.stderr)
        out = json.loads(got.stdout)
        self.assertEqual((out["mode"], out["generated"]), ("static", "2026-12-10 12:00:00"))
        self.assertEqual(out["leagues"]["current"], "Standard")
        self.assertEqual(out["list"], [1, 2])
        self.assertEqual((out["other"]["batches"], out["other"]["prices"]["state"]), ([], "none"))
        self.assertEqual(out["batch"], 1)
        self.assertEqual(out["run"], "MapCrypt")
        self.assertEqual(out["again"], 1)
        self.assertEqual(out["missing"][0], 404)
        self.assertEqual(out["proto"], 404)
        self.assertEqual(out["path"], 404)                         # 파일 이름을 주소에서 받지 않는다
        self.assertEqual(out["gone"][0], 404)
        self.assertIn("stats를 다시 실행", out["gone"][1])
        self.assertEqual(out["loaded"], ["batch-1.js", "batch-2.js"])   # 묶음마다 한 번만, 필요할 때만


class UrlPath(unittest.TestCase):
    def test_relative(self):
        self.assertEqual(webdata.url_path(os.path.join("a", "data", "captures"), os.path.join("a", "data", "stats")),
                         "../captures/")
        self.assertEqual(webdata.url_path(os.path.join("a", "내 폴더"), "a"), "%EB%82%B4%20%ED%8F%B4%EB%8D%94/")

    def test_png_size(self):
        self.assertIsNone(webdata.png_size(os.path.join(ROOT, "no-such-file.png")))
