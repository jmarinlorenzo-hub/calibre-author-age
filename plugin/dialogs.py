"""Final summary window, with the table of DOUBTFUL books (copy and save as CSV)."""

__license__ = "GPL v3"

from qt.core import (QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QLabel, Qt,
                     QTableWidget, QTableWidgetItem, QVBoxLayout)

from calibre.gui2 import choose_save_file, info_dialog

try:
    load_translations()   # noqa: F821
except NameError:
    pass


def columnas():
    return [("titulo", _("Title")), ("autor", _("Author")), ("anio_nac", _("Born")),
            ("anio_1a_pub", _("1st pub.")), ("edad", _("Age")), ("motivo", _("Reason")),
            ("candidato", _("Candidate"))]


class ResumenDialog(QDialog):

    def __init__(self, parent, resumen, filas):
        QDialog.__init__(self, parent)
        self.setWindowTitle(_("Author Age: result"))
        self.filas = filas
        orden = lambda f: (str(f["autor"]).lower(), str(f["titulo"]).lower())
        self.dudosos = sorted((f for f in filas if f["estado"] == "DUDOSO"), key=orden)
        self.cols = columnas()
        lay = QVBoxLayout(self)
        lab = QLabel(resumen, self)
        lab.setWordWrap(True)
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(lab)

        if self.dudosos:
            lay.addWidget(QLabel(_("DOUBTFUL ({0}):").format(len(self.dudosos)), self))
            t = QTableWidget(len(self.dudosos), len(self.cols), self)
            t.setHorizontalHeaderLabels([c[1] for c in self.cols])
            t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            for r, f in enumerate(self.dudosos):
                for c, (k, _titulo) in enumerate(self.cols):
                    it = QTableWidgetItem(str(f.get(k, "")))
                    it.setToolTip(str(f.get(k, "")))
                    t.setItem(r, c, it)
            t.resizeColumnsToContents()
            for c in (0, 5, 6):
                t.setColumnWidth(c, min(t.columnWidth(c), 350))
            lay.addWidget(t)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        if self.dudosos:
            bb.addButton(_("Copy"), QDialogButtonBox.ButtonRole.ActionRole).clicked.connect(self.copiar)
            bb.addButton(_("Save CSV…"), QDialogButtonBox.ButtonRole.ActionRole).clicked.connect(self.guardar)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(1100, 600 if self.dudosos else 200)

    def copiar(self):
        lineas = ["\t".join(["id"] + [c[1] for c in self.cols])]
        for f in self.dudosos:
            lineas.append("\t".join([str(f["id"])] + [str(f.get(k, "")).replace("\t", " ") for k, _t in self.cols]))
        QApplication.clipboard().setText("\n".join(lineas))
        info_dialog(self, _("Author Age"), _("Copied {0} books (tab-separated).").format(len(self.dudosos)),
                    show=True)

    def guardar(self):
        from calibre_plugins.author_age.core import guardar_csv
        ruta = choose_save_file(self, "author-age-csv", _("Save the DOUBTFUL books"), filters=[("CSV", ["csv"])],
                                all_files=False, initial_filename=_("doubtful") + ".csv")
        if ruta:
            guardar_csv(self.dudosos, ruta)
