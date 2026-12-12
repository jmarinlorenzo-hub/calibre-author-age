"""Settings: columns (choose or create), optional User-Agent contact and data folder (cache, ignorar.txt)."""

__license__ = "GPL v3"

import os

from qt.core import (QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                     QVBoxLayout, QWidget)

from calibre.constants import config_dir
from calibre.gui2 import error_dialog, info_dialog, open_local_file
from calibre.utils.config import JSONConfig

try:
    load_translations()   # noqa: F821
except NameError:
    pass

prefs = JSONConfig("plugins/Author Age")
prefs.defaults["col_primerapub"] = "#first_published"
prefs.defaults["col_nacautor"] = "#author_born"
prefs.defaults["contacto"] = ""

# columns created by «Create columns» (lookup name without #, display name)
def N_(s):
    return s


NUEVAS = {"col_primerapub": ("first_published", N_("First published")),
          "col_nacautor": ("author_born", N_("Author born")),
          "edad": ("author_age", N_("Author age"))}
PLANTILLA_EDAD = ("program: if ${a} && ${b} then format_number(subtract(${a}, ${b}), '{{0:.0f}}') fi")

CARPETA_DATOS = os.path.join(config_dir, "plugins", "author_age")
CACHE = os.path.join(CARPETA_DATOS, "cache.json")
IGNORAR_TXT = os.path.join(CARPETA_DATOS, "ignorar.txt")

IGNORAR_PLANTILLA = """\
# Books that Author Age marks as IGNORED (nothing is looked up or written to calibre).
# One rule per line; case and accents are ignored. Lines starting with # are comments.
#   autor:Name      the author (or one of the authors) is exactly this name
#   id:123          the book with this calibre id
#   titulo:text     the title contains this text
#
# Built in (no need to add them): collective or anonymous authors in several languages
# (Anonymous, Various, Various authors, VV.AA., Anónimo, Anonyme, Collectif, Autori vari...),
# organisations (Inc., Ltd., Ministry, Government...), user names such as JSmith1504 and
# files that are not books (titles ending in .pdf, .doc, .txt, "Microsoft Word - ...", calibre's
# "Quick Start Guide"). Books with the author missing ("Unknown") are reported as DOUBTFUL.
#
# Examples (remove the # to use them):
# autor:Project Gutenberg
# titulo:user manual
# id:259
"""


def preparar_carpeta():
    """Creates the data folder and a sample ignorar.txt if they do not exist."""
    os.makedirs(CARPETA_DATOS, exist_ok=True)
    if not os.path.exists(IGNORAR_TXT):
        with open(IGNORAR_TXT, "w", encoding="utf-8") as f:
            f.write(IGNORAR_PLANTILLA)


def columnas_tipo(db, tipo):
    """{'#key': 'Name'} of the custom columns of that type ('int', 'composite')."""
    fm = db.field_metadata
    return {k: fm[k]["name"] for k in fm.custom_field_keys() if fm[k]["datatype"] == tipo}


def problemas_columnas(db):
    """List of problems with the configured columns (empty if they are fine)."""
    enteras = columnas_tipo(db, "int")
    out = []
    for clave in ("col_primerapub", "col_nacautor"):
        col = prefs[clave]
        if not col:
            out.append(_("No column has been chosen for the first publication year.") if clave == "col_primerapub"
                       else _("No column has been chosen for the author's birth year."))
        elif col not in enteras:
            out.append(_("The column {0} does not exist in this library or is not an integer column. If you have "
                         "just created it, restart calibre.").format(col))
    if prefs["col_primerapub"] and prefs["col_primerapub"] == prefs["col_nacautor"]:
        out.append(_("Both columns are the same."))
    return out


class ConfigWidget(QWidget):

    def __init__(self):
        QWidget.__init__(self)
        from calibre.gui2.ui import get_gui
        self.gui = get_gui()
        self.db = self.gui.current_db.new_api if self.gui else None
        self.enteras = columnas_tipo(self.db, "int") if self.db else {}
        self.creadas = set()
        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)

        self.combos = {}
        for clave, texto in (("col_primerapub", _("First publication year:")),
                             ("col_nacautor", _("Author's birth year:"))):
            cb = QComboBox(self)
            self.combos[clave] = cb
            self.rellenar(clave, prefs[clave])
            cb.currentIndexChanged.connect(self.avisar)
            form.addRow(texto, cb)

        fila = QHBoxLayout()
        self.b_crear = QPushButton(_("Create columns"), self)
        self.b_crear.setToolTip(_("Creates «First published» (#first_published) and «Author born» (#author_born), "
                                  "integer columns, and «Author age» (#author_age), a column built from the other "
                                  "two. Columns that already exist are not touched."))
        self.b_crear.clicked.connect(self.crear_columnas)
        fila.addWidget(self.b_crear)
        fila.addStretch(1)
        lay.addLayout(fila)

        self.aviso = QLabel(self)
        self.aviso.setWordWrap(True)
        self.aviso.setStyleSheet("color: #b00000")
        lay.addWidget(self.aviso)

        self.contacto = QLineEdit(self)
        self.contacto.setText(prefs["contacto"])
        self.contacto.setPlaceholderText(_("e-mail or URL (optional)"))
        form.addRow(_("Contact:"), self.contacto)
        nota = QLabel(_("Sent to Wikidata and Open Library with every query, as their policies recommend. "
                        "If empty, only the plugin's name and web page are sent."), self)
        nota.setWordWrap(True)
        lay.addWidget(nota)

        preparar_carpeta()
        datos = QLabel(_("Cache and ignorar.txt are in:\n{0}").format(CARPETA_DATOS), self)
        datos.setWordWrap(True)
        lay.addWidget(datos)
        fila = QHBoxLayout()
        b1 = QPushButton(_("Open ignorar.txt"), self)
        b1.clicked.connect(lambda: open_local_file(IGNORAR_TXT))
        b2 = QPushButton(_("Open folder"), self)
        b2.clicked.connect(lambda: open_local_file(CARPETA_DATOS))
        fila.addWidget(b1)
        fila.addWidget(b2)
        fila.addStretch(1)
        lay.addLayout(fila)
        lay.addStretch(1)
        self.avisar()

    def rellenar(self, clave, actual):
        cb = self.combos[clave]
        cb.blockSignals(True)
        cb.clear()
        cb.addItem("", "")
        for k, nombre in sorted(self.enteras.items()):
            cb.addItem(f"{nombre} ({k})", k)
        i = cb.findData(actual)
        if i < 0 and actual:
            texto = _("{0} (created: restart calibre)") if actual in self.creadas else _("{0} (does not exist)")
            cb.addItem(texto.format(actual), actual)
            i = cb.count() - 1
        cb.setCurrentIndex(max(i, 0))
        cb.blockSignals(False)

    def avisar(self):
        textos = []
        if not self.enteras and not self.creadas:
            textos.append(_("There are no integer custom columns. Click «Create columns»."))
        for cb in self.combos.values():
            v = cb.currentData()
            if v and v not in self.enteras and v not in self.creadas:
                textos.append(_("The column {0} does not exist in this library.").format(v))
        a, b = (cb.currentData() for cb in self.combos.values())
        if a and a == b:
            textos.append(_("Both columns are the same."))
        if self.creadas:
            textos.append(_("Restart calibre to use the new columns."))
        self.aviso.setText("\n".join(textos))
        self.aviso.setVisible(bool(textos))

    def crear_columnas(self):
        if self.db is None:
            return
        existentes = set(self.db.field_metadata.custom_field_keys())
        elegidas = {clave: cb.currentData() for clave, cb in self.combos.items()}
        creadas, usadas = [], {}
        try:
            for clave in ("col_primerapub", "col_nacautor"):
                v = elegidas[clave]
                if v and v in self.enteras:                       # an existing column was chosen: keep it
                    usadas[clave] = v
                    continue
                etiqueta, nombre = NUEVAS[clave]
                if "#" + etiqueta not in existentes:
                    self.db.create_custom_column(etiqueta, _(nombre), "int", False)
                    creadas.append("#" + etiqueta)
                usadas[clave] = "#" + etiqueta
            etiqueta, nombre = NUEVAS["edad"]
            if "#" + etiqueta not in existentes:
                plantilla = PLANTILLA_EDAD.format(a=usadas["col_primerapub"], b=usadas["col_nacautor"])
                self.db.create_custom_column(etiqueta, _(nombre), "composite", False, display={
                    "composite_template": plantilla, "composite_sort": "number", "make_bold": False,
                    "contains_html": False, "use_decorations": 0, "composite_show_in_comments": False})
                creadas.append("#" + etiqueta)
        except Exception as e:
            return error_dialog(self, _("Author Age"), _("Could not create the columns: {0}").format(e), show=True)
        self.creadas |= set(creadas)
        for clave, v in usadas.items():
            self.rellenar(clave, v)
        self.avisar()
        if creadas:
            info_dialog(self, _("Author Age"), _("Created columns: {0}.\n\nRestart calibre before using them.")
                        .format(", ".join(creadas)), show=True)
        else:
            info_dialog(self, _("Author Age"), _("The columns already exist; nothing has been created."), show=True)

    def save_settings(self):
        for clave, cb in self.combos.items():
            prefs[clave] = cb.currentData() or ""
        prefs["contacto"] = self.contacto.text().strip()
