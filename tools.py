"""
Tools (plain Python functions) used by the agents.

They work on any SQLite database: no table or column names are hard-coded,
so the agents inspect the schema first and adapt to it.

The actual work (cleaning, calculations) is done here with SQL and plain
Python. The LLM only decides which tool to call and when.

Only the Python standard library is used (no pandas), so there are no
compiled third-party extensions to install or to be blocked by the OS.
"""
import html
import re
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

# Project folder = the folder that contains the ecommerce_agent/ package
PROJECT_DIR = Path(__file__).resolve().parent.parent
REPORTS_DIR = PROJECT_DIR / "reports"
CHARTS_DIR = REPORTS_DIR / "charts"


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #
def _db(db_path: str) -> Path:
    """Resolve a database path (relative paths are relative to the project folder)."""
    p = Path(db_path)
    if not p.is_absolute():
        p = PROJECT_DIR / p
    if not p.exists():
        raise FileNotFoundError(f"Database not found: {p}")
    return p


def _safe_name(name: str) -> str:
    """Allow only simple table names, to prevent SQL injection."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"Invalid table name: {name}")
    return name


def _read_table(con: sqlite3.Connection, table: str) -> tuple[list[str], list[tuple]]:
    """Return (column names, rows) for a table."""
    cur = con.execute(f'SELECT * FROM "{table}"')
    columns = [d[0] for d in cur.description]
    return columns, cur.fetchall()


def _column(rows: list, i: int) -> list:
    return [r[i] for r in rows]


def _is_text(values: list) -> bool:
    non_null = [v for v in values if v is not None]
    return bool(non_null) and all(isinstance(v, str) for v in non_null)


def _is_number(values: list) -> bool:
    non_null = [v for v in values if v is not None]
    return bool(non_null) and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null)


def _is_category(values: list) -> bool:
    """A text column with few distinct values (e.g. city, status) is treated as a category."""
    non_null = [v for v in values if v is not None]
    distinct = {v.strip().lower() for v in non_null}
    return bool(non_null) and len(distinct) <= max(30, len(non_null) * 0.05)


def _variant_groups(values: list) -> dict:
    """Finds different spellings of the same value (e.g. 'UPI', 'upi', ' upi ')
    and maps each of them to the most common, properly trimmed form."""
    counts = Counter(v for v in values if v is not None)
    groups: dict[str, list] = {}
    for val, cnt in counts.items():
        groups.setdefault(val.strip().lower(), []).append((val, cnt))
    mapping = {}
    for variants in groups.values():
        if len(variants) > 1:
            best = max(variants, key=lambda v: (v[0] == v[0].strip(), v[1]))[0].strip()
            for v, _ in variants:
                if v != best:
                    mapping[v] = best
    return mapping


def _null_counts(columns: list[str], rows: list) -> dict:
    counts = {c: sum(1 for r in rows if r[i] is None) for i, c in enumerate(columns)}
    return {c: n for c, n in counts.items() if n > 0}


# --------------------------------------------------------------------------- #
# Inspection
# --------------------------------------------------------------------------- #
def list_tables(db_path: str) -> dict:
    """Lists every table in the database with its columns (and types) and row count.
    Always call this first when working with a database.

    Args:
        db_path: Path to the SQLite database file, e.g. "ecommerce.db".
    """
    with sqlite3.connect(_db(db_path)) as con:
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        tables = {}
        for t in names:
            cols = [{"name": c[1], "type": c[2]} for c in con.execute(f'PRAGMA table_info("{t}")')]
            rows = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            tables[t] = {"rows": rows, "columns": cols}
    return {"database": db_path, "tables": tables}


def preview_table(db_path: str, table: str, n_rows: int) -> dict:
    """Returns the first few rows of a table, to understand what the data looks like.

    Args:
        db_path: Path to the SQLite database file.
        table: Name of the table.
        n_rows: Number of rows to return (5-10 is usually enough, max 50).
    """
    table = _safe_name(table)
    with sqlite3.connect(_db(db_path)) as con:
        cur = con.execute(f'SELECT * FROM "{table}" LIMIT ?', (int(min(n_rows, 50)),))
        columns = [d[0] for d in cur.description]
        rows = [dict(zip(columns, r)) for r in cur.fetchall()]
    return {"table": table, "rows": rows}


# --------------------------------------------------------------------------- #
# Cleaning
# --------------------------------------------------------------------------- #
def data_quality_report(db_path: str, table: str) -> dict:
    """Finds data quality issues in a table: duplicate rows, missing (null) values,
    inconsistent spellings/case/whitespace of the same value, and negative numbers.
    It does not change any data; it only reports.

    Args:
        db_path: Path to the SQLite database file.
        table: Name of the table to check.
    """
    table = _safe_name(table)
    with sqlite3.connect(_db(db_path)) as con:
        columns, rows = _read_table(con, table)

    issues = {
        "table": table,
        "total_rows": len(rows),
        "duplicate_rows": len(rows) - len(set(rows)),
        "null_values": _null_counts(columns, rows),
        "inconsistent_text": {},
        "negative_numbers": {},
    }
    for i, col in enumerate(columns):
        values = _column(rows, i)
        if _is_text(values) and _is_category(values):
            mapping = _variant_groups(values)
            if mapping:
                issues["inconsistent_text"][col] = mapping
        elif _is_number(values):
            neg = sum(1 for v in values if v is not None and v < 0)
            if neg and neg < len(rows) * 0.05:   # a few negatives are probably errors
                issues["negative_numbers"][col] = neg
    return issues


def clean_table(db_path: str, table: str) -> dict:
    """Cleans a table and saves the result as a new table named "<table>_clean".
    The original table is never modified.
    It removes duplicate rows, trims leading/trailing whitespace, unifies different
    spellings of the same value (e.g. 'upi' and 'UPI'), and sets clearly invalid
    negative numbers to NULL. It does not guess or fill in missing values.

    Args:
        db_path: Path to the SQLite database file.
        table: Name of the table to clean.
    """
    table = _safe_name(table)
    if table.endswith("_clean"):
        return {"error": "This table is already a cleaned table."}

    with sqlite3.connect(_db(db_path)) as con:
        columns, rows = _read_table(con, table)
        rows_before = len(rows)
        changes = {}

        # 1. Remove exact duplicate rows (keeps the first occurrence, preserves order)
        rows = list(dict.fromkeys(rows))
        changes["duplicates_removed"] = rows_before - len(rows)

        # Work column by column on a mutable copy
        data = [list(r) for r in rows]
        text_fixed, negatives_fixed = {}, {}

        for i, col in enumerate(columns):
            values = _column(data, i)

            # 2. Trim whitespace and unify spellings in text columns
            if _is_text(values):
                n_fixed = 0
                for r in data:
                    if r[i] is not None and r[i] != r[i].strip():
                        r[i] = r[i].strip()
                        n_fixed += 1
                values = _column(data, i)
                if _is_category(values):
                    mapping = _variant_groups(values)
                    for r in data:
                        if r[i] in mapping:
                            r[i] = mapping[r[i]]
                            n_fixed += 1
                if n_fixed:
                    text_fixed[col] = n_fixed

            # 3. Set invalid negative numbers to NULL
            elif _is_number(values):
                neg = sum(1 for v in values if v is not None and v < 0)
                if 0 < neg < len(data) * 0.05:
                    for r in data:
                        if r[i] is not None and r[i] < 0:
                            r[i] = None
                    negatives_fixed[col] = neg

        changes["text_values_fixed"] = text_fixed
        changes["negatives_set_to_null"] = negatives_fixed
        changes["remaining_nulls"] = _null_counts(columns, data)

        # Save to "<table>_clean" with the same column types as the original
        clean = f"{table}_clean"
        con.execute(f'DROP TABLE IF EXISTS "{clean}"')
        con.execute(f'CREATE TABLE "{clean}" AS SELECT * FROM "{table}" WHERE 0')
        placeholders = ", ".join("?" for _ in columns)
        con.executemany(f'INSERT INTO "{clean}" VALUES ({placeholders})', data)

    return {
        "original_table": table,
        "clean_table": clean,
        "rows_before": rows_before,
        "rows_after": len(data),
        "changes": changes,
    }


# --------------------------------------------------------------------------- #
# Analysis
# --------------------------------------------------------------------------- #
def run_sql_query(db_path: str, query: str) -> dict:
    """Runs a single read-only SELECT query and returns the result (max 200 rows).
    Use this for every count, total, average and ranking - never calculate by hand.
    Queries that modify data (DELETE, UPDATE, DROP, ...) are rejected.

    Args:
        db_path: Path to the SQLite database file.
        query: A SQL SELECT query.
    """
    q = query.strip().rstrip(";")
    if not re.match(r"(?is)^\s*(select|with)\b", q) or ";" in q:
        return {"error": "Only a single SELECT query is allowed."}
    uri = f"file:{_db(db_path).as_posix()}?mode=ro"   # open the database read-only
    try:
        with sqlite3.connect(uri, uri=True) as con:
            cur = con.execute(q)
            columns = [d[0] for d in cur.description]
            rows = cur.fetchall()
    except sqlite3.Error as e:
        return {"error": str(e)}
    return {"row_count": len(rows), "rows": [dict(zip(columns, r)) for r in rows[:200]]}


# --------------------------------------------------------------------------- #
# Charts (pure-Python SVG, no plotting library needed)
# --------------------------------------------------------------------------- #
_PALETTE = ["#2563eb", "#16a34a", "#ea580c", "#9333ea", "#0891b2",
            "#dc2626", "#ca8a04", "#4f46e5", "#db2777", "#65a30d"]


def _fmt(v: float) -> str:
    """Short number format for chart labels, e.g. 1234567 -> 1.2M, 4500 -> 4.5K."""
    a = abs(v)
    if a >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if a >= 1_000:
        return f"{v / 1_000:.1f}K"
    return f"{v:.0f}" if float(v).is_integer() else f"{v:.2f}"


def _bar_svg(title: str, labels: list, values: list) -> str:
    """Horizontal bar chart."""
    w, bar_h, gap, left, top = 760, 26, 10, 190, 50
    h = top + len(labels) * (bar_h + gap) + 20
    vmax = max(values) or 1
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
             f'viewBox="0 0 {w} {h}" font-family="Segoe UI, Arial, sans-serif">',
             f'<rect width="{w}" height="{h}" fill="white"/>',
             f'<text x="20" y="30" font-size="18" font-weight="600" fill="#111">{html.escape(title)}</text>']
    for i, (lab, val) in enumerate(zip(labels, values)):
        y = top + i * (bar_h + gap)
        bw = max(2, (w - left - 90) * val / vmax)
        parts += [
            f'<text x="{left - 10}" y="{y + bar_h * 0.68}" font-size="13" text-anchor="end" fill="#333">'
            f'{html.escape(str(lab))[:28]}</text>',
            f'<rect x="{left}" y="{y}" width="{bw:.1f}" height="{bar_h}" rx="3" '
            f'fill="{_PALETTE[i % len(_PALETTE)]}"/>',
            f'<text x="{left + bw + 6:.1f}" y="{y + bar_h * 0.68}" font-size="12" fill="#333">{_fmt(val)}</text>',
        ]
    parts.append("</svg>")
    return "\n".join(parts)


def _line_svg(title: str, labels: list, values: list) -> str:
    """Line chart (for trends over time)."""
    w, h, left, right, top, bottom = 760, 360, 70, 30, 50, 60
    vmax = max(values) or 1
    vmin = min(0, min(values))
    pw, ph = w - left - right, h - top - bottom
    n = len(values)

    def x(i):
        return left + (pw * i / (n - 1) if n > 1 else pw / 2)

    def y(v):
        return top + ph - ph * (v - vmin) / ((vmax - vmin) or 1)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
             f'viewBox="0 0 {w} {h}" font-family="Segoe UI, Arial, sans-serif">',
             f'<rect width="{w}" height="{h}" fill="white"/>',
             f'<text x="20" y="30" font-size="18" font-weight="600" fill="#111">{html.escape(title)}</text>']
    for k in range(5):                                   # horizontal grid lines
        gv = vmin + (vmax - vmin) * k / 4
        gy = y(gv)
        parts += [f'<line x1="{left}" y1="{gy:.1f}" x2="{w - right}" y2="{gy:.1f}" stroke="#e5e7eb"/>',
                  f'<text x="{left - 8}" y="{gy + 4:.1f}" font-size="11" text-anchor="end" fill="#555">{_fmt(gv)}</text>']
    pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
    parts.append(f'<polyline points="{pts}" fill="none" stroke="{_PALETTE[0]}" stroke-width="2.5"/>')
    step = max(1, n // 12)
    for i, (lab, v) in enumerate(zip(labels, values)):
        parts.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3.5" fill="{_PALETTE[0]}"/>')
        if i % step == 0:
            parts.append(f'<text x="{x(i):.1f}" y="{h - bottom + 20}" font-size="11" text-anchor="middle" '
                         f'fill="#555">{html.escape(str(lab))[:10]}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def create_chart(db_path: str, query: str, title: str, chart_type: str) -> dict:
    """Creates a chart from a SQL query and saves it as an SVG image in reports/charts.
    The numbers come straight from the database, so the chart is always accurate.

    Args:
        db_path: Path to the SQLite database file.
        query: A SELECT query returning exactly two columns: a label and a number,
            e.g. "SELECT category, SUM(amount) FROM orders_clean ... GROUP BY category".
            Order the rows the way they should appear (by value for bar charts,
            by date for line charts). At most 25 rows are plotted.
        title: Chart title, e.g. "Sales by Category".
        chart_type: "bar" for comparing categories, or "line" for trends over time.
    """
    result = run_sql_query(db_path, query)
    if "error" in result:
        return result
    rows = result["rows"][:25]
    if not rows or len(rows[0]) != 2:
        return {"error": "The query must return two columns (label, number) and at least one row."}
    labels, values = [], []
    for r in rows:
        lab, val = list(r.values())
        if val is None:
            continue
        try:
            values.append(float(val))
        except (TypeError, ValueError):
            return {"error": "The second column must be numeric."}
        labels.append(lab)
    if not values:
        return {"error": "No numeric values to plot."}

    svg = _line_svg(title, labels, values) if chart_type == "line" else _bar_svg(title, labels, values)
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_").lower() or "chart"
    path = CHARTS_DIR / f"{name}.svg"
    path.write_text(svg, encoding="utf-8")
    return {"chart_file": f"charts/{path.name}", "title": title,
            "data": [{"label": l, "value": v} for l, v in zip(labels, values)]}


# --------------------------------------------------------------------------- #
# Report (Markdown + a self-contained HTML version with the charts embedded)
# --------------------------------------------------------------------------- #
def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)\*", r"<em>\1</em>", text)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", text)


def _markdown_to_html(md: str) -> str:
    """Small Markdown converter: headings, paragraphs, lists, tables, bold,
    and chart images (SVG files are embedded directly into the page)."""
    out, lines, i = [], md.splitlines(), 0
    while i < len(lines):
        line = lines[i].rstrip()
        img = re.fullmatch(r"\s*!\[(.*?)\]\((.+?)\)\s*", line)
        if not line.strip():
            i += 1
        elif img:
            svg_path = REPORTS_DIR / img.group(2)
            if svg_path.suffix == ".svg" and svg_path.exists():
                out.append(f'<figure>{svg_path.read_text(encoding="utf-8")}</figure>')
            else:
                out.append(f'<p><em>[Missing chart: {html.escape(img.group(2))}]</em></p>')
            i += 1
        elif m := re.match(r"(#{1,4})\s+(.*)", line):
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
            i += 1
        elif line.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                head = "".join(f"<th>{_inline(c)}</th>" for c in rows[0])
                body = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>"
                               for r in rows[1:])
                out.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
        elif re.match(r"\s*([-*]|\d+\.)\s+", line):
            ordered = bool(re.match(r"\s*\d+\.", line))
            tag = "ol" if ordered else "ul"
            items = []
            while (i < len(lines) and re.match(r"\s*([-*]|\d+\.)\s+", lines[i])
                   and bool(re.match(r"\s*\d+\.", lines[i])) == ordered):
                items.append(re.sub(r"\s*([-*]|\d+\.)\s+", "", lines[i], count=1))
                i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{_inline(t)}</li>" for t in items) + f"</{tag}>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not re.match(
                    r"\s*(#|\||!\[|[-*]\s|\d+\.\s)", lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(out)


_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>
 body {{ font-family: "Segoe UI", Arial, sans-serif; max-width: 860px; margin: 40px auto;
        padding: 0 24px; color: #1f2937; line-height: 1.6; }}
 h1 {{ border-bottom: 3px solid #2563eb; padding-bottom: 8px; }}
 h2 {{ color: #1e3a8a; margin-top: 32px; }}
 table {{ border-collapse: collapse; width: 100%; margin: 16px 0; }}
 th, td {{ border: 1px solid #d1d5db; padding: 8px 12px; text-align: left; }}
 th {{ background: #eff6ff; }}
 figure {{ margin: 20px 0; text-align: center; }}
 figure svg {{ max-width: 100%; height: auto; border: 1px solid #e5e7eb; border-radius: 6px; }}
 .footer {{ margin-top: 40px; font-size: 12px; color: #6b7280; }}
 @media print {{ body {{ margin: 0; }} figure, table {{ break-inside: avoid; }} }}
</style></head><body>
{body}
<p class="footer">Generated on {date} by the ADK data pipeline.</p>
</body></html>"""


def save_report(title: str, markdown_content: str) -> dict:
    """Saves the report in the project's "reports" folder in two formats:
    a Markdown (.md) file and an HTML (.html) file with the charts embedded.
    The HTML file can be opened in any browser and printed to PDF.
    To include a chart, put its chart_file on its own line as a Markdown image,
    e.g. ![Sales by Category](charts/sales_by_category.svg)

    Args:
        title: Short name for the report, e.g. "sales_report".
        markdown_content: The full report in Markdown format.
    """
    REPORTS_DIR.mkdir(exist_ok=True)
    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_") or "report"
    stem = f"{safe_title}_{datetime.now():%Y%m%d_%H%M%S}"

    md_path = REPORTS_DIR / f"{stem}.md"
    md_path.write_text(markdown_content, encoding="utf-8")

    html_path = REPORTS_DIR / f"{stem}.html"
    html_path.write_text(_HTML_TEMPLATE.format(
        title=html.escape(title), body=_markdown_to_html(markdown_content),
        date=datetime.now().strftime("%d %b %Y, %H:%M")), encoding="utf-8")

    return {"markdown_file": str(md_path), "html_file": str(html_path)}