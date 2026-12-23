import os
import tempfile
import unittest

from tracker import gamedata
from tracker.png import write_png


class IconFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.path = os.path.join(self.dir, "icon.png")
        write_png(self.path, 4, 4, [bytes(16)] * 4)

    def test_complete_file_is_accepted(self):
        self.assertTrue(gamedata._is_complete_png_file(self.path))

    def test_truncated_file_is_downloaded_again(self):
        with open(self.path, "rb") as f:
            data = f.read()
        with open(self.path, "wb") as f:
            f.write(data[:len(data) // 2])      # 받다가 끊긴 파일
        self.assertFalse(gamedata._is_complete_png_file(self.path))

    def test_missing_or_empty_file_is_downloaded(self):
        self.assertFalse(gamedata._is_complete_png_file(os.path.join(self.dir, "none.png")))
        open(self.path, "wb").close()
        self.assertFalse(gamedata._is_complete_png_file(self.path))

    def test_write_replaces_the_file_only_when_done(self):
        gamedata._write_atomic(self.path, b"new")
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"new")
        self.assertEqual(os.listdir(self.dir), ["icon.png"])    # 임시 파일이 남지 않는다


class PriceListCache(unittest.TestCase):
    CFG = {
        "league": "Standard", "user_agent": "test", "price_list_delay_seconds": 0,
        "price_list_min_age_minutes": 60, "price_list_url": "http://example.invalid/{league}/{type}",
    }

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = gamedata.GameData(tmp.name)
        os.makedirs(self.data.list_dir)
        self.calls = []
        self.reply = (b'{"items": [{"id": "divine", "name": "Divine Orb"}]}', "v1")
        original = gamedata._get
        self.addCleanup(setattr, gamedata, "_get", original)
        gamedata._get = lambda url, ua, etag=None: (self.calls.append((url, etag)), self.reply)[1]

    def age(self, minutes):
        path = os.path.join(self.data.list_dir, "Standard_Currency.json")
        old = os.path.getmtime(path) - minutes * 60
        os.utime(path, (old, old))

    def test_fresh_list_is_not_requested_again(self):
        first = self.data.price_list(self.CFG, "Currency")
        second = self.data.price_list(self.CFG, "Currency")
        self.assertEqual(first, second)
        self.assertEqual(first[0]["id"], "divine")
        self.assertEqual(len(self.calls), 1)

    def test_old_list_is_requested_with_its_etag_and_kept_when_unchanged(self):
        self.data.price_list(self.CFG, "Currency")
        self.age(61)
        self.reply = (None, "v1")                   # 304: 바뀌지 않음
        items = self.data.price_list(self.CFG, "Currency")
        self.assertEqual(items[0]["id"], "divine")
        self.assertEqual([etag for _, etag in self.calls], [None, "v1"])
        self.data.price_list(self.CFG, "Currency")  # 방금 확인했으므로 다시 요청하지 않는다
        self.assertEqual(len(self.calls), 2)

    def test_changed_list_replaces_the_stored_one(self):
        self.data.price_list(self.CFG, "Currency")
        self.age(61)
        self.reply = (b'{"items": [{"id": "exalted", "name": "Exalted Orb"}]}', "v2")
        self.assertEqual(self.data.price_list(self.CFG, "Currency")[0]["id"], "exalted")


if __name__ == "__main__":
    unittest.main()
