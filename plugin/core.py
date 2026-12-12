"""Lógica común de edad_autor (script de consola y plugin de Calibre).

Año de primera publicación de un libro y año de nacimiento de su primer autor: página de información
del EPUB (ePubLibre), Wikidata y Open Library, con comprobaciones, IGNORAR (ignorar.txt) y caché.
Sin dependencias de Calibre: cada libro es un dict con id, title, authors ("A & B"), identifiers,
pubdate y formats (rutas de los archivos).

Antes de usarlo: configurar(cache=..., ignorar=..., contacto=...).
"""

__license__ = "GPL v3"

import csv, difflib, json, os, re, threading, time
import html, http.client, posixpath, unicodedata, urllib.error, urllib.parse, urllib.request, zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

try:
    load_translations()   # noqa: F821 (plugin de Calibre: define _ con translations/<idioma>.mo)
except NameError:         # script de consola: siempre en español
    import gettext
    _mo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "translations", "es.mo")
    if os.path.exists(_mo):
        with open(_mo, "rb") as _f:
            _ = gettext.GNUTranslations(_f).gettext
    else:
        def _(s):
            return s

VERSION = "1.0.0"
URL_PROYECTO = "https://github.com/jmarinlorenzo-hub/calibre-author-age"
CACHE = None          # ruta del archivo de caché (configurar)
IGNORAR_TXT = None    # ruta de ignorar.txt (configurar)
CONTACTO = ""         # contacto opcional del usuario para el User-Agent
IDIOMA_UI = "en"      # idioma de la interfaz: también se busca en él
UA = ""


def configurar(cache=None, ignorar=None, contacto=None, idioma=None):
    global CACHE, IGNORAR_TXT, CONTACTO, UA, IDIOMA_UI, _reglas_ignorar
    if cache is not None:
        CACHE = cache
    if ignorar is not None:
        IGNORAR_TXT = ignorar
        _reglas_ignorar = None
    if contacto is not None:
        CONTACTO = contacto.strip()
    if idioma:
        IDIOMA_UI = codigo_idioma(idioma) or IDIOMA_UI
    UA = f"AuthorAge-calibre-plugin/{VERSION} ({URL_PROYECTO}" + (f"; {CONTACTO}" if CONTACTO else "") + ")"


# ---------------------------------------------------------------- idiomas
ISO3 = {"spa": "es", "eng": "en", "fra": "fr", "fre": "fr", "ita": "it", "deu": "de", "ger": "de", "por": "pt",
        "cat": "ca", "glg": "gl", "eus": "eu", "baq": "eu", "nld": "nl", "dut": "nl", "rus": "ru", "jpn": "ja",
        "zho": "zh", "chi": "zh", "pol": "pl", "swe": "sv", "dan": "da", "nor": "no", "nob": "nb", "fin": "fi",
        "ces": "cs", "cze": "cs", "hun": "hu", "ron": "ro", "rum": "ro", "ell": "el", "gre": "el", "tur": "tr",
        "ara": "ar", "heb": "he", "lat": "la", "ukr": "uk", "kor": "ko", "hin": "hi"}


def codigo_idioma(c):
    """'spa', 'es', 'es_ES' -> 'es'; desconocido -> ''."""
    c = (c or "").strip().lower().replace("-", "_").split("_")[0]
    if len(c) == 2:
        return c
    return ISO3.get(c, "")


def orden_idiomas(idiomas):
    """Sin repetir; español e inglés primero (así las claves de la caché no cambian) y el resto detrás."""
    idiomas = [i for i in dict.fromkeys(idiomas) if i]
    prio = [i for i in ("es", "en") if i in idiomas]
    return prio + sorted(i for i in idiomas if i not in prio)


_hilo = threading.local()   # por hilo: idiomas del libro en curso y fallos de red


def idiomas_busqueda():
    return getattr(_hilo, "idiomas", None) or orden_idiomas(["en", IDIOMA_UI])


configurar()
PAUSA = 1.0     # segundos entre consultas a Open Library
PAUSA_WD = 1.0  # segundos entre consultas a Wikidata
LIMITE_SEGUIDOS = 3   # tras tantos 429 seguidos, pausa larga
PAUSA_LARGA = 120     # segundos
EDAD_MIN, EDAD_MAX = 22, 85   # fuera de este rango: DUDOSO "edad poco habitual, revisar"
# IGNORAR, regla 1: autores colectivos o anónimos, en varios idiomas
COLECTIVO = re.compile(r"^\s*(v\.?\s*v\.?\s*a\.?\s*a\.?|a\.?\s*a\.?\s*v\.?\s*v\.?|varios( autores)?|various( authors)?|"
                       r"an[oó]nim[oa]|anonymous|anonyme|anonym|divers|collectif|autori vari|verschiedene|diversos|"
                       r"v[aá]rios( autores)?|administra(dor|tor)|admin|owner|user|usuario|propietario)\s*$", re.I)
# Autor que falta: el «Desconocido» que pone Calibre, en varios idiomas (DUDOSO, no IGNORAR)
DESCONOCIDO = re.compile(r"^\s*((autor|author)\s+)?(desconocido|unknown|inconnu|sconosciuto|unbekannt|"
                         r"desconhecido|onbekend)\s*$", re.I)
# IGNORAR, regla 2: lo que no es un libro de autor
ORGANIZACION = re.compile(r"\b(corporation|corp\.|inc\.?|ltd\.?|llc|gmbh|agencia|agency|agence|ministerio|ministry|"
                          r"minist[eè]re|departamento|department|gobierno|government|gouvernement|ayuntamiento)\b",
                          re.I)
USUARIO = re.compile(r"^[A-Za-z]+\d{2,}$")                 # nombre de usuario, p. ej. MJBerggr1504
NO_LIBRO = re.compile(r"\.(pdf|docx?|txt|indd)$|^microsoft word\b|quick start guide", re.I)
# Recopilaciones de un solo autor: se procesan, con un aviso
RECOPILACION = re.compile(r"antolog|anthology|recopilaci|\bcuentos\b|\brelatos\b|obras? completas?|"
                          r"poes[ií]a completa|narrativa completa|ensayos completos|complete works|collected|"
                          r"selected (stories|poems)|short stories|recueil|[oœ]uvres compl[eè]tes|racconti|"
                          r"opere complete|gesammelte|s[aä]mtliche", re.I)
# Título con forma "Apellido, Nombre" (título y autor intercambiados en Calibre)
PARECE_NOMBRE = re.compile(r"^[A-ZÁÉÍÓÚÑ][\w'\-]+( [A-ZÁÉÍÓÚÑ][\w'\-]+)?, [A-ZÁÉÍÓÚÑ][\w.\-]+( [\w.\-]+){0,2}$")
CAMPOS_CSV = ["id", "titulo", "titulo_original", "autor", "anio_nac", "anio_1a_pub", "edad", "fuente", "confianza",
              "estado", "motivo", "autor_fiable", "candidato", "wikidata_autor", "obra",
              "enlace_wikidata", "enlace_openlibrary", "enlace_google"]


def N_(s):
    """Marca un texto para traducir sin traducirlo aún (se traduce al usarlo con _)."""
    return s


# cabeceras del CSV (en inglés; en español salen las claves de siempre)
CABECERAS = {"id": N_("id"), "titulo": N_("title"), "titulo_original": N_("original_title"), "autor": N_("author"),
             "anio_nac": N_("birth_year"), "anio_1a_pub": N_("first_pub_year"), "edad": N_("age"), "fuente": N_("source"),
             "confianza": N_("confidence"), "estado": N_("status"), "motivo": N_("reason"), "autor_fiable": N_("reliable_author"),
             "candidato": N_("candidate"), "wikidata_autor": N_("wikidata_author"), "obra": N_("work"),
             "enlace_wikidata": N_("link_wikidata"), "enlace_openlibrary": N_("link_openlibrary"),
             "enlace_google": N_("link_google")}


def texto_estado(e):
    return {"OK": _("OK"), "DUDOSO": _("DOUBTFUL"), "IGNORAR": _("IGNORED")}.get(e, e)


def texto_confianza(c):
    return {"alta": _("high"), "media": _("medium"), "baja": _("low")}.get(c, c)


def texto_si_no(v):
    return _("yes") if v == "sí" else _("no") if v == "no" else v

# ---------------------------------------------------------------- caché y red
_cache, _ultima = {}, {}


# Lo que se guarda de cada respuesta: solo lo que usa el script (mismas claves y estructura)
PROPIEDADES = ("P31", "P50", "P106", "P569", "P570", "P577", "P571", "P629")


def _valores(d):
    """{idioma: {"value": v}} -> los textos distintos, en la misma forma."""
    vistos = list(dict.fromkeys(x["value"] for x in (d or {}).values() if isinstance(x, dict) and "value" in x))
    return {str(k): {"value": v} for k, v in enumerate(vistos)}


def _entidad(e):
    if not isinstance(e, dict) or "reducida" in e:
        return e
    out = {"reducida": 1}
    if "labels" in e:
        out["labels"] = _valores(e["labels"])
    if "descriptions" in e:
        out["descriptions"] = _valores(e["descriptions"])
    if "aliases" in e:
        al = list(dict.fromkeys(x["value"] for v in e["aliases"].values() for x in v if "value" in x))
        out["aliases"] = {"_": [{"value": v} for v in al]} if al else {}
    if "claims" in e:
        cl = {}
        for prop in PROPIEDADES:
            vals = []
            for c in e["claims"].get(prop, []):
                v = c.get("mainsnak", {}).get("datavalue", {}).get("value", {})
                if isinstance(v, dict) and ("id" in v or "time" in v):
                    vals.append({"mainsnak": {"datavalue": {"value": {k: v[k] for k in ("id", "time") if k in v}}}})
            if vals:
                cl[prop] = vals
        out["claims"] = cl
    if "sitelinks" in e:
        out["n_sitelinks"] = len(e["sitelinks"])
    if "n_sitelinks" in e:
        out["n_sitelinks"] = e["n_sitelinks"]
    return out


def reducir(clave, datos):
    """Recorta una respuesta de la API a los campos que lee el script. Idempotente."""
    if not isinstance(datos, dict):
        return datos
    tipo = clave.split(":", 1)[0]
    if tipo == "wds":      # wbsearchentities
        return {"search": [{"id": r["id"], "label": r.get("label", ""),
                            "match": {"text": r.get("match", {}).get("text", "")},
                            "aliases": r.get("aliases", [])} for r in datos.get("search", [])]}
    if tipo == "wde":      # wbgetentities
        return {"entities": {i: _entidad(e) for i, e in datos.get("entities", {}).items()}}
    if tipo == "wdq":      # buscador de texto completo
        return {"query": {"search": [{"title": r["title"]} for r in datos.get("query", {}).get("search", [])]}}
    if tipo == "ols":      # Open Library, búsqueda
        docs = []
        for d in datos.get("docs", []):
            x = {k: d[k] for k in ("key", "title", "first_publish_year", "author_name", "author_key") if k in d}
            if "editions" in d:
                x["editions"] = {"docs": [{"title": e.get("title", "")} for e in d["editions"].get("docs", [])]}
            docs.append(x)
        return {"docs": docs}
    if tipo == "ola":      # Open Library, autor
        return {"birth_date": datos.get("birth_date")} if "birth_date" in datos else {}
    return datos


def n_sitelinks(e):
    return e.get("n_sitelinks", len(e.get("sitelinks", {})))


def cargar_cache():
    _cache.clear()
    if CACHE and os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            _cache.update(json.load(f))
        malos = [k for k, v in _cache.items() if not respuesta_valida(v)]
        for k in malos:                    # errores guardados por versiones anteriores
            del _cache[k]
        if malos:
            print(_("Cache: discarded {0} error responses saved earlier; they will be queried again.").format(len(malos)))
        for k, v in _cache.items():        # formato antiguo (respuestas completas): se recorta
            _cache[k] = reducir(k, v)


_guardando = threading.Lock()


def guardar_cache():
    if not CACHE:
        return
    with _guardando:
        os.makedirs(os.path.dirname(os.path.abspath(CACHE)), exist_ok=True)
        copia = dict(_cache)               # copia atómica: los otros hilos pueden seguir añadiendo
        tmp = CACHE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(copia, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, CACHE)


class ErrorRed(RuntimeError):
    """Fallo de red, bloqueo o servicio saturado: nunca se guarda en la caché."""


_seguidos_429 = [0]  # respuestas 429/503 seguidas (cualquier respuesta buena lo pone a 0)
_bloqueos, _bloqueo_global = {}, threading.Lock()


def fallos_red():
    """Consultas fallidas en este hilo (para marcar el libro como «error de red»)."""
    return getattr(_hilo, "fallos", 0)


def _bloqueo(host):
    """Una sola consulta en curso por servicio, aunque se procesen varios libros a la vez."""
    with _bloqueo_global:
        return _bloqueos.setdefault(host, threading.Lock())


def respuesta_valida(datos):
    # Wikidata responde a veces 200 con {"error": ...} (p. ej. cirrussearch-too-busy-error)
    return not (isinstance(datos, dict) and "error" in datos)


def get_json(url, clave):
    if clave in _cache:
        return _cache[clave]
    host = urllib.parse.urlparse(url).netloc
    with _bloqueo(host):
        if clave in _cache:                # la ha pedido otro hilo mientras esperaba
            return _cache[clave]
        return _consultar(url, clave, host)


def _consultar(url, clave, host):
    pausa = PAUSA if "openlibrary" in host else PAUSA_WD
    ultimo = ""
    for intento in range(6):
        espera = pausa - (time.time() - _ultima.get(host, 0.0))
        if espera > 0:
            time.sleep(espera)
        _ultima[host] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                datos = json.loads(r.read().decode("utf-8"))   # una página HTML de bloqueo falla aquí
            if not respuesta_valida(datos):
                raise ValueError("error de la API: " + str(datos["error"].get("code", datos["error"]))[:80])
            datos = reducir(clave, datos)  # solo lo que se usa
            _cache[clave] = datos          # solo resultados reales
            _seguidos_429[0] = 0
            return datos
        except urllib.error.HTTPError as e:
            if e.code == 404:              # "no existe" es un resultado real
                _cache[clave] = {}
                return {}
            ultimo = f"HTTP {e.code}"
            if e.code in (429, 503):       # límite de peticiones o saturado: esperar lo que diga el servidor
                ra = (e.headers.get("Retry-After") or "").strip() if e.headers else ""
                _seguidos_429[0] += 1
                if _seguidos_429[0] >= LIMITE_SEGUIDOS:
                    print(_("{0} consecutive {1} responses from {2}: pausing {3} s...").format(
                        _seguidos_429[0], e.code, host, PAUSA_LARGA), flush=True)
                    time.sleep(PAUSA_LARGA)
                    _seguidos_429[0] = 0
                elif ra.isdigit():
                    time.sleep(min(int(ra), 300))
                else:
                    time.sleep(5 * 2 ** intento)
                _ultima[host] = time.time()
                continue
        except (OSError, http.client.HTTPException, ValueError) as e:   # URLError, timeout, cortes, JSON
            ultimo = f"{type(e).__name__}: {e}"[:120]
        time.sleep(5 * 2 ** intento)       # 5, 10, 20, 40 s
    _hilo.fallos = fallos_red() + 1
    raise ErrorRed(f"{ultimo} ({host})")


# ---------------------------------------------------------------- textos
def sin_acentos(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


ARTICULOS = re.compile(r"^(el|la|los|las|lo|un|una|the|a|an|le|les|l|il|lo|der|die|das)\s+")


def norm_titulo(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)          # serie entre paréntesis
    t = re.split(r"\s*[:;]\s+|\s+[-–—]\s+|\.\s+", t)[0]   # sin subtítulo
    t = sin_acentos(t).lower().replace("'", " ")
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return ARTICULOS.sub("", t)


def norm_nombre(n):
    n = sin_acentos(n).lower()
    n = re.sub(r"[^\w\s]", " ", n)
    return set(p for p in n.split() if len(p) > 1)


SIM_CLARA = 0.9     # similitud de títulos que cuenta como coincidencia clara
SIM_PARCIAL = 0.7   # por debajo, no se propone como candidato


def similitud(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    corto, largo = sorted((a, b), key=len)
    if len(corto) >= 8 and largo.startswith(corto):
        return max(SIM_PARCIAL, difflib.SequenceMatcher(None, a, b).ratio())
    return difflib.SequenceMatcher(None, a, b).ratio()


def coincide_titulo(a, b):
    """'exacta', 'parcial' o None."""
    if not a or not b:
        return None
    if a == b:
        return "exacta"
    corto, largo = sorted((a, b), key=len)
    if len(corto) >= 8 and largo.startswith(corto):
        return "parcial"
    return None


def anio(s):
    m = re.match(r"^([+-]?)(\d{1,4})", s or "")
    if not m:
        return None
    return -int(m.group(2)) if m.group(1) == "-" else int(m.group(2))


# ---------------------------------------------------------------- Wikidata
WD_API = "https://www.wikidata.org/w/api.php?"

OFICIOS = re.compile(r"escrit|novel|poet|autor|author|writer|periodist|journalist|ensay|essay|"
                     r"filós|philosoph|historiad|historian|dramat|playwright|cientí|scientist|"
                     r"profesor|professor|divulg|guionist|screenwriter|traduct|translator|economist|"
                     r"psicól|psycholog|biólog|biolog|físic|physic|médic|physician|écrivain|romanci|poète|"
                     r"auteur|autrice|schriftsteller|dichter|scrittor|romanzier|saggist", re.I)
# P106 (ocupación) que cuentan como "escribe libros"
OCUPACIONES = {
    "Q36180", "Q482980", "Q6625963", "Q49757", "Q11774202", "Q1930187", "Q214917", "Q4853732",
    "Q18844224", "Q15949613", "Q10297252", "Q3745071", "Q15980158", "Q12144794", "Q28389",
    "Q333634", "Q4964182", "Q201788", "Q1622272", "Q901", "Q188094", "Q212980", "Q864503",
    "Q169470", "Q39631", "Q1350189", "Q16533", "Q42909", "Q2526255", "Q3589290", "Q8178443",
}


INVISIBLES = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")   # guion blando, espacios de ancho cero...
INICIALES = re.compile(r"^(\w\.)+\w?\.?$")


def limpiar_nombre(n):
    return re.sub(r"\s+", " ", INVISIBLES.sub("", n)).strip()


def variantes_nombre(nombre):
    """Formas del nombre de Calibre que se prueban en Wikidata, en orden."""
    n = limpiar_nombre(nombre)
    base = []
    if "," in n:
        partes = [x.strip() for x in n.split(",") if x.strip()]
        if len(partes) == 2:
            base.append(f"{partes[1]} {partes[0]}")      # "Apellido, Nombre"
        else:
            base.append(partes[0])                       # lista de autores separada por comas: el 1.º
    else:
        base.append(n)
    out = []
    for v in base:
        out.append(v)
        out.append(re.sub(r"\.(?=\w)", ". ", v))          # "J.L. Rod" -> "J. L. Rod"
        out.append(re.sub(r"\b(\w)\. (?=\w\.)", r"\1.", v))  # "J. L. Rod" -> "J.L. Rod"
        sin = " ".join(t for t in v.split() if not INICIALES.match(t))
        if len(sin.split()) >= 2:
            out.append(sin)                              # "Carol S. Dweck" -> "Carol Dweck"
    return [v for v in dict.fromkeys(out) if v]


def nombre_compatible(textos, variantes):
    pals = [norm_nombre(v) for v in variantes]
    for t in textos:
        nt = norm_nombre(t)
        for p in pals:
            if not p or not nt:
                continue
            if len(p) == 1 or len(nt) == 1:      # una sola palabra: tiene que ser exactamente igual
                if p == nt:
                    return True
            elif p <= nt or nt <= p:
                return True
    return False


def wd_candidatos(nombre, pubcal):
    """Personas de Wikidata con ese nombre; primero las de ocupación de escritor.
    Se descartan las nacidas después de la fecha de la edición de Calibre.
    Prueba variantes del nombre y, si no sale nadie, la búsqueda de texto completo (alias y
    etiquetas en cualquier idioma, también la multilingüe «mul»)."""
    variantes = variantes_nombre(nombre)
    humanos, vistos = [], set()

    def anadir(ids, buscador):
        ents = wd_entidades(ids, "claims|descriptions|labels|aliases", "|".join(idiomas_busqueda() + ["mul"]))
        for i in ids:
            if i in vistos:
                continue
            e = ents.get(i, {})
            if "Q5" not in wd_valor(e, "P31", "id"):
                continue
            textos = [l["value"] for l in e.get("labels", {}).values()]
            textos += [x["value"] for v in e.get("aliases", {}).values() for x in v]
            textos += buscador.get(i, [])
            if not nombre_compatible(textos, variantes):
                continue
            vistos.add(i)
            nac = next((anio(t) for t in wd_valor(e, "P569", "time")), None)
            if nac is not None and pubcal and nac > pubcal:
                continue
            desc = " ".join(d["value"] for d in e.get("descriptions", {}).values())
            oficio = bool(OCUPACIONES & set(wd_valor(e, "P106", "id"))) or bool(OFICIOS.search(desc))
            humanos.append({"id": i, "nac": nac, "muerte": next((anio(t) for t in wd_valor(e, "P570", "time")), None),
                            "desc": desc, "oficio": oficio})

    for v in variantes:
        ids, buscador = [], {}
        for lang in idiomas_busqueda():
            q = urllib.parse.urlencode({"action": "wbsearchentities", "search": v, "language": lang,
                                        "uselang": lang, "type": "item", "limit": 10, "format": "json"})
            for r in get_json(WD_API + q, f"wds:{lang}:{v}").get("search", []):
                ids.append(r["id"])
                buscador.setdefault(r["id"], []).extend(
                    [r.get("label", ""), r.get("match", {}).get("text", "")] + r.get("aliases", []))
        anadir(list(dict.fromkeys(ids))[:50], buscador)
        if humanos:
            break
    if not humanos:
        for v in [v for v in variantes if len(norm_nombre(v)) >= 2]:   # texto completo: no con una palabra
            anadir(wd_buscar_items(f"{v} haswbstatement:P31=Q5")[:50], {})
            if humanos:
                break
    humanos.sort(key=lambda h: not h["oficio"])
    return humanos


def desempatar(posibles):
    """Entre varios homónimos posibles: el único escritor o, si hay varios, el claramente más
    conocido (más artículos en Wikipedia). Devuelve (persona, nota) o (None, "")."""
    esc = [h for h in posibles if h["oficio"]]
    if len(esc) == 1:
        return esc[0], _("only writer among {0} namesakes").format(len(posibles))
    if len(esc) > 1:
        ents = wd_entidades([h["id"] for h in esc], "sitelinks", None)
        n = sorted(((n_sitelinks(ents.get(h["id"], {})), h) for h in esc),
                   key=lambda x: -x[0])
        if n[0][0] >= 10 and n[0][0] >= 3 * n[1][0]:
            return n[0][1], _("the best known of {0} writers with the same name ({1} vs {2} Wikipedia articles)"
                              ).format(len(esc), n[0][0], n[1][0])
    return None, ""


IDIOMAS = "es|en|ca|fr|it|de|pt|gl"


def wd_entidades(ids, props="claims|labels|aliases", idiomas=IDIOMAS):
    out = {}
    for k in range(0, len(ids), 50):
        trozo = ids[k:k + 50]
        p = {"action": "wbgetentities", "ids": "|".join(trozo), "props": props, "format": "json"}
        if idiomas:
            p["languages"] = idiomas
        clave = f"wde:{props}:{idiomas}:" + "|".join(trozo)
        out.update(get_json(WD_API + urllib.parse.urlencode(p), clave).get("entities", {}))
    return out


def wd_valor(e, p, campo):
    out = []
    for c in e.get("claims", {}).get(p, []):
        v = c["mainsnak"].get("datavalue", {}).get("value", {})
        if isinstance(v, dict) and campo in v:
            out.append(v[campo])
    return out


def wd_fecha_obra(item, ents=None):
    """(año, qid de la obra) de una obra o de una edición (en ese caso, la de su obra).
    ents: entidades ya pedidas (con sus propiedades), para no repetir consultas."""
    ents = ents or {}
    e = ents.get(item) or wd_entidades([item], "claims", None).get(item, {})
    obra = (wd_valor(e, "P629", "id") or [item])[0]
    if obra != item:
        e = ents.get(obra) or wd_entidades([obra], "claims", None).get(obra, {})
    fechas = [anio(t) for t in wd_valor(e, "P577", "time") or wd_valor(e, "P571", "time")]
    return min([f for f in fechas if f is not None], default=None), obra


def wd_buscar_items(srsearch, paginas=1):
    ids = []
    for pag in range(paginas):
        q = urllib.parse.urlencode({"action": "query", "list": "search", "srlimit": 50,
                                    "sroffset": 50 * pag, "format": "json", "srsearch": srsearch})
        res = get_json(WD_API + q, f"wdq:{srsearch}:{pag}").get("query", {}).get("search", [])
        ids += [r["title"] for r in res if r["title"] not in ids]
        if len(res) < 50:
            break
    return ids


def wd_obras(qids, titulo, titulo_n):
    """La obra de cada candidato, pidiendo a Wikidata las de todos de golpe:
    1) el buscador con el título; 2) todas sus obras, título difuso en cualquier idioma.
    Devuelve {qid: (año, qid_obra, tipo, texto)}; tipo 'exacta' o 'parcial'."""
    if not qids:
        return {}
    filtro = "haswbstatement:" + "|".join(f"P50={q}" for q in qids)
    ids = []
    for texto in dict.fromkeys([re.sub(r"\([^)]*\)", "", titulo).strip(), titulo_n]):
        ids = wd_buscar_items(f"{filtro} {texto}")
        if ids:
            break
    obras = wd_buscar_items(f"{filtro} -haswbstatement:P31=Q13442814", paginas=2 * len(qids))
    todos = list(dict.fromkeys(ids[:10 * len(qids)] + obras))
    ents = wd_entidades(todos, "claims|labels|aliases", None) if todos else {}
    mejor = {}
    for i, e in ents.items():
        autores = set(wd_valor(e, "P50", "id")) & set(qids)
        if not autores:
            continue
        textos = [l["value"] for l in e.get("labels", {}).values()]
        textos += [x["value"] for v in e.get("aliases", {}).values() for x in v]
        for t in textos:
            sim = similitud(titulo_n, norm_titulo(t))
            for q in autores:
                if q not in mejor or (sim, t, i) > mejor[q]:
                    mejor[q] = (sim, t, i)
    out = {}
    for q, (sim, t, i) in mejor.items():
        if sim < SIM_PARCIAL:
            continue
        a, obra = wd_fecha_obra(i, ents)
        if a is not None:
            out[q] = (a, obra, "exacta" if sim >= SIM_CLARA else "parcial", t)
    return out


def wd_buscar(nombre, titulo, titulo_n, pubcal):
    """(autor, obra, motivo, fiable). obra: (año, qid, tipo, texto) o None.
    fiable: el autor queda identificado sin dudas (por su obra o por ser el único escritor posible)."""
    cands = wd_candidatos(nombre, pubcal)
    if not cands:
        return None, None, _("author not found in Wikidata"), False
    parcial = None
    obras = wd_obras([h["id"] for h in cands[:4]], titulo, titulo_n)
    for h in cands[:4]:
        o = obras.get(h["id"])
        if o and o[2] == "exacta":
            return h, o, "", True
        if o and parcial is None:
            parcial = (h, o)
    # sin la obra: el autor solo es fiable si es el único posible y no nació >100 años antes de la edición
    posibles = [h for h in cands if h["nac"] is not None
                and not (pubcal and h["nac"] < pubcal - 100)]
    escritores = [h for h in posibles if h["oficio"]]
    unico = posibles[0] if len(posibles) == 1 else None          # fiable: una sola persona posible
    if parcial:
        h, o = parcial
        return h, o, "", unico is not None and unico["id"] == h["id"]
    if unico:
        return unico, None, _("work not found in Wikidata"), True
    if len(escritores) == 1:                                     # se propone, sin darlo por fiable
        return escritores[0], None, _("work not found in Wikidata; {0} people with that name, the writer is "
                                      "proposed").format(len(posibles)), False
    if len(cands) == 1:
        return None, None, _("author without birth date in Wikidata"), False
    return None, None, _("ambiguous author in Wikidata ({0} people)").format(len(cands)), False


def wd_autor_por_anio(nombre, pub, pubcal, titulos):
    """Autor de un libro cuyo año de 1.ª pub. ya se conoce (EPUB): la persona con ese nombre que
    tenía entre 5 y 100 años ese año. Si hay varias, se desempata por la obra (con los títulos).
    La edad poco habitual (fuera de EDAD_MIN-EDAD_MAX) se comprueba después, en buscar_libro."""
    cands = wd_candidatos(nombre, pubcal)
    posibles = [h for h in cands if h["nac"] is not None and pub - 100 <= h["nac"] <= pub - 5]
    antiguos = [h for h in cands if h["nac"] is not None and h["nac"] < 0 and h["oficio"]]
    if not posibles and len(antiguos) == 1:   # autor de la Antigüedad (el año del EPUB es el de la edición)
        return antiguos[0], "", True
    if len(posibles) == 1:
        return posibles[0], "", True
    if len(posibles) > 1:
        for t in titulos:
            try:
                autor, obra, _m, fiable = wd_buscar(nombre, t, norm_titulo(t), pubcal)
            except RuntimeError:
                continue
            if autor and obra and obra[2] == "exacta" and autor in posibles:
                return autor, "", True
        elegido, nota = desempatar(posibles)
        if elegido:
            return elegido, _("author: {0}").format(nota), True
        return None, _("ambiguous author in Wikidata ({0} possible people)").format(len(posibles)), False
    if cands and all(h["nac"] is None for h in cands):
        return None, _("author without birth date in Wikidata"), False
    if cands:
        return None, _("nobody in Wikidata with that name was of publishing age that year"), False
    return None, _("author not found in Wikidata"), False


# ---------------------------------------------------------------- Open Library
def ol_buscar(nombre, titulo, titulo_n, isbn):
    """ISBN (edición -> obra), título + autor y búsqueda libre (incluye títulos de ediciones traducidas).
    Devuelve (año, clave_obra, tipo, clave_autor, texto) o None; tipo 'isbn', 'exacta' o 'parcial'."""
    campos = "key,title,first_publish_year,author_name,author_key,editions,editions.title"
    limpio = re.sub(r"\([^)]*\)", "", titulo).strip()
    consultas = [{"isbn": i} for i in re.split(r"[,\s]+", isbn) if i] if isbn else []
    consultas += [{"title": limpio, "author": nombre}, {"q": f"{limpio} {nombre}"}]
    pal = norm_nombre(nombre)
    parcial = None
    for p in consultas:
        p = dict(p, fields=campos, limit=20)
        url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(p)
        docs = get_json(url, "ols:" + json.dumps(p, sort_keys=True)).get("docs", [])
        mejor = None
        for d in docs:
            if d.get("first_publish_year") is None:
                continue
            nombres = d.get("author_name", [])
            idx = next((k for k, a in enumerate(nombres) if pal <= norm_nombre(a) or norm_nombre(a) <= pal), None)
            if idx is None:
                continue
            titulos = [d.get("title", "")] + [e.get("title", "") for e in d.get("editions", {}).get("docs", [])]
            s, texto = max((similitud(titulo_n, norm_titulo(t)), t) for t in titulos)
            tipo = "exacta" if s >= SIM_CLARA else ("parcial" if s >= SIM_PARCIAL else None)
            if "isbn" in p:
                tipo = "isbn"
            if tipo is None:
                continue
            akey = (d.get("author_key") or [])[idx] if idx < len(d.get("author_key") or []) else None
            cand = (d["first_publish_year"], d["key"], tipo, akey, texto)
            if mejor is None or (cand[2] != "parcial", -cand[0]) > (mejor[2] != "parcial", -mejor[0]):
                mejor = cand
        if mejor and mejor[2] != "parcial":
            return mejor
        parcial = parcial or mejor
    return parcial


def ol_nacimiento(akey):
    if not akey:
        return None
    d = get_json(f"https://openlibrary.org/authors/{akey}.json", "ola:" + akey)
    m = re.search(r"\b(\d{3,4})\b", d.get("birth_date", "") or "")
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- EPUB (página de información de ePubLibre)
EPUB_DOCS = 10   # documentos del principio del EPUB (en orden de lectura) que se miran
RE_ORIGINAL = re.compile(r"^\s*(t[ií]tulo\s+original|original\s+title|titre\s+original|titolo\s+originale|"
                         r"originaltitel|t[ií]tol\s+original)\s*:\s*(.+?)\s*$", re.I)
RE_AUTOR_ANIO = re.compile(r"^\s*([^,\d][^\d]{1,150}?)\s*,\s*(\d{3,4})\s*\.?\s*$")


def nombres_parecidos(a, b):
    A, B = norm_nombre(a), norm_nombre(b)
    comun = A & B
    if len(comun) >= 2 or (comun and min(len(A), len(B)) == 1):
        return True
    return difflib.SequenceMatcher(None, " ".join(sorted(A)), " ".join(sorted(B))).ratio() >= 0.85


def epub_textos(ruta):
    """Textos (una línea por párrafo) de los primeros documentos del EPUB en orden de lectura."""
    with zipfile.ZipFile(ruta) as z:
        cont = z.read("META-INF/container.xml").decode("utf-8", "replace")
        opf_ruta = re.search(r'full-path="([^"]+)"', cont).group(1)
        opf = z.read(opf_ruta).decode("utf-8", "replace")
        base = posixpath.dirname(opf_ruta)
        items = {}
        for m in re.finditer(r"<(?:\w+:)?item\b[^>]*>", opf):
            id_ = re.search(r'\bid="([^"]+)"', m.group(0))
            href = re.search(r'\bhref="([^"]+)"', m.group(0))
            if id_ and href:
                items[id_.group(1)] = urllib.parse.unquote(href.group(1))
        orden = [items[i] for i in re.findall(r'<(?:\w+:)?itemref\b[^>]*\bidref="([^"]+)"', opf) if i in items]
        nombres = set(z.namelist())
        for href in orden[:EPUB_DOCS]:
            nombre = posixpath.normpath(posixpath.join(base, href))
            if nombre not in nombres:
                continue
            h = z.read(nombre).decode("utf-8", "replace")
            h = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", h)
            h = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|li|tr)>", "\n", h)
            h = html.unescape(re.sub(r"<[^>]+>", " ", h))
            yield [re.sub(r"\s+", " ", l).strip() for l in h.splitlines() if l.strip()]


def epub_info(ruta, autor):
    """{'original': título original o '', 'anio': año o None, 'linea': línea 'Autor, AAAA'}."""
    info = {"original": "", "anio": None, "linea": ""}
    try:
        for lineas in epub_textos(ruta):
            for l in lineas:
                m = RE_ORIGINAL.match(l)
                if m and not info["original"]:
                    info["original"] = m.group(2)
                m = RE_AUTOR_ANIO.match(l)
                if (m and info["anio"] is None and nombres_parecidos(m.group(1), autor)
                        and not re.search(r"[«»()\"“”]", m.group(1))   # no una cita de bibliografía
                        and len(norm_nombre(m.group(1))) <= len(norm_nombre(autor)) + 2):
                    info["anio"], info["linea"] = int(m.group(2)), l
            if info["anio"] is not None:
                break
    except (zipfile.BadZipFile, KeyError, AttributeError, OSError):
        pass
    return info


def ruta_epub(libro):
    return next((f for f in libro.get("formats") or [] if f.lower().endswith(".epub")), None)


# ---------------------------------------------------------------- IGNORAR
_reglas_ignorar = None


def reglas_ignorar():
    """ignorar.txt: una regla por línea, autor:Nombre, id:123 o titulo:texto (# = comentario).
    autor e id, exactos; titulo, el texto contenido en el título. Sin distinguir mayúsculas ni tildes."""
    global _reglas_ignorar
    if _reglas_ignorar is None:
        _reglas_ignorar = []
        if IGNORAR_TXT and os.path.exists(IGNORAR_TXT):
            with open(IGNORAR_TXT, encoding="utf-8-sig") as f:
                for n, l in enumerate(f, 1):
                    l = l.strip()
                    if not l or l.startswith("#"):
                        continue
                    tipo, _, valor = l.partition(":")
                    tipo, valor = tipo.strip().lower(), valor.strip()
                    if tipo in ("autor", "id", "titulo", "título") and valor:
                        _reglas_ignorar.append((tipo.replace("í", "i"), sin_acentos(valor).lower()))
                    else:
                        print("⚠ " + _("ignorar.txt, line {0} not recognised: {1}").format(n, l))
    return _reglas_ignorar


def motivo_ignorar(libro, autores, titulo):
    t = sin_acentos(titulo).lower()
    for tipo, valor in reglas_ignorar():
        if (tipo == "id" and str(libro["id"]) == valor
                or tipo == "autor" and any(sin_acentos(a).lower() == valor for a in autores)
                or tipo == "titulo" and valor in t):
            return f"ignorar.txt ({tipo}:{valor})"
    if any(COLECTIVO.match(a) for a in autores):
        return _("collective or anonymous author")
    if any(ORGANIZACION.search(a) for a in autores):
        return _("the author is an organisation")
    if any(USUARIO.match(a) for a in autores):
        return _("the author is a user name")
    if NO_LIBRO.search(titulo):
        return _("not an authored book (file, manual or course)")
    return None


# ---------------------------------------------------------------- un libro
def enlaces(titulo, autor):
    t = re.sub(r"<[^>]+>|\([^)]*\)", "", titulo).strip()
    q = urllib.parse.quote_plus
    return {"enlace_wikidata": "https://www.wikidata.org/w/index.php?search=" + q(f"{t} {autor}"),
            "enlace_openlibrary": "https://openlibrary.org/search?q=" + q(f"{t} {autor}"),
            "enlace_google": "https://www.google.com/search?q=" + q(f'"{t}" {autor} ' + _("first edition"))}


def procesar(libro):
    """IGNORAR y autor que falta, sin consultas; si no, la búsqueda y después los avisos."""
    _hilo.idiomas = orden_idiomas([codigo_idioma(c) for c in libro.get("languages") or []] + ["en", IDIOMA_UI])
    autores = [a.strip() for a in (libro.get("authors") or "").split("&") if a.strip()]
    titulo = libro.get("title", "")
    fila = {k: "" for k in CAMPOS_CSV}
    fila.update(id=libro["id"], titulo=titulo, autor=autores[0] if autores else "", autor_fiable="no")
    fila.update(enlaces(titulo, fila["autor"]))
    ign = motivo_ignorar(libro, autores, titulo)
    if ign:
        return dict(fila, estado="IGNORAR", motivo=ign)
    if not autores or any(DESCONOCIDO.match(a) for a in autores):
        return dict(fila, estado="DUDOSO", confianza="baja", motivo=_("author missing in calibre"))
    f = buscar_libro(libro, autores, titulo, fila)
    if isinstance(f["anio_nac"], int) and f["anio_nac"] < 0:
        return dict(f, estado="IGNORAR", autor_fiable="no",
                    motivo=_("author from Antiquity (born {0} BC)").format(-f["anio_nac"]))
    avisos = []
    if f["anio_nac"] == "" and PARECE_NOMBRE.match(titulo.strip()):
        avisos.append(_("title and author swapped in calibre?"))
    if RECOPILACION.search(titulo):
        avisos.append(_("collection: the year may be that of the collection"))
    if avisos:
        f["motivo"] = "; ".join([m for m in [f["motivo"]] if m] + avisos)
    return f


def buscar_libro(libro, autores, titulo, fila):
    autor_cal = autores[0]                              # tal cual: Wikidata prueba sus variantes
    nombre = variantes_nombre(autor_cal)[0]             # limpio; "Apellido, Nombre" -> "Nombre Apellido"
    titulo_n = norm_titulo(titulo)
    isbn = (libro.get("identifiers") or {}).get("isbn", "")
    pubcal = anio(libro.get("pubdate", ""))
    pubcal = pubcal if pubcal and pubcal > 1000 else None

    ruta = ruta_epub(libro)
    ep = epub_info(ruta, nombre) if ruta else {"original": "", "anio": None}
    fila["titulo_original"] = ep["original"]
    titulos = list(dict.fromkeys(t[:120] for t in (ep["original"], titulo) if t))
    fallos = []   # títulos cuya búsqueda falló (se sigue con los demás)
    aviso_epub = ""
    if ep["anio"] is not None:
        # ePubLibre pone a veces el nacimiento del autor en lugar del año de la obra (Chalmers, 1966):
        # si coincide con el de un homónimo y ningún otro tendría edad razonable ese año, no se usa
        try:
            nacs = [h["nac"] for h in wd_candidatos(autor_cal, pubcal) if h["nac"] is not None]
            if ep["anio"] in nacs and not any(EDAD_MIN <= ep["anio"] - n <= EDAD_MAX for n in nacs):
                aviso_epub = _("the EPUB gives {0}, which is the author's birth year: not used").format(ep["anio"])
                ep["anio"] = None
        except RuntimeError:
            pass
    if ep["anio"] is not None:
        # el EPUB da el año: la obra no se busca; solo el autor (para el nacimiento)
        autor, motivo, fiable = wd_autor_por_anio(autor_cal, ep["anio"], pubcal, titulos)
        obra = (ep["anio"], "", "epub", "")
    else:
        autor, obra, motivo, fiable = None, None, "", False
        for t in titulos:   # primero el título original, si lo hay
            try:
                autor, obra, motivo, fiable = wd_buscar(autor_cal, t, norm_titulo(t), pubcal)
            except RuntimeError:
                fallos.append(t)
                continue
            if obra and obra[2] == "exacta":
                break
    nac = autor["nac"] if autor else None
    muerte = autor["muerte"] if autor else None
    fila["wikidata_autor"] = autor["id"] if autor else ""
    fila["autor_fiable"] = "sí" if fiable and nac is not None else "no"
    fuentes, conf, pub = [], None, None
    if obra and obra[2] == "epub":
        pub = obra[0]
        fuentes.append("EPUB")
        conf = "alta"
    elif obra and obra[2] == "exacta":
        pub, fila["obra"] = obra[0], obra[1]
        fuentes.append("Wikidata")
        conf = "alta"
    else:
        ol = None
        for t in titulos:
            try:
                ol = ol_buscar(nombre, t, norm_titulo(t), isbn) or ol
            except RuntimeError:
                fallos.append(t)
                continue
            if ol and ol[2] != "parcial":
                break
        if ol and ol[2] != "parcial":
            pub, fila["obra"], tipo, akey, _t = ol
            fuentes.append("OpenLibrary" + (" (ISBN)" if tipo == "isbn" else ""))
            if nac is None:
                nac = ol_nacimiento(akey)
                fuentes.append(_("OL author"))
                conf, motivo = "media", _("author only in Open Library")
            else:
                conf, motivo = "alta", ""
        else:
            # propuestas para revisar: la de Wikidata y, si no, la de Open Library
            props = []
            if obra:
                props.append(f"Wikidata: «{obra[3]}» ({obra[0]}, {obra[1]})")
            if ol:
                props.append(f"Open Library: «{ol[4]}» ({ol[0]}, {ol[1]})")
            fila["candidato"] = " | ".join(props)
            if props:
                motivo = _("title only similar; see candidate")
                conf = "media"
            else:
                motivo = (motivo + "; " if motivo else "") + _("work not found in Open Library")
    fila.update(anio_nac=nac if nac is not None else "", anio_1a_pub=pub if pub is not None else "",
                fuente=" + ".join(fuentes) or ("Wikidata" if autor else ""), confianza=conf or "")
    if aviso_epub:
        motivo = (motivo + "; " if motivo else "") + aviso_epub
    if fallos:
        motivo = (motivo + "; " if motivo else "") + _("no answer when searching {0}").format(
            "«" + "», «".join(dict.fromkeys(fallos)) + "»")
    if pub is None:
        if nac is not None and fila["autor_fiable"] == "sí":
            motivo = _("first publication missing") + (f" ({motivo})" if motivo else "")
        return dict(fila, estado="DUDOSO", confianza=conf or "baja", motivo=motivo or _("no data"))
    if nac is None:
        return dict(fila, estado="DUDOSO", confianza="baja", motivo=motivo or _("birth year missing"))
    edad = pub - nac
    fila["edad"] = edad
    # comprobaciones de sentido común
    problemas = []
    if edad < EDAD_MIN or edad > EDAD_MAX:
        problemas.append(_("unusual age ({0}), check").format(edad))
        # con homónimos y sin la obra en Wikidata, el autor puede ser otro: no se elige ninguno
        if autor and not (obra and obra[2] == "exacta"):
            try:
                homonimos = len(wd_candidatos(autor_cal, pubcal)) > 1
            except RuntimeError:
                homonimos = True
            if homonimos:
                problemas.append(_("no namesake in Wikidata fits"))
                fila["candidato"] = " | ".join([c for c in [fila["candidato"]] if c]
                                               + [_("proposed author: {0} (b. {1})").format(autor["id"], nac)])
                fila.update(anio_nac="", edad="", wikidata_autor="")
    if muerte is not None and pub > muerte:
        problemas.append(_("posthumous publication (died in {0})").format(muerte))
    if pubcal and pub > pubcal + 1:
        problemas.append(_("first publication later than the calibre date ({0})").format(pubcal))
    if problemas:   # el autor elegido puede ser otra persona: tampoco se escribe su nacimiento
        motivo = "; ".join([m for m in [motivo] if m] + problemas)
        return dict(fila, estado="DUDOSO", motivo=motivo, autor_fiable="no")
    return dict(fila, estado="OK" if conf == "alta" else "DUDOSO", motivo=motivo)


def guardar_csv(filas, ruta):
    """CSV con «;» y UTF-8 con BOM; cabeceras y valores en el idioma de la interfaz."""
    def visible(f):
        f = dict(f, estado=texto_estado(f["estado"]), confianza=texto_confianza(f.get("confianza", "")),
                 autor_fiable=texto_si_no(f.get("autor_fiable", "")))
        return {_(CABECERAS[k]): f.get(k, "") for k in CAMPOS_CSV}
    with open(ruta, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=[_(CABECERAS[k]) for k in CAMPOS_CSV], delimiter=";")
        w.writeheader()
        orden = lambda f: (sin_acentos(str(f["autor"])).lower(), sin_acentos(str(f["titulo"])).lower())
        normales = sorted((f for f in filas if f["estado"] != "IGNORAR"), key=orden)
        ignorados = sorted((f for f in filas if f["estado"] == "IGNORAR"), key=orden)
        w.writerows(visible(f) for f in normales)
        if ignorados:
            w.writerow({_(CABECERAS["titulo"]): "---- " + _("IGNORED (not written to calibre)") + " ----"})
            w.writerows(visible(f) for f in ignorados)


def leer_csv(ruta):
    """Filas de un CSV de revisión, con las claves internas (acepta cabeceras en inglés o traducidas)."""
    nombres = {}
    for k, en in CABECERAS.items():
        nombres[en] = nombres[_(en)] = nombres[k] = k
    estados = {texto_estado(e).lower(): e for e in ("OK", "DUDOSO", "IGNORAR")}
    estados.update({"ok": "OK", "doubtful": "DUDOSO", "ignored": "IGNORAR", "dudoso": "DUDOSO", "ignorar": "IGNORAR"})
    out = []
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f, delimiter=";"):
            r = {nombres.get(k, k): v for k, v in r.items()}
            if not (r.get("id") or "").strip().isdigit():
                continue
            r["estado"] = estados.get((r.get("estado") or "").strip().lower(), r.get("estado"))
            r["autor_fiable"] = "sí" if (r.get("autor_fiable") or "").strip().lower() in (
                "sí", "si", "yes", _("yes").lower()) else "no"
            out.append(r)
    return out


def procesar_seguro(b):
    """procesar() sin que un fallo pare el resto; los errores de red dejan el libro en DUDOSO."""
    fallos0 = fallos_red()
    try:
        f = procesar(b)
        if fallos_red() != fallos0:   # algún dato pudo faltar por la red: no es fiable
            f.update(estado="DUDOSO", autor_fiable="no", error_red=True,
                     motivo=_("network error (retried on the next run)") + "; " + f["motivo"])
    except Exception as e:
        f = {k: "" for k in CAMPOS_CSV}
        red = isinstance(e, ErrorRed)
        f.update(id=b["id"], titulo=b.get("title", ""), autor=b.get("authors", ""),
                 estado="DUDOSO", autor_fiable="no", error_red=red,
                 motivo=(_("network error (retried on the next run)") if red else _("program error")) + ": " + str(e))
        f.update(enlaces(f["titulo"], f["autor"]))
    return f


def procesar_lote(libros, hilos=3, aviso=None, filas=None):
    """Procesa varios libros a la vez (hilos), con una sola consulta en curso por servicio.
    aviso(hechos, total, fila) tras cada libro. Guarda la caché cada 5 libros y al terminar.
    Devuelve las filas en el orden en que terminan (en filas, si se da: así se conservan si se interrumpe)."""
    reglas_ignorar()
    filas = [] if filas is None else filas
    with ThreadPoolExecutor(max_workers=max(1, hilos)) as ex:
        pendientes = {ex.submit(procesar_seguro, b) for b in libros}
        try:
            while pendientes:
                hechos, pendientes = wait(pendientes, timeout=0.5, return_when=FIRST_COMPLETED)
                for fu in hechos:
                    filas.append(fu.result())
                    if aviso:
                        aviso(len(filas), len(libros), filas[-1])
                    if len(filas) % 5 == 0:
                        guardar_cache()
        except BaseException:              # Ctrl+C: no empezar más libros
            for fu in pendientes:
                fu.cancel()
            raise
        finally:
            guardar_cache()
    return filas


def valores_a_escribir(f):
    """[(columna, año)] que se escriben de una fila: OK, los dos; autor fiable, su nacimiento."""
    if f["estado"] == "OK":
        valores = (("primerapub", f["anio_1a_pub"]), ("nacautor", f["anio_nac"]))
    elif f["estado"] != "IGNORAR" and str(f.get("autor_fiable", "")).strip().lower() in ("sí", "si"):
        valores = (("nacautor", f["anio_nac"]),)
    else:
        return []
    return [(c, int(v)) for c, v in valores if str(v).strip() not in ("", "None")]
