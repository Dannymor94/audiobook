"""Opt-in Linux process start gate and parent-death guard, research only.

No TTS or queue operations here. Linux PDEATHSIG is per-thread parent
lifetime protection, not cgroup supervision of arbitrary native subprocesses.
"""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import threading

ENV="AUDIOBOOK_RESEARCH_PROCESS_GUARD"
RELEASE=b"R"


def enabled():
    return os.environ.get(ENV)=="1"


def arm_parent_death(expected_parent):
    if (sys.platform!="linux" or threading.current_thread() is not threading.main_thread()
            or type(expected_parent) is not int or expected_parent<=1):
        raise RuntimeError("PROCESS_GUARD_UNSUPPORTED")
    if os.getppid()!=expected_parent:
        raise RuntimeError("PROCESS_GUARD_PARENT_LOST")
    libc=ctypes.CDLL(None,use_errno=True)
    # PR_SET_PDEATHSIG. Recheck after arming to close the adoption race.
    if libc.prctl(1,signal.SIGKILL,0,0,0)!=0:
        raise RuntimeError("PROCESS_GUARD_ARM_FAILED")
    if os.getppid()!=expected_parent:
        raise RuntimeError("PROCESS_GUARD_PARENT_LOST")


def guard_spawn_parent():
    if enabled():
        import multiprocessing as mp
        parent=mp.parent_process()
        if parent is None:
            raise RuntimeError("PROCESS_GUARD_PARENT_UNKNOWN")
        arm_parent_death(parent.pid)


def gated_run(cmd, *, on_start, **popen_kwargs):
    """Only release the exec gate after the PID persistence callback succeeds."""
    if sys.platform!="linux" or threading.current_thread() is not threading.main_thread():
        raise RuntimeError("PROCESS_GUARD_UNSUPPORTED")
    if on_start is None:
        raise RuntimeError("PROCESS_GUARD_PID_CALLBACK_REQUIRED")
    read_fd,write_fd=os.pipe()
    proc=None
    try:
        try:
            proc=subprocess.Popen([sys.executable,"-m","audiobook.process_guard",
                                   str(os.getpid()),str(read_fd),*cmd],
                                  pass_fds=(read_fd,),**popen_kwargs)
        finally:
            os.close(read_fd)
        try:
            on_start(proc.pid)
            if os.write(write_fd,RELEASE)!=len(RELEASE):
                raise RuntimeError("PROCESS_GUARD_RELEASE_FAILED")
        except Exception as exc:
            raise RuntimeError("PROCESS_GUARD_START_HOLD") from exc
        finally:
            os.close(write_fd)
            write_fd=None
        return proc.wait()
    finally:
        if write_fd is not None:
            os.close(write_fd)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()


def main():
    parent=int(sys.argv[1])
    fd=int(sys.argv[2])
    cmd=sys.argv[3:]
    try:
        arm_parent_death(parent)
        release=os.read(fd,1)
    finally:
        os.close(fd)
    if release!=RELEASE or os.getppid()!=parent or not cmd:
        return 125
    os.execv(cmd[0],cmd)


if __name__=="__main__":
    raise SystemExit(main())
