"""Exercise the real supervisor and UI against an isolated replay, interrupting only our own child."""
from contextlib import contextmanager
from pathlib import Path
import sys
from threading import Event, Thread
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/engine"))
from evidence.storage import Store
from monument import supervisor
from monument.schedule import inspect

launch = supervisor.launch
interrupted = Event()


@contextmanager
def interrupt_once(store, request):
    with launch(store, request) as child:
        done = Event()

        def interrupt():
            while not done.wait(.05) and child.poll() is None:
                if len(inspect(store).receipts) == 4:
                    child.kill()
                    interrupted.set()
                    return

        thread = Thread(target=interrupt)
        if not interrupted.is_set():
            thread.start()
        try:
            yield child
        finally:
            done.set()
            if thread.ident is not None:
                thread.join(timeout=5)


def main():
    profile = Path(sys.argv[1]).resolve(strict=True)
    if (profile.parent.parent != (ROOT / "outputs/verification").resolve()
            or not profile.parent.name.startswith("monument-ui-") or profile.name != "FLAGSHIP"):
        raise ValueError("Only a disposable UI verification profile can run this drill")
    store = Store(profile / "evidence")
    original = inspect(store)
    if original.state != "paused" or len(original.receipts) != 2:
        raise ValueError("Expected the two-snapshot fixture prefix")
    with patch.object(supervisor, "launch", interrupt_once):
        result = supervisor.supervise(store, original.plan, Event(), restarts=1)
    if (not interrupted.is_set() or result.schedule.state != "complete"
            or result.supervisor.latest.attempt != 2 or result.schedule.receipts[:2] != original.receipts):
        raise ValueError("Interrupted playback did not reconcile")


if __name__ == "__main__":
    main()
