"""Author Age: calibre plugin that fills in the year of first publication of a book and the birth year
of its author (from the EPUB, Wikidata and Open Library), so a column can show the author's age.

Structure based on the Count Pages plugin by Grant Drake (kiwidude), GPL v3.
"""

__license__ = "GPL v3"
__copyright__ = "2026, Author Age contributors; structure based on Count Pages (2011, Grant Drake)"

from calibre.customize import InterfaceActionBase


class AuthorAgePlugin(InterfaceActionBase):
    name = "Author Age"
    description = ("Fills in the year of first publication and the author's birth year (from the EPUB, "
                   "Wikidata and Open Library) in two custom columns, so a third one can show the author's age")
    supported_platforms = ["windows", "osx", "linux"]
    author = "Author Age contributors"
    version = (1, 0, 0)
    minimum_calibre_version = (6, 0, 0)

    actual_plugin = "calibre_plugins.author_age.action:AuthorAgeAction"

    def is_customizable(self):
        return True

    def config_widget(self):
        from calibre_plugins.author_age.config import ConfigWidget
        return ConfigWidget()

    def save_settings(self, config_widget):
        config_widget.save_settings()
