"""Pool con backpressure y cierre: sólo un trabajo pendiente por worker."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import os


class Cancelada(Exception):
    """Cancelación cooperativa solicitada por el usuario."""


def comprobar(cancelar):
    if cancelar is not None and cancelar():
        raise Cancelada()


def workers_duplicados(value=None):
    try:
        return max(1, min(4, int(value if value is not None else os.getenv("VISIONAI_DUP_WORKERS", "2"))))
    except (ValueError, TypeError):
        return 2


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
