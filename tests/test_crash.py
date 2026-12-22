import subprocess
import sys
import time

import psutil

from reelforge.pipeline import recover
from reelforge.store import Store


def test_killed_worker_recoverable_and_child_dies(tmp_path):
    worker = tmp_path / "worker.py"
    child_pid = tmp_path / "child.pid"
    worker.write_text("""import fcntl,sys
from reelforge.store import Store
from reelforge.process import run
from pathlib import Path
store=Store(Path(sys.argv[1]))
ident=store.create({})
with (store.path(ident)/'worker.lock').open('w') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX)
 run([sys.executable,'-c',"import os,time; from pathlib import Path; Path("+repr(sys.argv[2])+").write_text(str(os.getpid())); time.sleep(30)"])
""")
    proc = subprocess.Popen([sys.executable, str(worker), str(tmp_path / "jobs"), str(child_pid)])
    try:
        deadline = time.monotonic() + 5
        while not child_pid.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert child_pid.exists()
        child = psutil.Process(int(child_pid.read_text()))
        proc.kill()
        proc.wait(timeout=3)
        deadline = time.monotonic() + 3
        alive = True
        while alive and time.monotonic() < deadline:
            try:
                alive = child.is_running() and child.status() != psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:
                alive = False
            if alive:
                time.sleep(0.02)
        assert not alive
        store = Store(tmp_path / "jobs")
        ident = store.jobs()[0]["id"]
        recover(store, ident)
        assert store.get(ident)["state"] == "interrupted"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3)
