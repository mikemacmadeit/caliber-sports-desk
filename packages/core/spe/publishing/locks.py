"""Lane locks with no desk imports, so a parent can stay inside a 512 MB worker."""

from contextlib import contextmanager

from sqlalchemy import text

from spe.db.session import get_engine


@contextmanager
def lane_lock(lane):
    # Session-level advisory locks remain held across commits and release on crash.
    # The database drops a socket after several minutes. Hold the lock on a
    # connection that is renewed before that, and never fail the lane because
    # the unlock itself finds a dead socket.
    if get_engine().dialect.name == "postgresql":
        import threading
        import time

        key = {"odds": 81301, "inputs": 81302, "settlement": 81303, "touchdowns": 81304}[lane]
        state = {"held": False}
        stop = threading.Event()
        ready = threading.Event()

        def _keep():
            failures = 0
            while not stop.is_set():
                conn = None
                try:
                    conn = get_engine().connect()
                    locked = bool(conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar())
                    conn.commit()
                    state["held"] = locked
                    ready.set()
                    if not locked:
                        return
                    failures = 0
                    opened = time.monotonic()
                    while not stop.is_set() and time.monotonic() - opened < 150:
                        if stop.wait(20):
                            break
                        conn.execute(text("SELECT 1"))
                        conn.commit()
                except Exception:
                    state["held"] = False
                    failures += 1
                    if not ready.is_set() and failures >= 3:
                        ready.set()
                        return
                    if stop.is_set():
                        return
                    time.sleep(1)
                    continue
                finally:
                    if conn is not None:
                        try:
                            if state["held"]:
                                conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                                conn.commit()
                        except Exception:
                            pass
                        try:
                            conn.close()
                        except Exception:
                            pass
            state["held"] = False

        keeper = threading.Thread(target=_keep, name=f"lane-lock-{lane}", daemon=True)
        keeper.start()
        ready.wait(15)
        try:
            yield bool(state["held"])
        finally:
            stop.set()
            keeper.join(timeout=5)
    else:
        import os

        from spe.config import settings

        lock_path = settings.parquet_dir.parent / f"production-{lane}.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # Opening with "w" truncates the file and raises PermissionError on
            # Windows while another job already holds it. That crashed the lane
            # instead of reporting it busy.
            file = open(lock_path, "a+b")
        except OSError:
            yield False
            return
        acquired = False
        try:
            try:
                if os.name == "nt":
                    import msvcrt

                    if file.seek(0, os.SEEK_END) < 1:
                        file.write(b"0")
                        file.flush()
                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError:
                acquired = False
            yield acquired
        finally:
            if acquired:
                if os.name == "nt":
                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(file.fileno(), fcntl.LOCK_UN)
            file.close()
