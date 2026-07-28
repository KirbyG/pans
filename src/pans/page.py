"""Findings as a page someone can open.

`pans.report` renders for a terminal: a digest that is read and a script that
is run. This is the third audience — the person who was sent a result and wants
to see whether to believe it — and it is a separate module because a page is
mostly template, which would swallow the two renderings that are mostly text.

The page exists to make a redescription checkable rather than impressive. Each
side of a finding is a conjunction of thresholds, so each side is a box in the
plane of the two columns it leans on hardest; drawing the rows shows the boxes
overlapping instead of asserting that they do. Rows that cannot be placed are
counted on the page, because on a sparse table they are most of the population
and a plot that omits them silently is an argument rather than evidence.

Self-contained by construction: one HTML file, no network, no fonts to fetch,
readable in light and dark. It is written next to the result it describes, and
what happens to it after that is the caller's business.
"""

import html
import json
import re
from collections.abc import Mapping, Sequence

# A threshold on a plotted column becomes a rule on the chart. Anything more
# elaborate than a bound is left to the SQL, which is printed in full.
# Backticks are optional so these still read findings written before the
# quoting went in — a stored result is not re-rendered, and a page that could
# not find its axes would silently lose every figure.
BOUND = re.compile(r"`?([A-Za-z_][A-Za-z0-9_]*)`?\s*(<=|>=)\s*(-?[0-9.eE+-]+)")
COLUMN = re.compile(r"`?([A-Za-z_][A-Za-z0-9_]*)`?\s*(?:<=|>=|=|IS\s+NOT\s+NULL)")

STATES = (("b", "both descriptions"), ("l", "left only"), ("r", "right only"), ("n", "neither"))


def primary(sql: str, columns: Sequence[str]) -> str:
    """The column a side leans on hardest — most atoms, ties broken by order."""
    used = [c for c in COLUMN.findall(sql) if c in columns]
    if not used:
        return columns[0] if columns else ""
    return max(dict.fromkeys(used), key=used.count)


def axes(finding: Mapping) -> tuple[str, str]:
    """The two columns to plot a finding on, one from each side."""
    return (
        primary(finding.get("left_sql", ""), finding.get("left_columns") or []),
        primary(finding.get("right_sql", ""), finding.get("right_columns") or []),
    )


def cuts(finding: Mapping, x: str, y: str) -> dict:
    """Where each side's thresholds fall on the plotted axes."""
    found = {"x": [], "y": []}
    for sql in (finding.get("left_sql", ""), finding.get("right_sql", "")):
        for column, op, literal in BOUND.findall(sql):
            if column == x:
                found["x"].append([op, float(literal)])
            elif column == y:
                found["y"].append([op, float(literal)])
    return found


def page(presented: Mapping, plots: Sequence[Mapping] = (), source: str = "") -> str:
    """A self-contained HTML report for one presented result."""
    kind = presented.get("kind", "findings")
    findings = presented.get("findings") or []
    body = [_masthead(presented, findings), _partition(presented)]
    if presented.get("renamed"):
        body.append(_renamed(presented))

    if kind in ("failed", "empty") or not findings:
        body.append(_thin(presented))
    else:
        body.append(_legend(bool(plots)))
        body.append(
            '<section><h2>Findings</h2><div class="finds">'
            + "".join(
                _finding(f, i, plots[i - 1] if i <= len(plots) else None)
                for i, f in enumerate(findings, 1)
            )
            + "</div></section>"
        )
    body.append(_footer(presented, source))

    data = json.dumps([_plot_payload(p) for p in plots], separators=(",", ":"))
    return (
        (
            f"<title>{html.escape(_title(presented))}</title>"
            f"<style>{CSS}</style>"
            f"<script>const PLOTS={data};</script>"
            f'<div class="wrap">{"".join(body)}</div>'
            f"<script>{JS}</script>"
        )
        .encode("ascii", "xmlcharrefreplace")
        .decode()
    )


def _title(presented: Mapping) -> str:
    kind = presented.get("kind", "findings")
    if kind == "failed":
        return "Your Spile analysis did not complete"
    if kind == "empty":
        return "Your Spile analysis found nothing to report"
    return f"Your Spile analysis: {len(presented.get('findings') or [])} findings"


def _plot_payload(plot: Mapping) -> dict:
    return {
        "points": [[round(a, 4), round(b, 4), s] for a, b, s in plot.get("points", [])],
        "cuts": plot.get("cuts") or {"x": [], "y": []},
    }


def _masthead(presented: Mapping, findings: Sequence) -> str:
    facts = [
        (f"{presented.get('total', len(findings)):,}", "found"),
        (f"{len(findings):,}", "shown"),
    ]
    parameters = presented.get("parameters") or {}
    for name in ("min_support", "min_uncovered"):
        if name in parameters:
            facts.append((str(parameters[name]), name.replace("_", " ")))
    cells = "".join(
        f"<li><b>{html.escape(v)}</b><span>{html.escape(k)}</span></li>" for v, k in facts
    )
    return (
        '<header><p class="eyebrow">Spile &middot; redescription mining</p>'
        f"<h1>{html.escape(str(presented.get('headline', 'Findings')))}</h1>"
        + (
            f'<p class="stand">{html.escape(str(presented["caveat"]))}</p>'
            if presented.get("caveat")
            else ""
        )
        + f'<ul class="facts">{cells}</ul></header>'
    )


def _partition(presented: Mapping) -> str:
    assumption = presented.get("partition")
    if not assumption:
        return ""
    return (
        "<section><h2>What the run assumed</h2>"
        f'<p class="prose">{html.escape(str(assumption))}</p></section>'
    )


def _renamed(presented: Mapping) -> str:
    """The columns whose names the warehouse would not accept.

    `adt_CD11b.1` becomes `adt_CD11b_1` before the table is written, and the
    emitted SQL names the second because that is the column that exists. A
    reader searching their own file for it finds nothing, which is how this
    surfaced: matching a run's findings back to the uploaded CSV meant
    re-deriving the rewrite by hand. Showing the map costs a paragraph and
    keeps the statements runnable, which rewriting them would not.
    """
    renamed = presented.get("renamed") or {}
    rows = "".join(
        f"<div><dt>{html.escape(str(original))}</dt><dd>{html.escape(str(safe))}</dd></div>"
        for safe, original in sorted(renamed.items())
    )
    return (
        "<section><h2>Column names changed for SQL</h2>"
        '<p class="prose">The statements name the second column because that is what the '
        "warehouse table holds.</p>"
        f'<dl class="renamed">{rows}</dl></section>'
    )


def _thin(presented: Mapping) -> str:
    return (
        "<section><h2>Outcome</h2>"
        f'<p class="prose">{html.escape(str(presented.get("detail", "")))}</p></section>'
    )


def _legend(plotted: bool) -> str:
    if not plotted:
        return ""
    swatches = "".join(f'<li><i class="sw-{code}"></i>{label}</li>' for code, label in STATES)
    return (
        "<section><h2>How to read these</h2>"
        '<p class="prose">Each finding is two descriptions that select nearly the same rows. '
        "Every chart plots one side's strongest column against the other's, a dot per row, "
        "coloured by which descriptions claim it. Dashed rules mark the thresholds themselves. "
        "A Jaccard of 1.000 would mean the two sets are identical.</p>"
        f'<ul class="legend">{swatches}</ul></section>'
    )


def _finding(finding: Mapping, position: int, plot: Mapping | None) -> str:
    counts = [
        ("b", finding.get("both", 0), "both descriptions"),
        ("l", finding.get("left_only", 0), "left only"),
        ("r", finding.get("right_only", 0), "right only"),
        ("n", finding.get("neither", 0), "neither"),
    ]
    tally = "".join(f'<li class="k-{code}"><b>{n:,}</b> {label}</li>' for code, n, label in counts)
    return (
        '<article class="find"><header class="find-h">'
        f'<p class="rank">{position:02d}</p>'
        f'<p class="jac"><span>{finding.get("jaccard", 0):.3f}</span><small>Jaccard</small></p>'
        '</header><div class="find-b">'
        f'<p class="claim">{html.escape(str(finding.get("claim", "")))}</p>'
        + _figure(position, plot, finding)
        + f'<ul class="tally">{tally}</ul>'
        + _sql(finding)
        + "</div></article>"
    )


def _figure(position: int, plot: Mapping | None, finding: Mapping) -> str:
    if not plot or not plot.get("points"):
        return ""
    plottable = plot.get("plottable", len(plot["points"]))
    missing = sum(finding.get(k, 0) for k in ("both", "left_only", "right_only", "neither"))
    unplaceable = max(missing - plottable, 0)
    note = (
        f"{plottable:,} rows carry both plotted columns and are drawn"
        + (f"; {unplaceable:,} are missing one and cannot appear" if unplaceable else "")
        + (f". Showing the first {len(plot['points']):,}" if plot.get("truncated") else "")
        + "."
    )
    claimed = ""
    if plottable:
        share = sum(1 for _, _, s in plot["points"] if s == "b") / len(plot["points"])
        if share >= 0.5:
            claimed = (
                f'<p class="warn">Of the rows measured on both plotted columns, this finding '
                f"claims <b>{share:.0%}</b>. A description that selects most of what it could "
                "select is close to describing nothing.</p>"
            )
    return (
        f'<figure class="plot"><canvas data-plot="{position - 1}" width="760" height="470">'
        "</canvas><figcaption>"
        f'<span class="ax">{html.escape(plot["y"])}</span> against '
        f'<span class="ax">{html.escape(plot["x"])}</span>. {note}</figcaption></figure>' + claimed
    )


def _sql(finding: Mapping) -> str:
    def side(label: str, columns, sql: str) -> str:
        names = ", ".join(html.escape(str(c)) for c in (columns or []))
        return (
            f'<p class="sql-l"><span class="chip">{label}</span>{names}</p>'
            f"<pre>{html.escape(str(sql))}</pre>"
        )

    return (
        '<div class="sql">'
        + side("left", finding.get("left_columns"), finding.get("left_sql", ""))
        + side("right", finding.get("right_columns"), finding.get("right_sql", ""))
        + "</div>"
    )


def _footer(presented: Mapping, source: str) -> str:
    parameters = presented.get("parameters") or {}
    settings = " &middot; ".join(
        f"{html.escape(k)} {html.escape(str(v))}" for k, v in sorted(parameters.items())
    )
    return (
        "<footer>"
        + (f"Source: {html.escape(source)}<br>" if source else "")
        + (f"Parameters: {settings}<br>" if settings else "")
        + "Every statement above runs against the source table as written."
        "</footer>"
    )


CSS = """
:root{color-scheme:light dark;--ground:#f0f1f2;--ground-2:#e6e8ea;--rule:#c8ccd0;
--text:#171a1d;--dim:#576068;--faint:#88919a;--b:#1c7a6d;--l:#9a6b12;--r:#a8414f;
--accent:#4a5a8a;--warn-bg:#e4e6e8;
--mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace;
--sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
@media(prefers-color-scheme:dark){:root{--ground:#0f1214;--ground-2:#171b1f;--rule:#293036;
--text:#dbe1e5;--dim:#95a0a8;--faint:#66707a;--b:#48c0ac;--l:#d8a341;--r:#e0687a;
--accent:#8c9de0;--warn-bg:#1a1f23}}
:root[data-theme=dark]{--ground:#0f1214;--ground-2:#171b1f;--rule:#293036;--text:#dbe1e5;
--dim:#95a0a8;--faint:#66707a;--b:#48c0ac;--l:#d8a341;--r:#e0687a;--accent:#8c9de0;
--warn-bg:#1a1f23}
:root[data-theme=light]{--ground:#f0f1f2;--ground-2:#e6e8ea;--rule:#c8ccd0;--text:#171a1d;
--dim:#576068;--faint:#88919a;--b:#1c7a6d;--l:#9a6b12;--r:#a8414f;--accent:#4a5a8a;
--warn-bg:#e4e6e8}
body{background:var(--ground);color:var(--text);font-family:var(--sans);font-size:16px;
line-height:1.6;-webkit-font-smoothing:antialiased}
.wrap{max-width:62rem;margin:0 auto;display:flex;flex-direction:column;gap:3.25rem;
padding:clamp(2rem,6vw,4rem) clamp(1rem,4vw,2.5rem) 5rem}
p{margin:0}.prose{max-width:40rem}
section{display:flex;flex-direction:column;gap:1rem}
.eyebrow{font-family:var(--mono);font-size:.7rem;letter-spacing:.22em;text-transform:uppercase;
color:var(--accent);margin-bottom:1rem}
h1{font-size:clamp(1.5rem,3.6vw,2.1rem);font-weight:700;letter-spacing:-.02em;line-height:1.2;
text-wrap:balance;margin:0 0 1rem;max-width:44rem}
.stand{font-size:1rem;color:var(--dim);max-width:42rem}
.facts{list-style:none;display:flex;flex-wrap:wrap;gap:0 2.4rem;margin:1.8rem 0 0;
padding:1.1rem 0 0;border-top:1px solid var(--rule);font-family:var(--mono);font-size:.78rem;
font-variant-numeric:tabular-nums}
.facts b{display:block;font-size:1.1rem;font-weight:600}
.facts span{color:var(--faint);text-transform:uppercase;letter-spacing:.12em;font-size:.64rem}
h2{font-family:var(--mono);font-size:.72rem;font-weight:600;letter-spacing:.2em;
text-transform:uppercase;color:var(--faint);margin:0 0 1rem}
.legend{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:.5rem 1.6rem;
font-size:.85rem}
.legend li{display:flex;align-items:center;gap:.5rem;color:var(--dim)}
.legend i{width:.85rem;height:.85rem;border-radius:50%;flex:none}
.sw-b{background:var(--b)}.sw-l{background:var(--l)}.sw-r{background:var(--r)}
.sw-n{background:var(--faint);opacity:.4}
.renamed{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:.35rem .8rem;
max-width:44rem;margin:0;font-family:var(--mono);font-size:.78rem}
.renamed div{display:contents}.renamed dt,.renamed dd{margin:0;overflow-wrap:anywhere}
.renamed dt{color:var(--text)}.renamed dd{color:var(--dim)}
.renamed dd:before{content:"\\2192";color:var(--faint);margin-right:.8rem}
.finds{display:flex;flex-direction:column}
.find{display:grid;grid-template-columns:5.5rem 1fr;gap:0 1.5rem;padding:2.3rem 0;
border-top:1px solid var(--rule)}
.find:first-child{border-top-width:2px}
.find-h{display:flex;flex-direction:column;gap:.35rem}
.rank{font-family:var(--mono);font-size:.72rem;letter-spacing:.14em;color:var(--faint)}
.jac{display:flex;flex-direction:column;font-family:var(--mono)}
.jac span{font-size:1.5rem;font-weight:600;font-variant-numeric:tabular-nums;
letter-spacing:-.03em;color:var(--b);line-height:1.1}
.jac small{font-size:.62rem;letter-spacing:.16em;text-transform:uppercase;color:var(--faint)}
.find-b{display:flex;flex-direction:column;gap:1.25rem;min-width:0}
.claim{font-size:1.02rem;max-width:40rem}
.plot{margin:0;display:flex;flex-direction:column;gap:.5rem;min-width:0}
.plot canvas{width:100%;height:auto;max-width:38rem;background:var(--ground-2);
border:1px solid var(--rule);border-radius:2px}
.plot figcaption{font-size:.78rem;color:var(--faint);max-width:38rem;line-height:1.5}
.ax{font-family:var(--mono);color:var(--dim)}
.tally{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:.3rem 1.5rem;
font-size:.8rem;color:var(--dim);font-variant-numeric:tabular-nums}
.tally b{font-family:var(--mono);font-size:.95rem;font-weight:600;margin-right:.3rem}
.k-b b{color:var(--b)}.k-l b{color:var(--l)}.k-r b{color:var(--r)}.k-n b{color:var(--faint)}
.warn{font-size:.84rem;color:var(--dim);background:var(--warn-bg);border-left:2px solid var(--r);
padding:.55rem .85rem;max-width:38rem}
.warn b{color:var(--r);font-family:var(--mono)}
.sql{display:flex;flex-direction:column;gap:.35rem;min-width:0}
.sql-l{font-family:var(--mono);font-size:.72rem;color:var(--faint);display:flex;flex-wrap:wrap;
align-items:center;gap:.5rem;margin-top:.35rem}
.chip{border:1px solid var(--rule);border-radius:2px;padding:.15rem .45rem;
letter-spacing:.1em;text-transform:uppercase}
.sql pre{margin:0;padding:.7rem .85rem;background:var(--ground-2);border-left:2px solid var(--rule);
overflow-x:auto;font-family:var(--mono);font-size:.76rem;line-height:1.55;color:var(--text)}
footer{border-top:1px solid var(--rule);padding-top:1.1rem;font-family:var(--mono);font-size:.7rem;
line-height:1.9;color:var(--faint);overflow-wrap:anywhere}
@media(max-width:34rem){.find{grid-template-columns:1fr;gap:.9rem}
.find-h{flex-direction:row;align-items:baseline;gap:.9rem}
.jac{flex-direction:row;align-items:baseline;gap:.4rem}}
"""

JS = """
const HUES=()=>{const s=getComputedStyle(document.documentElement);return{
b:s.getPropertyValue('--b').trim(),l:s.getPropertyValue('--l').trim(),
r:s.getPropertyValue('--r').trim(),n:s.getPropertyValue('--faint').trim(),
rule:s.getPropertyValue('--rule').trim()};};
const fmt=v=>Math.abs(v)>=10?v.toFixed(0):v.toFixed(Math.abs(v)<1?2:1);
function draw(){const c=HUES();
document.querySelectorAll('canvas[data-plot]').forEach(cv=>{
const p=PLOTS[+cv.dataset.plot];if(!p||!p.points.length)return;
const g=cv.getContext('2d'),w=cv.width,h=cv.height,pad=34;
const xs=p.points.map(q=>q[0]),ys=p.points.map(q=>q[1]);
const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
const sx=v=>pad+(v-x0)/((x1-x0)||1)*(w-2*pad),sy=v=>h-pad-(v-y0)/((y1-y0)||1)*(h-2*pad);
g.clearRect(0,0,w,h);
g.save();g.setLineDash([4,4]);g.lineWidth=1;
(p.cuts.x||[]).forEach(([,v])=>{g.strokeStyle=c.l;g.beginPath();
g.moveTo(sx(v),pad);g.lineTo(sx(v),h-pad);g.stroke();});
(p.cuts.y||[]).forEach(([,v])=>{g.strokeStyle=c.r;g.beginPath();
g.moveTo(pad,sy(v));g.lineTo(w-pad,sy(v));g.stroke();});
g.restore();
for(const code of['n','l','r','b']){g.fillStyle=c[code];
g.globalAlpha=code==='n'?.25:.75;
for(const[x,y,s]of p.points){if(s!==code)continue;
g.beginPath();g.arc(sx(x),sy(y),code==='b'?2.1:1.8,0,6.284);g.fill();}}
g.globalAlpha=1;g.strokeStyle=c.rule;g.lineWidth=1;g.beginPath();
g.moveTo(pad,pad);g.lineTo(pad,h-pad);g.lineTo(w-pad,h-pad);g.stroke();
g.fillStyle=c.n;g.font='11px ui-monospace,Menlo,monospace';g.textBaseline='top';
g.fillText(fmt(x0),pad,h-pad+6);g.textAlign='right';g.fillText(fmt(x1),w-pad,h-pad+6);
g.textAlign='left';g.textBaseline='bottom';g.fillText(fmt(y1),4,pad+10);
g.fillText(fmt(y0),4,h-pad);});}
draw();
matchMedia('(prefers-color-scheme: dark)').addEventListener('change',draw);
new MutationObserver(draw).observe(document.documentElement,
{attributes:true,attributeFilter:['data-theme']});
"""


# Colours as literals rather than custom properties: mail clients do not
# implement var(), and a report that arrives grey is worse than one that
# arrives plain. These are the page's own swatches, resolved.
EMAIL_INK = {"b": "#2f8d5c", "l": "#b57d12", "r": "#bd3c4e", "n": "#c9d0c8"}
EMAIL_EMPTY = "#eef1ed"
EMAIL_RULE = "#c3cac2"
EMAIL_DIM = "#5c6a70"
EMAIL_COLUMNS = 24
EMAIL_ROWS = 12

# Gmail stops rendering at about 102 KB and shows "message clipped", which
# hides whatever is furthest down — the later findings and the caveat. Figures
# are what cost bytes, so they are spent from a budget: the strongest findings
# get one, and once the budget is gone the rest keep their claim, counts and
# SQL and lose only the picture. Clipping is not a graceful degradation; this
# is.
EMAIL_FIGURE_BUDGET = 70_000


def email_grid(plot: Mapping, columns: int = EMAIL_COLUMNS, rows: int = EMAIL_ROWS) -> str:
    """The scatter as a table of coloured cells.

    The page draws its evidence on a `<canvas>`, which every mail client strips
    along with the script that fills it; SVG and `data:` images fare no better,
    and a remote image means hosting the customer's rows behind a URL. What
    survives everywhere is a table with a background colour per cell. So the
    points are binned onto a coarse grid, and each cell takes the colour of
    whichever state holds most of the rows that landed in it.

    Coarse on purpose. This is not the plot — the attachment is the plot. It is
    enough to see two boxes overlapping, or failing to, without leaving the
    inbox.
    """
    points = plot.get("points") or []
    if not points:
        return ""

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x_lo, x_hi = min(xs), max(xs)
    y_lo, y_hi = min(ys), max(ys)
    x_span = (x_hi - x_lo) or 1.0
    y_span = (y_hi - y_lo) or 1.0

    tally: dict[tuple[int, int], dict[str, int]] = {}
    for x, y, state in points:
        column = min(columns - 1, int((x - x_lo) / x_span * columns))
        # Row 0 is the top of the table, so the axis is flipped here rather
        # than by reversing the rows on the way out.
        row = min(rows - 1, int((y_hi - y) / y_span * rows))
        cell = tally.setdefault((row, column), {})
        cell[state] = cell.get(state, 0) + 1

    lines = []
    for row in range(rows):
        # Adjacent cells of one colour become a single cell spanning them.
        # Without this a grid is one element per bin, and seven figures of
        # those is around 460 KB — Gmail stops drawing at about 102 KB and
        # says "message clipped", which loses the findings underneath.
        runs: list[list] = []
        for column in range(columns):
            counts = tally.get((row, column))
            colour = EMAIL_INK[max(counts, key=counts.get)] if counts else EMAIL_EMPTY
            if runs and runs[-1][0] == colour:
                runs[-1][1] += 1
            else:
                runs.append([colour, 1])
        cells = "".join(
            f'<td{f" colspan={width}" if width > 1 else ""} bgcolor="{colour}"'
            f' style="height:9px;font-size:0;line-height:0">&nbsp;</td>'
            for colour, width in runs
        )
        lines.append(f'<tr style="height:9px">{cells}</tr>')

    return (
        '<table cellpadding="0" cellspacing="0" border="0" role="presentation" '
        f'style="border-collapse:collapse;border:1px solid {EMAIL_RULE};margin:10px 0">'
        + "".join(lines)
        + "</table>"
    )


def email_legend() -> str:
    swatches = "".join(
        f'<span style="display:inline-block;margin-right:14px;white-space:nowrap">'
        f'<span style="display:inline-block;width:9px;height:9px;'
        f'background-color:{EMAIL_INK[code]}">'
        f"</span> {label}</span>"
        for code, label in STATES
    )
    return f'<p style="color:{EMAIL_DIM};font-size:12px;margin:6px 0 0">{swatches}</p>'


def _email_finding(finding: Mapping, position: int, plot: Mapping | None) -> str:
    counts = [
        ("both", finding.get("both", 0), EMAIL_INK["b"]),
        ("left only", finding.get("left_only", 0), EMAIL_INK["l"]),
        ("right only", finding.get("right_only", 0), EMAIL_INK["r"]),
        ("neither", finding.get("neither", 0), EMAIL_INK["n"]),
    ]
    tally = " &middot; ".join(
        f'<span style="color:{ink}"><b>{value:,}</b></span> {label}' for label, value, ink in counts
    )
    mono = (
        "font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px;"
        f"background-color:#f2f4f1;border-left:2px solid {EMAIL_RULE};padding:7px 9px;"
        "margin:5px 0;white-space:pre-wrap;word-break:break-word"
    )
    key = finding.get("key") or "*"
    source = finding.get("source", "")
    left = f"SELECT {key} FROM `{source}` WHERE {finding.get('left_sql')};"
    right = f"SELECT {key} FROM `{source}` WHERE {finding.get('right_sql')};"
    return (
        f'<div style="padding:18px 0;border-top:1px solid {EMAIL_RULE}">'
        f'<p style="margin:0 0 4px;font-size:12px;color:{EMAIL_DIM};'
        'font-family:ui-monospace,Menlo,monospace">'
        f'{position:02d} &middot; Jaccard <b style="color:{EMAIL_INK["b"]};font-size:15px">'
        f"{finding.get('jaccard', 0):.3f}</b></p>"
        f'<p style="margin:0 0 8px;font-size:15px;line-height:1.5">'
        f"{html.escape(str(finding.get('claim', '')))}</p>" + (email_grid(plot) if plot else "")
        # Parenthesised: `a + b if plot else ""` binds as `(a + b) if plot`,
        # which drops the claim itself whenever a finding has no figure.
    ) + (
        f'<p style="margin:4px 0 0;font-size:12px;color:{EMAIL_DIM}">{tally}</p>'
        f'<div style="{mono}">{html.escape(left)}</div>'
        f'<div style="{mono}">{html.escape(right)}</div>'
        "</div>"
    )


def email_body(presented: Mapping, plots: Sequence[Mapping] = (), source: str = "") -> str:
    """The report as HTML a mail client will actually draw.

    `page` is the artefact: one self-contained file, canvas plots, a stylesheet.
    This is the same result rendered for somewhere with no script, no
    stylesheet worth relying on, and no custom properties — every rule inline,
    every colour a literal, every figure a table.

    It does not replace the attachment. It is what a reader sees before
    deciding whether to open one.
    """
    findings = presented.get("findings") or []
    parts = [
        '<p style="margin:0 0 6px;font-family:ui-monospace,Menlo,monospace;font-size:11px;'
        'letter-spacing:0.18em;text-transform:uppercase;color:#6f5ea3">'
        "Spile &middot; redescription mining</p>",
        f'<p style="margin:0 0 14px;font-size:15px;line-height:1.55">'
        f"{html.escape(str(presented.get('headline', '')))}</p>",
    ]
    if presented.get("partition"):
        parts.append(
            f'<p style="margin:0 0 10px;font-size:12px;color:{EMAIL_DIM}">'
            f"<b>Column groups:</b> {html.escape(str(presented['partition']))}</p>"
        )
    # A plot the presenter could not read comes through as an empty mapping, so
    # `plots` is a list of them rather than empty. Keying the legend on the list
    # explains four colours that appear nowhere in the message — seen in the
    # send of 2026-07-28, where every membership query was refused and the
    # legend arrived alone.
    if any((p or {}).get("points") for p in plots):
        parts.append(email_legend())
    spent, dropped = 0, 0
    for position, finding in enumerate(findings, 1):
        plot = plots[position - 1] if position <= len(plots) else None
        if plot and spent >= EMAIL_FIGURE_BUDGET:
            plot, dropped = None, dropped + 1
        rendered = _email_finding(finding, position, plot)
        if plot:
            spent += len(rendered)
        parts.append(rendered)
    if dropped:
        parts.append(
            f'<p style="margin:12px 0 0;font-size:12px;color:{EMAIL_DIM}">'
            f"The last {dropped} finding" + ("s are" if dropped > 1 else " is") + " shown without "
            "a chart, to keep this message under the size at which mail clients truncate it. "
            "The attached report draws all of them.</p>"
        )
    if presented.get("caveat"):
        parts.append(
            f'<p style="margin:16px 0 0;padding-left:11px;border-left:2px solid #6f5ea3;'
            f'color:{EMAIL_DIM};font-size:13px">{html.escape(str(presented["caveat"]))}</p>'
        )
    if source:
        parts.append(
            f'<p style="margin:10px 0 0;font-size:11px;color:{EMAIL_DIM};'
            f'font-family:ui-monospace,Menlo,monospace">{html.escape(source)}</p>'
        )
    return (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
        "Helvetica,Arial,sans-serif;max-width:680px;margin:0 auto;padding:22px;"
        'color:#1b2429;background-color:#ffffff">' + "".join(parts) + "</div>"
    )
