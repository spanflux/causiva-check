"""Page text from pdfminer.six, laid out like poppler's `pdftotext -layout`: each text line placed at its x position,
lines that share a height joined into one row. Used when poppler is not installed (for example on Vercel)."""
from pdfminer.high_level import extract_pages
from pdfminer.layout import LAParams, LTTextLineHorizontal
import statistics

def _lines(obj):
    if isinstance(obj, LTTextLineHorizontal):
        yield obj
    elif hasattr(obj, "__iter__"):
        for o in obj:
            yield from _lines(o)

def pdfminer_pages(path, laparams=None):
    out = []
    for page in extract_pages(path, laparams=laparams or LAParams()):
        lines = [l for l in _lines(page) if l.get_text().strip()]
        if not lines:
            out.append(""); continue
        widths = [(l.x1 - l.x0) / max(1, len(l.get_text().rstrip("\n"))) for l in lines if len(l.get_text().strip()) > 3]
        cw = statistics.median(widths) if widths else 5.0
        lh = statistics.median([l.y1 - l.y0 for l in lines])
        lines.sort(key=lambda l: (-(l.y0 + l.y1) / 2, l.x0))
        rows, cur, cy = [], [], None
        for l in lines:
            y = (l.y0 + l.y1) / 2
            if cy is not None and abs(y - cy) > lh * 0.5:
                rows.append((cy, cur)); cur = []
            if not cur: cy = y
            cur.append(l)
        if cur: rows.append((cy, cur))
        text, prev = [], None
        for y, row in rows:
            if prev is not None and prev - y > lh * 1.9:
                text.append("")
            prev = y
            s, end = "", None
            for l in sorted(row, key=lambda l: l.x0):
                t = " ".join(l.get_text().split())
                if s and l.x0 - end < cw * 1.5:          # pieces of one line of text (a footnote mark, a font change)
                    small = (l.y1 - l.y0) < lh * 0.8
                    s += ("" if small and l.x0 - end < cw * 0.5 else " ") + t
                else:
                    col = int(round((l.x0 - page.x0) / cw))
                    if s:
                        col = max(col, len(s) + 3)
                    s = s.ljust(col) + t
                end = l.x1
            text.append(s)
        out.append("\n".join(text))
    return out


def pdfminer_blocks(path, laparams=None, pages=None):
    """The text boxes of each page in pdfminer's reading order: a paragraph, a heading or a chart label each.
    Reading boxes, not lines, keeps side boxes and the columns of magazine layouts apart. pages: only these page numbers."""
    from pdfminer.layout import LTTextBoxHorizontal
    out = []
    for page in extract_pages(path, page_numbers=[p - 1 for p in pages] if pages else None,
                              laparams=laparams or LAParams(boxes_flow=0.5, line_margin=1.0)):
        boxes = []
        for b in page:
            if isinstance(b, LTTextBoxHorizontal):
                lines = [" ".join(l.get_text().split()) for l in b if l.get_text().strip()]
                if lines:
                    boxes.append("\n".join(lines))
        out.append(boxes)
    return out
