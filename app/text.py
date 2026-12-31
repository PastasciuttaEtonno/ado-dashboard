"""Descrizione e criteri di un'attività come testo semplice: l'HTML di Azure DevOps non arriva alla pagina."""
import re
from html.parser import HTMLParser

FIELDS = [
    ("System.Description", "Descrizione"),
    ("Microsoft.VSTS.TCM.ReproSteps", "Passi per riprodurlo"),
    ("Microsoft.VSTS.Common.AcceptanceCriteria", "Criteri di accettazione"),
]
MAX_CHARS = 20000
LINES = {"div", "tr", "table", "blockquote", "pre"}
PARAGRAPHS = {"p", "h1", "h2", "h3", "h4", "h5", "h6"}
SKIP = {"script", "style"}


class _Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = ""
        self.lists = []  # per ogni elenco aperto: None se puntato, altrimenti l'ultimo numero
        self.skip = 0
        self.bullet = False  # punto elenco appena scritto: il testo resta sulla stessa riga

    def newline(self, count=1):
        if self.out and not self.bullet:
            have = len(self.out) - len(self.out.rstrip("\n"))
            self.out += "\n" * max(0, count - have)

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag == "br":
            self.out += "\n"
        elif tag in ("ul", "ol"):
            self.newline()
            self.lists.append(0 if tag == "ol" else None)
        elif tag == "li":
            self.bullet = False
            self.newline()
            mark = "•"
            if self.lists and self.lists[-1] is not None:
                self.lists[-1] += 1
                mark = f"{self.lists[-1]}."
            self.out += "  " * max(0, len(self.lists) - 1) + mark + " "
            self.bullet = True
        elif tag in LINES:
            self.newline()
        elif tag in PARAGRAPHS:
            self.newline(2 if not self.lists else 1)
        elif tag in ("td", "th") and self.out and not self.out.endswith("\n"):
            self.out += "  "
        elif tag == "img":
            self.out += "[immagine]"
            self.bullet = False

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in ("ul", "ol"):
            self.bullet = False
            if self.lists:
                self.lists.pop()
            self.newline()
        elif tag == "li" or tag in LINES:
            self.newline()
        elif tag in PARAGRAPHS:
            self.newline(2 if not self.lists else 1)

    def handle_data(self, data):
        if self.skip:
            return
        data = re.sub(r"\s+", " ", data)
        if self.bullet or not self.out or self.out[-1] in " \n":
            data = data.lstrip()
        if data:
            self.out += data
            self.bullet = False


def plain(html):
    parser = _Plain()
    parser.feed(html)
    parser.close()
    lines = "\n".join(line.rstrip() for line in parser.out.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", lines).strip()


def sections(work_item):
    """Le sezioni non vuote, nell'ordine in cui servono."""
    formats = work_item.get("multilineFieldsFormat") or {}
    out = []
    for field, title in FIELDS:
        raw = work_item["fields"].get(field) or ""
        # I campi scritti in Markdown sono già testo leggibile.
        text = raw.strip() if str(formats.get(field)).lower() == "markdown" else plain(raw)
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS].rstrip() + "…"
        if text:
            out.append({"title": title, "text": text})
    return out
