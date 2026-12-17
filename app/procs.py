"""Windows child processes tied to a job object, so nothing survives if this process ends for any reason."""
import ctypes, subprocess, sys
from ctypes import wintypes as w

class _Basic(ctypes.Structure):
    _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", w.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t),
                ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]
class _Ext(ctypes.Structure):
    _fields_ = [("Basic", _Basic), ("io", ctypes.c_uint64 * 6), ("p", ctypes.c_size_t * 4)]

class Job:
    def __init__(self):
        k = self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = w.HANDLE; k.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
        k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
        k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        self.h = k.CreateJobObjectW(None, None)
        x = _Ext(); x.Basic.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if not k.SetInformationJobObject(self.h, 9, ctypes.byref(x), ctypes.sizeof(x)):
            raise ctypes.WinError(ctypes.get_last_error())

    def spawn(self, args, log, cwd=None, env=None):
        f = open(log, "wb")
        p = subprocess.Popen([str(a) for a in args], stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             cwd=cwd, env=env, creationflags=0x08000000)  # no console window
        f.close()
        if not self.k.AssignProcessToJobObject(self.h, int(p._handle)):
            p.kill(); raise ctypes.WinError(ctypes.get_last_error())
        return p

def alert(text, title="Off-Grid Knowledge Drive"):
    ctypes.windll.user32.MessageBoxW(None, text, title, 0x10030)
