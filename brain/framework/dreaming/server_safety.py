"""Read live memory pressure and disk free space; never shed other work.

Windows reads the commit charge against the commit limit. Elsewhere the fraction is the memory in use
(total less available, from psutil, /proc/meminfo or macOS vm_stat); the same 98.5 pct and 3 GiB floors apply.
psutil is optional: the package installs no Python module, so each reading has a fallback without it."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys

def _posix_fraction():
    try:
        import psutil
        vm = psutil.virtual_memory()
        return 1 - vm.available/vm.total
    except Exception:
        pass
    if sys.platform == 'darwin':
        return _mac_fraction()
    info = {}
    with open('/proc/meminfo') as fh:
        for line in fh:
            key, _, rest = line.partition(':')
            info[key] = int(rest.split()[0])
    return 1 - info['MemAvailable']/info['MemTotal']

def _mac_fraction():
    """macOS without psutil: available is free + inactive + speculative pages (what psutil reports), from vm_stat;
    the total from sysctl hw.memsize."""
    total = int(subprocess.run(['/usr/sbin/sysctl', '-n', 'hw.memsize'], capture_output=True, text=True,
                               check=True, timeout=10).stdout.strip())
    out = subprocess.run(['/usr/bin/vm_stat'], capture_output=True, text=True, check=True, timeout=10).stdout
    page = int(out.split('page size of', 1)[1].split()[0])
    pages = {}
    for line in out.splitlines()[1:]:
        key, _, rest = line.partition(':')
        rest = rest.strip().rstrip('.')
        if rest.isdigit():
            pages[key.strip()] = int(rest)
    available = (pages['Pages free'] + pages['Pages inactive'] + pages.get('Pages speculative', 0))*page
    return 1 - available/total

def resources():
    if os.name != 'nt':
        fraction = _posix_fraction()
        free = shutil.disk_usage(Path.home()).free/(1024**3)
        return dict(commit_fraction=fraction,c_free_gib=free,allowed=int(fraction < .985 and free > 3))
    class Performance(ctypes.Structure):
        _fields_ = [('cb',ctypes.c_ulong)] + [(name,ctypes.c_size_t) for name in (
            'CommitTotal','CommitLimit','CommitPeak','PhysicalTotal','PhysicalAvailable','SystemCache',
            'KernelTotal','KernelPaged','KernelNonpaged','PageSize')] + [
            ('HandleCount',ctypes.c_ulong),('ProcessCount',ctypes.c_ulong),('ThreadCount',ctypes.c_ulong)]
    data = Performance()
    data.cb = ctypes.sizeof(data)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(data),ctypes.sizeof(data)):
        raise ctypes.WinError()
    fraction = data.CommitTotal/data.CommitLimit
    free = shutil.disk_usage(Path.home().anchor).free/(1024**3)
    return dict(commit_fraction=fraction,c_free_gib=free,allowed=int(fraction < .985 and free > 3))

def resident():
    try:
        import psutil
    except ImportError:
        return _resident_fallback()
    mem = psutil.Process().memory_info()
    return dict(rss_bytes=mem.rss,private_bytes=getattr(mem,'private',mem.rss))

def _resident_fallback():
    """This process's memory without psutil. Windows: GetProcessMemoryInfo (working set and private bytes, what
    psutil reads). Linux: /proc/self/statm. macOS: ps. Last resort: the peak resident size, an upper bound."""
    if os.name == 'nt':
        class Counters(ctypes.Structure):
            _fields_ = [('cb',ctypes.c_ulong),('PageFaultCount',ctypes.c_ulong)] + [(name,ctypes.c_size_t) for name in (
                'PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage',
                'QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage',
                'PrivateUsage')]
        data = Counters()
        data.cb = ctypes.sizeof(data)
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p   # without it the -1 pseudo-handle is truncated
        psapi = ctypes.windll.psapi
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(data), data.cb):
            raise ctypes.WinError()
        return dict(rss_bytes=data.WorkingSetSize,private_bytes=data.PrivateUsage)
    try:
        with open('/proc/self/statm') as fh:
            rss = int(fh.read().split()[1])*os.sysconf('SC_PAGE_SIZE')
        return dict(rss_bytes=rss,private_bytes=rss)
    except OSError:
        pass
    try:
        out = subprocess.run(['/bin/ps', '-o', 'rss=', '-p', str(os.getpid())], capture_output=True, text=True,
                             check=True, timeout=10).stdout
        rss = int(out.split()[0])*1024
    except Exception:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss = peak if sys.platform == 'darwin' else peak*1024   # bytes on macOS, KiB on Linux
    return dict(rss_bytes=rss,private_bytes=rss)
