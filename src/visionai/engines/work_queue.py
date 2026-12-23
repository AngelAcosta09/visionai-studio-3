"""Pool con backpressure y cierre: sólo un trabajo pendiente por worker."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import os


class Cancelada(Exception):
    """Cancelación cooperativa solicitada por el usuario."""


def comprobar(cancelar):
    if cancelar is not None and cancelar():
        raise Cancelada()


def workers_duplicados(value=None):
    # Balanceado para no saturar al 100% la CPU mientras la GPU hace el cómputo
    # visual (pHash CUDA + DINOv2) y el disco sirve lecturas paralelas.
    defecto = min(6, max(2, (os.cpu_count() or 4) // 4))
    raw = value if value is not None else os.getenv("VISIONAI_DUP_WORKERS")
    if raw is None or str(raw).strip() == "":
        return defecto
    try:
        return max(1, min(16, int(raw)))
    except (ValueError, TypeError):
        return defecto


def completar(fn, items, *, workers, cancelar=None, nombre="visionai-hash"):
    """Produce (entrada, futuro resuelto). Al salir, drena antes de devolver."""
    it = iter(items)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=nombre) as pool:
        pending = {}

        def siguiente():
            comprobar(cancelar)
            item = next(it, None)
            if item is not None:
                pending[pool.submit(fn, item)] = item

        try:
            for _ in range(workers):
                siguiente()
            while pending:
                comprobar(cancelar)
                done, _ = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                for future in done:
                    comprobar(cancelar)
                    yield pending.pop(future), future
                    siguiente()
        finally:
            for future in pending:
                future.cancel()
