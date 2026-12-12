"""Builds the calibre plugin «Author Age.zip» from the plugin/ folder.

- Extracts the translatable strings (_("...") calls) into plugin/translations/messages.pot.
- Checks that every .po file has all of them (and warns about missing or obsolete ones).
- Compiles each .po into .mo.
- Zips plugin/ (without __pycache__ or .po/.pot sources).
"""
import ast, glob, os, struct, sys, zipfile

CARPETA = os.path.dirname(os.path.abspath(__file__))
ORIGEN = os.path.join(CARPETA, "plugin")
TRAD = os.path.join(ORIGEN, "translations")
DESTINO = os.path.join(CARPETA, "Author Age.zip")


def cadenas():
    """{msgid: [file:line, ...]} of the _() calls with a literal string."""
    out = {}
    for ruta in sorted(glob.glob(os.path.join(ORIGEN, "*.py"))):
        arbol = ast.parse(open(ruta, encoding="utf-8").read())
        for n in ast.walk(arbol):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("_", "N_") and n.args
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
                out.setdefault(n.args[0].value, []).append(f"{os.path.basename(ruta)}:{n.lineno}")
    return out


def po_escapar(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")


def po_leer(ruta):
    """{msgid: msgstr} of a simple .po file (msgid/msgstr, multi-line strings, no plurals or contexts)."""
    def literal(linea):
        return ast.literal_eval(linea)
    datos, actual, campo = {}, {"msgid": None, "msgstr": None}, None
    for linea in open(ruta, encoding="utf-8").read().splitlines() + [""]:
        linea = linea.strip()
        if linea.startswith("msgid "):
            if actual["msgid"] is not None:
                datos[actual["msgid"]] = actual["msgstr"]
            actual, campo = {"msgid": literal(linea[6:]), "msgstr": ""}, "msgid"
        elif linea.startswith("msgstr "):
            actual["msgstr"], campo = literal(linea[7:]), "msgstr"
        elif linea.startswith('"') and campo:
            actual[campo] += literal(linea)
        elif not linea or linea.startswith("#"):
            campo = None if not linea else campo
    if actual["msgid"] is not None:
        datos[actual["msgid"]] = actual["msgstr"]
    return datos


def mo_escribir(datos, ruta):
    """GNU .mo file (the format gettext reads)."""
    claves = sorted(datos)
    ids = [k.encode("utf-8") for k in claves]
    strs = [datos[k].encode("utf-8") for k in claves]
    n = len(claves)
    inicio_ids = 7 * 4
    inicio_strs = inicio_ids + n * 8
    datos_ini = inicio_strs + n * 8
    tabla_ids, tabla_strs, cuerpo = [], [], b""
    for b in ids:
        tabla_ids.append((len(b), datos_ini + len(cuerpo)))
        cuerpo += b + b"\0"
    for b in strs:
        tabla_strs.append((len(b), datos_ini + len(cuerpo)))
        cuerpo += b + b"\0"
    with open(ruta, "wb") as f:
        f.write(struct.pack("<7I", 0x950412de, 0, n, inicio_ids, inicio_strs, 0, 0))
        for l, o in tabla_ids:
            f.write(struct.pack("<2I", l, o))
        for l, o in tabla_strs:
            f.write(struct.pack("<2I", l, o))
        f.write(cuerpo)


def main():
    textos = cadenas()
    os.makedirs(TRAD, exist_ok=True)
    with open(os.path.join(TRAD, "messages.pot"), "w", encoding="utf-8", newline="\n") as f:
        f.write('msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n')
        for k, donde in textos.items():
            f.write(f"#: {' '.join(donde)}\nmsgid \"{po_escapar(k)}\"\nmsgstr \"\"\n\n")
    ok = True
    for po in sorted(glob.glob(os.path.join(TRAD, "*.po"))):
        datos = po_leer(po)
        cabecera = datos.pop("", "Content-Type: text/plain; charset=UTF-8\n")
        faltan = [k for k in textos if not datos.get(k)]
        sobran = [k for k in datos if k not in textos]
        nombre = os.path.basename(po)
        for k in faltan:
            print(f"⚠ {nombre}: missing translation: {k!r}")
            ok = False
        for k in sobran:
            print(f"  {nombre}: obsolete (not used): {k!r}")
        traducidos = {k: v for k, v in datos.items() if v and k in textos}
        traducidos[""] = cabecera
        mo_escribir(traducidos, po[:-3] + ".mo")
        print(f"{nombre}: {len(textos) - len(faltan)} of {len(textos)} strings translated")
    with zipfile.ZipFile(DESTINO, "w", zipfile.ZIP_DEFLATED) as z:
        for raiz, dirs, archivos in os.walk(ORIGEN):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for a in sorted(archivos):
                if a.endswith((".po", ".pot")):
                    continue
                ruta = os.path.join(raiz, a)
                z.write(ruta, os.path.relpath(ruta, ORIGEN).replace(os.sep, "/"))
    print("Created:", DESTINO)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
