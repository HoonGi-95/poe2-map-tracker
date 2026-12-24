"""시험이 사용자의 실제 데이터 폴더(%LOCALAPPDATA%\\poe2-tracker)를 만들거나 바꾸지 않게 한다.

`python -m unittest discover -s tests`는 시험 파일을 모두 불러온 뒤에 시험을 돌린다. 이 파일은 이름순으로 가장 먼저
불러와지고, 불러올 때 POE2_TRACKER_DATA가 비어 있으면 임시 폴더를 준다. 그래서 다른 시험과 시험이 띄우는
프로세스는 모두 임시 데이터 폴더를 쓴다(끝나면 지운다). 이미 값이 있으면 그대로 둔다.
"""
import atexit
import os
import shutil
import tempfile
import unittest

from tracker import __main__ as main
from tracker import paths

# watch를 켜는 시험이 GitHub에 새 버전을 묻지 않게 한다(확인 자체의 시험은 test_update.py가 가짜 서버로)
main._real_update_check = main.start_update_check
main.start_update_check = lambda cfg, found: None

if not paths.overridden():
    _TMP = tempfile.mkdtemp(prefix="poe2-tracker-test-data-")
    os.environ[paths.ENV] = _TMP
    atexit.register(shutil.rmtree, _TMP, True)


class TestDataDir(unittest.TestCase):
    def test_tests_never_use_the_real_data_folder(self):
        self.assertTrue(paths.overridden())
        real = paths.data_dir({k: v for k, v in os.environ.items() if k != paths.ENV})
        self.assertNotEqual(os.path.normcase(paths.data_dir()), os.path.normcase(real))


if __name__ == "__main__":
    unittest.main()
