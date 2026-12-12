"""«Author Age» toolbar button: menu, background job and writing the results to the library."""

__license__ = "GPL v3"
__copyright__ = "2026, Author Age contributors; structure based on Count Pages (2011, Grant Drake)"

from functools import partial

from qt.core import QMenu, QToolButton

from calibre.gui2 import error_dialog, info_dialog, question_dialog
from calibre.gui2.actions import InterfaceAction

import calibre_plugins.author_age.config as cfg

try:
    load_translations()   # noqa: F821
except NameError:
    pass

COLUMNAS = {"primerapub": "col_primerapub", "nacautor": "col_nacautor"}
HILOS = 3   # books processed at the same time (still one request at a time per service)


class AuthorAgeAction(InterfaceAction):

    name = "Author Age"
    action_spec = (_("Author Age"), None, _("Year of first publication and author's birth year\n"
                                            "for the selected books"), ())
    popup_type = QToolButton.ToolButtonPopupMode.MenuButtonPopup
    action_type = "current"
    dont_add_to = frozenset(["context-menu-device"])

    def genesis(self):
        self.job = None
        self.qaction.setIcon(get_icons("images/icon.png", "Author Age"))   # noqa: F821 (provided by calibre)
        self.qaction.triggered.connect(partial(self.lanzar, "seleccionados"))
        m = self.menu = QMenu(self.gui)
        self.create_menu_action(m, "author-age-selected", _("Process the selected books"),
                                triggered=partial(self.lanzar, "seleccionados"))
        self.create_menu_action(m, "author-age-overwrite", _("Process the selected books, overwriting existing values"),
                                triggered=partial(self.lanzar, "seleccionados", True))
        self.create_menu_action(m, "author-age-all", _("Process the whole library"),
                                triggered=partial(self.lanzar, "todos"))
        m.addSeparator()
        self.create_menu_action(m, "author-age-config", _("Customize plugin…"), icon="config.png", shortcut=False,
                                triggered=self.configurar)
        self.qaction.setMenu(m)

    def configurar(self):
        self.interface_action_base_plugin.do_user_config(self.gui)

    # ------------------------------------------------------------------ start
    def lanzar(self, que, forzar=False):
        titulo = _("Author Age")
        if self.job is not None and not self.job.is_finished:
            return info_dialog(self.gui, titulo, _("An Author Age job is already running. Wait until it finishes "
                                                   "(see Jobs, bottom right)."), show=True)
        db = self.gui.current_db.new_api
        problemas = cfg.problemas_columnas(db)
        if problemas:
            return error_dialog(self.gui, titulo, "\n".join(problemas) + "\n\n"
                                + _("Choose or create the columns in «Customize plugin…» (menu of the Author Age "
                                    "button)."), show=True)
        if que == "todos":
            ids = list(db.all_book_ids())
            if not question_dialog(self.gui, titulo, _("Process all {0} books in the library?\n\nWith an empty cache "
                                   "it can take hours; books already looked up are fast. You can keep using calibre "
                                   "in the meantime.").format(len(ids))):
                return
        else:
            ids = list(self.gui.library_view.get_selected_ids())
            if not ids:
                return error_dialog(self.gui, titulo, _("No books are selected."), show=True)
        cols = {k: cfg.prefs[v] for k, v in COLUMNAS.items()}
        if forzar and not question_dialog(self.gui, titulo, _("The values already in the columns {0} and {1} of the "
                                          "{2} selected books will be overwritten. Continue?").format(
                                          cols["primerapub"], cols["nacautor"], len(ids))):
            return
        libros, rellenos = [], 0
        for i in ids:
            if not forzar and all(db.field_for(c, i) is not None for c in cols.values()):
                rellenos += 1
                continue
            libros.append(self.libro(db, i))
        if not libros:
            return info_dialog(self.gui, titulo, _("All {0} books already have both columns filled in.")
                               .format(rellenos), show=True)
        from calibre.utils.localization import get_lang
        cfg.preparar_carpeta()
        args = ["calibre_plugins.author_age.jobs", "procesar_libros",
                (libros, cfg.CACHE, cfg.IGNORAR_TXT, cfg.prefs["contacto"], get_lang(), HILOS)]
        self.job = self.gui.job_manager.run_job(self.Dispatcher(self.terminado), "arbitrary_n", args=args,
                                                description=_("Author Age: {0} books").format(len(libros)))
        self.job._author_age = {"cols": cols, "forzar": forzar, "rellenos": rellenos}
        self.gui.status_bar.show_message(_("Author Age: processing {0} books in the background")
                                         .format(len(libros)), 5000)

    @staticmethod
    def libro(db, i):
        """The book as core expects it (same format as calibredb list)."""
        pub = db.field_for("pubdate", i)
        formatos = [db.format_abspath(i, f) for f in (db.formats(i) or ())]
        return {"id": i, "title": db.field_for("title", i) or "",
                "authors": " & ".join(db.field_for("authors", i) or ()),
                "identifiers": dict(db.field_for("identifiers", i) or {}),
                "pubdate": pub.isoformat() if pub else "",
                "languages": list(db.field_for("languages", i) or ()),
                "formats": [f for f in formatos if f]}

    # ------------------------------------------------------------------ finish
    def terminado(self, job):
        if job.failed:
            return self.gui.job_exception(job, dialog_title=_("Author Age: the job failed"))
        from calibre_plugins.author_age.core import valores_a_escribir
        filas = job.result or []
        datos = job._author_age
        db = self.gui.current_db.new_api
        por_col = {c: {} for c in datos["cols"].values()}
        for f in filas:
            i = int(f["id"])
            if not db.has_id(i):
                continue
            for col, val in valores_a_escribir(f):
                c = datos["cols"][col]
                if datos["forzar"] or db.field_for(c, i) is None:
                    por_col[c][i] = val
        cambiados = set()
        for c, valores in por_col.items():
            if valores:
                cambiados |= db.set_field(c, valores)
        if cambiados:
            self.gui.library_view.model().refresh_ids(list(cambiados))

        n = {e: sum(f["estado"] == e for f in filas) for e in ("OK", "DUDOSO", "IGNORAR")}
        nac = sum(f["estado"] == "DUDOSO" and f["autor_fiable"] == "sí" for f in filas)
        red = sum(bool(f.get("error_red")) for f in filas)
        lineas = ["<b>" + _("OK: {0} · DOUBTFUL: {1} · IGNORED: {2}").format(n["OK"], n["DUDOSO"], n["IGNORAR"])
                  + "</b>"]
        if datos["rellenos"]:
            lineas.append(_("Skipped because both columns were already filled in: {0}").format(datos["rellenos"]))
        lineas.append(_("Written: {0} first publication years and {1} birth years ({2} of them from DOUBTFUL books "
                        "with a reliable author)").format(len(por_col[datos["cols"]["primerapub"]]),
                                                          len(por_col[datos["cols"]["nacautor"]]), nac)
                      + (_(", overwriting existing values") if datos["forzar"]
                         else _(", existing values left untouched")))
        if red:
            lineas.append("<span style='color:#b00000'>⚠ " + _("{0} books had network errors: process them again "
                          "later (books already looked up are fast).").format(red) + "</span>")
        from calibre_plugins.author_age.dialogs import ResumenDialog
        ResumenDialog(self.gui, "<br>".join(lineas), filas).exec()
