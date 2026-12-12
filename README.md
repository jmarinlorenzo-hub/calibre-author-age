# Author Age — a calibre plugin

Reading a book at exactly the same age its author was when writing it creates a special connection: you share the same stage of life, the same concerns and the same view of the world from which the work was born. Author Age adds that age to your calibre library, so you can find the books written at your age.

## What it does

For each selected book, Author Age looks up:

- the **year of first publication** of the work (not of your edition or translation), and
- the **birth year of its first author**,

and writes them into two integer custom columns. A third column, built from the other two, shows the author's age when the book was first published.

The work runs as a calibre background job, so you can keep using calibre while it runs. At the end, a summary window shows how many books were filled in and lists the doubtful ones, with the reason, so you can check them by hand. You can copy that list or save it as a CSV file.

Only reliable results are written:

- **OK**: both years were found and they make sense. Both columns are filled in.
- **DOUBTFUL**: something is missing or suspicious, for example an unusual age (under 22 or over 85), a posthumous publication, namesakes that do not fit, or a title that only partly matches. Nothing is written, except the birth year when the author was identified without doubt.
- **IGNORED**: the book is skipped. This covers collective or anonymous authors, organisations, user names instead of author names, files that are not books, authors from Antiquity and your own rules in `ignorar.txt`.

Existing values are never overwritten, unless you choose «Process the selected books, overwriting existing values», which asks for confirmation first.

## Data sources

1. **The EPUB itself.** Many Spanish EPUBs (for example those from ePubLibre) have an information page with the original title and a line such as `Author Name, 1954` giving the year of first publication. Original-title lines in English, French, Italian, German and Catalan are also recognised.
2. **[Wikidata](https://www.wikidata.org)**: authors (birth and death dates, occupation) and works (publication date). Namesakes are told apart by their works, occupation and age.
3. **[Open Library](https://openlibrary.org)**: works by ISBN, title and author, used only when the EPUB and Wikidata give no reliable answer.

Searches use the book's language (calibre's *Languages* field), English and the language of calibre's interface.

Responses are kept in a local cache, so books already looked up are processed almost instantly. Requests are polite:

- one request at a time per service, with a pause between requests (three books are processed at a time);
- the plugin waits as long as the server asks (`Retry-After`) and pauses for longer after repeated rate-limit answers (HTTP 429);
- the User-Agent identifies the plugin and its web page, and you can add your own contact address in the settings.

## Columns

In *Preferences → Plugins → Author Age → Customize plugin* (or the arrow next to the toolbar button → *Customize plugin…*), choose two existing integer columns, or click **Create columns**. That creates:

| Column | Lookup name | Type |
|---|---|---|
| First published | `#first_published` | Integers |
| Author born | `#author_born` | Integers |
| Author age | `#author_age` | Column built from other columns, sorted as a number |

The age column uses this template:

```
program: if $#first_published && $#author_born then format_number(subtract($#first_published, $#author_born), '{0:.0f}') fi
```

Restart calibre after creating the columns.

## Settings and files

- **Contact** (optional): an e-mail address or URL added to the User-Agent sent to Wikidata and Open Library.
- **ignorar.txt**: your own rules for books to ignore, one per line: `autor:Exact Name`, `id:123` (calibre book id) or `titulo:text contained in the title`.
- The cache (`cache.json`) and `ignorar.txt` are kept in calibre's configuration folder, under `plugins/author_age/`. The settings window has buttons to open them.

## Installation

1. Download `Author Age.zip`.
2. In calibre: *Preferences → Plugins → Load plugin from file*, choose the zip file and confirm.
3. Add the button to the main toolbar when asked, restart calibre and open *Customize plugin…* to choose or create the columns.

Requires calibre 6.0 or later.

## Limitations

- The year of first publication comes from public databases and may be wrong or missing, especially for little-known books, translations and collections. For collections, the year may be that of the collection rather than of each story.
- Only the first author is considered.
- Authors with no entry in Wikidata or Open Library cannot be identified; such books are reported as DOUBTFUL.
- The EPUB information page is only recognised in the formats described above.
- Processing a large library with an empty cache takes time: a book by an author not yet looked up needs several requests.

## Finding the books written at your age

Search for `#author_age:=50` to list the books whose authors were 50, or use a margin:

```
#author_age:>=48 and #author_age:<=52
```

To keep it at hand, save the search: type it in the search box, click the *Saved searches* button (the star next to the search box), choose *Save current search* and name it, for example, «Books of my age». Edit the numbers whenever you have a birthday.

## Source code

https://github.com/jmarinlorenzo-hub/calibre-author-age

## License and credits

Author Age is free software, licensed under the **GNU General Public License v3** (see `LICENSE`).

The structure of the plugin (toolbar button with menu, background job, settings with custom columns) follows the **Count Pages** plugin by Grant Drake (kiwidude), also GPL v3.

Data from Wikidata (CC0) and Open Library.
