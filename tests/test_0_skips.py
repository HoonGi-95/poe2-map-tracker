"""건너뛴 시험의 이름과 까닭을 결과 끝에 한 줄씩 보인다.

`python -m unittest discover -s tests`의 기본 출력은 "OK (skipped=N)"뿐이라 어느 시험이 왜 건너뛰었는지 모른다
(같은 PC에서 시험을 동시에 돌리면 시험용 단축키가 겹쳐 N이 2·3·4로 바뀌었다).

이 파일은 discover가 시험 파일을 불러올 때 불러와지고, 불러올 때 unittest의 기본 결과 클래스
(`unittest.TextTestRunner.resultclass`)를 건너뛴 시험도 적는 것으로 바꾼다. unittest.main은 시험 파일을 모두
불러온 뒤에 실행기를 만들므로 공식 명령 그대로 적용된다. 줄은 실패 목록 뒤, "Ran N tests" 앞에 나온다:

    SKIP test_x.RealTest.test_y: 선택 시험: 환경 변수 X_TEST를 주면 돈다

다른 결과 클래스를 이미 정해 두었으면(다른 실행기) 건드리지 않는다.
"""
import io
import unittest


class SkipListingResult(unittest.TextTestResult):
    def printErrors(self):
        super().printErrors()
        if self.skipped:
            for test, reason in self.skipped:
                self.stream.writeln(f"SKIP {test.id()}: {reason or '(까닭이 적혀 있지 않음)'}")
            self.stream.flush()


if unittest.TextTestRunner.resultclass is unittest.TextTestResult:
    unittest.TextTestRunner.resultclass = SkipListingResult


class TestSkipListing(unittest.TestCase):
    def test_skipped_tests_are_listed_with_reason(self):
        class Sample(unittest.TestCase):
            def test_runs(self):
                pass

            @unittest.skip("까닭 하나")
            def test_skipped(self):
                pass

            def test_skipped_inside(self):
                self.skipTest("")

        out = io.StringIO()
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Sample)
        result = unittest.TextTestRunner(stream=out, verbosity=1).run(suite)
        self.assertIsInstance(result, SkipListingResult)        # 공식 명령의 실행기도 이 결과 클래스를 쓴다
        lines = out.getvalue().splitlines()
        name = f"{Sample.__module__}.{Sample.__qualname__}"
        self.assertIn(f"SKIP {name}.test_skipped: 까닭 하나", lines)
        self.assertIn(f"SKIP {name}.test_skipped_inside: (까닭이 적혀 있지 않음)", lines)
        self.assertLess(lines.index(f"SKIP {name}.test_skipped: 까닭 하나"),
                        next(i for i, line in enumerate(lines) if line.startswith("Ran ")))
        self.assertEqual(sum(line.startswith("SKIP ") for line in lines), 2)


if __name__ == "__main__":
    unittest.main()
