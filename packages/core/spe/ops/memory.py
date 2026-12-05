"""Return completed batch-processing allocations to memory-limited workers."""
import gc
import sys


def memory_usage():
    """Small, dependency-free worker telemetry; cgroup includes parent/children."""
    result = {}
    if sys.platform.startswith("linux"):
        import resource
        from pathlib import Path
        result["peak_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
        for name in ("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
            path = Path(name)
            if path.is_file():
                result["worker_memory_mib"] = round(int(path.read_text()) / 1024**2, 2)
                break
    return result


def release_processing_memory():
    gc.collect()
    arrow = sys.modules.get('pyarrow')
    if arrow is not None:
        arrow.default_memory_pool().release_unused()
    if sys.platform.startswith('linux'):
        import ctypes
        try:
            # glibc otherwise retains freed large parsing/encoding arenas.
            trim = ctypes.CDLL(None).malloc_trim
        except AttributeError:
            return  # Non-glibc Linux remains supported.
        trim.argtypes = [ctypes.c_size_t]
        trim.restype = ctypes.c_int
        trim(0)
