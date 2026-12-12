"""Background job (separate calibre worker process): looks up the books and returns the rows."""

__license__ = "GPL v3"

import time

try:
    load_translations()   # noqa: F821
except NameError:
    pass


def procesar_libros(libros, cache, ignorar, contacto, idioma, hilos=3, notification=lambda x, y: x):
    from calibre_plugins.author_age import core as N
    N.configurar(cache=cache, ignorar=ignorar, contacto=contacto, idioma=idioma)
    N.cargar_cache()
    print(_("Cache: {0} saved responses").format(len(N._cache)), flush=True)
    print("User-Agent: " + N.UA, flush=True)
    inicio = time.time()
    notification(0.01, _("Author Age"))

    def aviso(i, total, f):
        print(f"[{i}/{total}] {N.texto_estado(f['estado'])}: {f['titulo'][:50]} — {f['autor'][:30]}"
              + (f"  ({f['motivo']})" if f["motivo"] else ""), flush=True)
        notification(i / total, _("Author Age: {0} of {1}").format(i, total))

    filas = N.procesar_lote(libros, hilos=hilos, aviso=aviso)
    print(_("Finished in {0} s").format(int(time.time() - inicio)), flush=True)
    return filas
