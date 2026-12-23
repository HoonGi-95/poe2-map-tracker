"""창 시험이 끝날 때 그 시험의 Tk 객체를 메인 스레드에서 지운다.

Tk 인터프리터는 만든 스레드(메인 스레드)에서만 지워야 한다. 다른 스레드에서 지워지면 Tcl이
"Tcl_AsyncDelete: async handler deleted by the wrong thread"를 찍고 프로세스를 바로 끝낸다(결과 줄 없이, 종료 코드 3).

창 시험이 끝나도 루트와 창 객체는 시험 객체·콜백과 순환 참조로 묶여 남는다. 그러면 다음 가비지 수집 때 지워지는데,
가비지 수집은 그때 객체를 만들던 아무 스레드에서나 돈다. 전체 시험을 한 프로세스로 돌리면 앞 시험의 루트가 뒤 시험이
띄운 작업 스레드(편집 서버 등)에서 지워지며 죽었다(지금은 지운 빌드 창 시험의 이름 받기 스레드에서 재현).

그래서 창 시험은 setUp 맨 앞에서 `self.addCleanup(tk_cleanup.release, self)`를 부른다. 정리 중 맨 마지막에 돌아
시험 객체의 속성을 비우고 메인 스레드에서 gc.collect()로 그 시험의 Tk 객체를 지운다. 그래도 Tk 루트가 남아 있으면
(다른 스레드나 어딘가가 붙잡고 있으면 나중에 그 스레드에서 지워질 수 있다) 시험을 실패시킨다.
"""
import gc
import threading


def release(test):
    import tkinter

    assert threading.current_thread() is threading.main_thread(), "Tk 객체는 메인 스레드에서 지운다"
    for name in [n for n in vars(test) if not n.startswith("_")]:     # unittest 내부 속성(_로 시작)은 둔다
        delattr(test, name)
    gc.collect()
    left = [o for o in gc.get_objects() if isinstance(o, tkinter.Tk)]
    if left:
        holders = sorted({type(r).__name__ for root in left for r in gc.get_referrers(root) if r is not left})
        del left
        raise AssertionError(f"시험이 끝난 뒤에도 Tk 루트가 남았다(붙잡은 것: {', '.join(holders)}). "
                             "다른 스레드에서 지워지면 프로세스가 죽는다. 스레드를 join하고 참조를 놓을 것.")
