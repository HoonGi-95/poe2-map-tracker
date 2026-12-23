"""옵션 분석 구간의 재현 시뮬레이션(리뷰 #34). 효과가 0인데 '뚜렷함'(clear)이 얼마나 자주 나오는지.

모의 자료: 묶음마다 판 runs개. 묶음 수준은 평균 1, 표준편차 batch_sd(0 아래는 0.05로). 판 잡음은 표준편차 run_sd.
판 하나는 600초, 가치 = 묶음 수준 x (1 + 판 잡음). 있는 쪽과 없는 쪽에 묶음을 같은 수(m)만큼 둔다. 옵션 효과는 0.
직접 돌리기: python tests/options_sim.py
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tracker import options_report as opt  # noqa: E402


def side(rng, first_batch, m, runs, batch_sd, run_sd):
    out = []
    for b in range(m):
        level = max(0.05, rng.gauss(1.0, batch_sd))
        for _ in range(runs):
            r = opt._Run(len(out), first_batch + b, 600.0)
            r.divine = max(0.0, level * (1 + rng.gauss(0, run_sd)))
            out.append(r)
    return out


def clear_rate(m, sims=300, runs=10, batch_sd=0.4, run_sd=0.15, kind=opt.TABLET, seed=1, other=None):
    """(clear 비율, 구간이 0을 포함하지 않은 비율(표본 적음 무시)). m: 있는 쪽 묶음 수, other: 없는 쪽(없으면 m)."""
    rng = random.Random(seed)
    clear = outside = 0
    for i in range(sims):
        a = side(rng, 0, m, runs, batch_sd, run_sd)
        b = side(rng, 10000, m if other is None else other, runs, batch_sd, run_sd)
        got = opt.compare(a, b, True, f"sim{i}", kind)
        clear += got["clear"]
        iv = got["interval"]
        outside += bool(iv and (iv[0] > 0 or iv[1] < 0))
    return clear / sims, outside / sims


def tablet_power(m, effect, sims=200, seed=5, other=None):
    """서판 옵션에 효과(effect, 0.2 = +20%)가 있을 때 clear 비율. m: 있는 쪽 묶음 수, other: 없는 쪽(없으면 m)."""
    rng = random.Random(seed)
    hits = 0
    for i in range(sims):
        a = side(rng, 0, m, 10, 0.4, 0.15)
        b = side(rng, 10000, m if other is None else other, 10, 0.4, 0.15)
        for r in a:
            r.divine *= 1 + effect
        hits += opt.compare(a, b, True, f"t{i}")["clear"]
    return hits / sims


def waystone_rate(m, effect, sims=200, batch_sd=0.4, run_sd=0.15, share=0.5, seed=2):
    """경로석 옵션: 묶음 m개(판 10개씩)에서 판마다 share 확률로 옵션이 있다. 효과(effect)가 있을 때 clear 비율."""
    rng = random.Random(seed)
    hits = 0
    for i in range(sims):
        w, wo = [], []
        for b in range(m):
            level = max(0.05, rng.gauss(1.0, batch_sd))
            for _ in range(10):
                has = rng.random() < share
                r = opt._Run(len(w) + len(wo), b, 600.0)
                r.divine = max(0.0, level * (1 + rng.gauss(0, run_sd)) * ((1 + effect) if has else 1))
                (w if has else wo).append(r)
        hits += opt.compare(w, wo, True, f"w{i}", opt.WAYSTONE)["clear"]
    return hits / sims


if __name__ == "__main__":
    print("효과 0, 묶음 수준 sd 0.4, 판 잡음 0.15 (서판 옵션, 300번)")
    for m in (2, 3, 5, 10, 20, 40):
        c, o = clear_rate(m)
        print(f"  한쪽 묶음 {m:>2} (판 {m * 10:>3}): clear {c:.0%}, 0을 포함하지 않음 {o:.0%}")
    print("있는 쪽 / 없는 쪽 묶음이 다를 때 (서판 옵션, 효과 0은 300번, +20%는 200번)")
    for m, other in ((3, 3), (5, 5), (3, 20), (4, 40), (10, 60), (3, 60), (20, 20)):
        c, o = clear_rate(m, other=other)
        print(f"  {m:>2} / {other:>2}: 효과 0 clear {c:.1%} (0을 포함하지 않음 {o:.1%}), "
              f"효과 +20% clear {tablet_power(m, 0.2, other=other):.1%}")
    print("효과 0, 묶음 차이 없음(sd 0) (서판 옵션, 300번)")
    for m in (3, 10):
        print(f"  한쪽 묶음 {m:>2}: clear {clear_rate(m, batch_sd=0.0)[0]:.0%}")
    print("서판 옵션 효과 +20% (200번)")
    for m in (5, 10, 20, 40):
        print(f"  한쪽 묶음 {m:>2}: clear {tablet_power(m, 0.2):.0%}")
    print("경로석 옵션(묶음 안에서 판의 절반) (200번)")
    for effect in (0.0, 0.1):
        for m in (3, 10, 30):
            print(f"  효과 {effect:+.0%}, 묶음 {m:>2} (판 {m * 10}): clear {waystone_rate(m, effect):.0%}")
