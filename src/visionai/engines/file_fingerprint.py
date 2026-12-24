"""Primitivas de solo lectura para el embudo de duplicados exactos."""
import hashlib
import os
from stat import S_ISREG

from .work_queue import comprobar

SAMPLE = 64 << 10
BLOCK = 512 << 10


def signature(st):
    # La identidad evita reutilizar la huella si otra entrada sustituye al archivo.
    # En Windows 3.12 stat y fstat usan APIs distintas para ctime.
    return f"{st.st_size}:{st.st_mtime_ns}:{st.st_dev}:{st.st_ino}"


def digest(path, expected, *, partial, cancelar=None):
    """Devuelve (digest o None, bytes leídos); jamás abre un archivo para escribir."""
    read = 0
    try:
        comprobar(cancelar)
        with path.open("rb", buffering=0) as f:
            st = os.fstat(f.fileno())
            if not S_ISREG(st.st_mode) or signature(st) != expected:
                return None, read
            h = hashlib.sha256()
            if partial:
                header = f.read(SAMPLE)
                h.update(header)
                read += len(header)
                comprobar(cancelar)
                if st.st_size > SAMPLE:
                    f.seek(max(SAMPLE, st.st_size - SAMPLE))
                    tail = f.read(SAMPLE)
                    h.update(tail)
                    read += len(tail)
            else:
                buf = memoryview(bytearray(BLOCK))
                while True:
                    comprobar(cancelar)
                    n = f.readinto(buf)
                    if not n:
                        break
                    read += n
                    h.update(buf[:n])
            comprobar(cancelar)
            if (not partial and read != st.st_size) or signature(os.fstat(f.fileno())) != expected:
                return None, read
        return (h.hexdigest() if signature(path.stat()) == expected else None), read
    except OSError:
        return None, read


_DIGEST_NATIVO = digest
