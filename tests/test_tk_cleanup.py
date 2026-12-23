"""tk_cleanup.release: 창 시험이 끝날 때 Tk 루트를 메인 스레드에서 지우고, 남으면 실패시키는지."""
import gc
import sys
import unittest
import weakref
from types import SimpleNamespace

import tk_cleanup


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class Release(unittest.TestCase):
    def make(self):
        import tkinter as tk
        holder = SimpleNamespace()
        holder.root = tk.Tk()
        holder.root.withdraw()
        holder.var = tk.StringVar(holder.root, "x")
        holder.me = holder                  # 창 시험처럼 순환 참조로 묶인 루트
        holder.root.update()
        holder.root.destroy()
        return holder

    def test_root_in_a_cycle_is_freed_now(self):
        gc.disable()                        # release가 아니면 지워지지 않게
        self.addCleanup(gc.enable)
        holder = self.make()
        ref = weakref.ref(holder.root)
        tk_cleanup.release(holder)
        self.assertIsNone(ref())
        self.assertEqual(vars(holder), {})

    def test_root_kept_elsewhere_fails(self):
        holder = self.make()
        keep = [holder.root]
        with self.assertRaisesRegex(AssertionError, "Tk 루트가 남았다"):
            tk_cleanup.release(holder)
        keep.clear()
        gc.collect()                        # 메인 스레드에서 지운다


if __name__ == "__main__":
    unittest.main()
