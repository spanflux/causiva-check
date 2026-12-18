"""Find the web links a document cites, so its sources can be opened without the user uploading them: links
written in the text (also www. links) and, for a PDF, the link annotations behind clickable text."""
import re
from pathlib import Path

MAX_LINKS = 30
URL = re.compile(r"(?:https?://|www\.)[^\s<>\"'`{}|\\^\[\]]+", re.I)
TRAIL = ".,;:!?)]}'\">*"
SKIP = re.compile(r"^mailto:|facebook\.com/shar|twitter\.com/(intent|share)|x\.com/intent|linkedin\.com/share"
                  r"|linkedin\.com/sharing|wa\.me/|api\.whatsapp\.com/send|reddit\.com/submit|pinterest\.com/pin/create",
                  re.I)


def tidy(url):
    """A link with the punctuation around it removed and https:// added to a bare www. link; "" if not usable."""
    url = url.strip()
    while url and url[-1] in TRAIL:
        if url[-1] == ")" and url.count("(") >= url.count(")"):
            break
        url = url[:-1]
    if url.lower().startswith("www."):
        url = "https://" + url
    url = re.sub(r"^(https?://)\d+(www\.)", r"\1\2", url, flags=re.I)    # a footnote number run into the link
    if not re.match(r"https?://[^/\s]+\.[^/\s]+", url, re.I) or SKIP.search(url):
        return ""
    return url


def pdf_links(path):
    """The URI links annotated on each page of a PDF, in page order."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
    except Exception:  # noqa: BLE001 - not a PDF, or unreadable: no annotated links
        return []
    out = []
    for page in reader.pages:
        try:
            annots = page.get("/Annots") or []
            for a in annots:
                a = a.get_object()
                act = a.get("/A")
                act = act.get_object() if act is not None else None
                uri = act.get("/URI") if act is not None else None
                if uri:
                    out.append(str(uri))
        except Exception:  # noqa: BLE001 - a broken annotation is skipped, not fatal
            continue
    return out


def find_links(doc, path=None, limit=MAX_LINKS):
    """The document's web links, de-duplicated in order of first appearance, at most limit of them."""
    found = []
    for text in doc.pages:
        # a link broken by a hyphen at a line end is rejoined; other line breaks end a link
        found += URL.findall(re.sub(r"-\n\s*", "-", text))
    if path and str(path).lower().endswith(".pdf"):
        found += pdf_links(path)
    elif path and str(path).lower().endswith((".html", ".htm")) and Path(path).exists():
        found += re.findall(r"href=[\"'](https?://[^\"']+)", Path(path).read_text(errors="replace"), re.I)
    seen, out = set(), []
    for u in found:
        u = tidy(u)
        key = u.rstrip("/").lower()
        if u and key not in seen:
            seen.add(key)
            out.append(u)
        if len(out) >= limit:
            break
    return out
