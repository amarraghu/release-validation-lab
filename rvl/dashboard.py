"""Build the multi-team release validation dashboard as one static HTML file.

    python -m rvl dashboard            # writes site/index.html
    open site/index.html               # or publish it with GitHub Pages (see cd.yml)

Everything on the page is computed from files the rest of the lab produces:
data/history.db, data/efficacy_report.json, data/selector_eval.json,
data/pipeline_eval.json and (if present) out/cd/certificate.json.
"""

import datetime as dt
import html
import json

from rvl import collateral, history
from rvl.paths import DATA, EFFICACY_REPORT, OUT, ROOT, SELECTOR_EVAL, rel

PIPELINE_EVAL = DATA / "pipeline_eval.json"
INK, MUTED, GRID, ACCENT, GOOD, WARN, BAD = "#1d2433", "#667085", "#e4e7ec", "#2f6fec", "#1f9d55", "#d98e04", "#d64545"


def esc(x) -> str:
    return html.escape(str(x))


def _load(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


# ---------------------------------------------------------------- tiny SVG charts
def line_chart(labels, series, height=200, width=560, fmt=lambda v: f"{v:.0f}", y_max=None, title="",
               legend=False):
    """series: list of (name, values, color, dashed). legend=True draws a key instead of end labels."""
    left, right, y0, bottom = 44, 16, (48 if legend else 28), 28
    w, h = width - left - right, height - y0 - bottom
    vmax = y_max or max([max(v) for _, v, _, _ in series if v] + [1]) * 1.1
    n = len(labels)
    x = lambda i: left + (w * i / max(n - 1, 1))  # noqa: E731
    y = lambda v: y0 + h - (h * v / vmax if vmax else 0)  # noqa: E731
    parts = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="{esc(title)}">']
    for k in range(5):
        val = vmax * k / 4
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(val):.1f}" y2="{y(val):.1f}" stroke="{GRID}"/>')
        parts.append(f'<text x="{left - 6}" y="{y(val) + 4:.1f}" text-anchor="end" class="tick">{esc(fmt(val))}</text>')
    step = max(1, n // 8)
    for i in range(0, n, step):
        parts.append(f'<text x="{x(i):.1f}" y="{height - 8}" text-anchor="middle" class="tick">{esc(labels[i])}</text>')
    for name, values, color, dashed in series:
        pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2"{dash}/>')
        if not legend:
            parts.append(f'<text x="{x(len(values) - 1) + 4:.1f}" y="{y(values[-1]) - 6:.1f}" text-anchor="end" '
                         f'class="lbl" fill="{color}">{esc(name)}</text>')
    if legend:
        for k, (name, _, color, dashed) in enumerate(series):
            lx, ly = left + (k % 2) * 250, 12 + (k // 2) * 16
            dash = ' stroke-dasharray="5 4"' if dashed else ""
            parts.append(f'<line x1="{lx}" x2="{lx + 22}" y1="{ly}" y2="{ly}" stroke="{color}" stroke-width="2"{dash}/>'
                         f'<text x="{lx + 28}" y="{ly + 4}" class="lbl">{esc(name)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def stacked_bars(labels, stacks, height=200, width=560, title=""):
    """stacks: list of (name, values, color) stacked bottom to top."""
    left, right, y0, bottom = 44, 16, 28, 28
    w, h = width - left - right, height - y0 - bottom
    totals = [sum(s[1][i] for s in stacks) for i in range(len(labels))]
    vmax = max(totals + [1]) * 1.1
    bw = w / len(labels) * 0.7
    parts = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="{esc(title)}">']
    for k in range(5):
        val = vmax * k / 4
        yy = y0 + h - h * val / vmax
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{GRID}"/>')
        parts.append(f'<text x="{left - 6}" y="{yy + 4:.1f}" text-anchor="end" class="tick">{val:.0f}</text>')
    for i, label in enumerate(labels):
        cx = left + w * (i + 0.5) / len(labels)
        base = 0
        for name, values, color in stacks:
            v = values[i]
            top_y = y0 + h - h * (base + v) / vmax
            parts.append(f'<rect x="{cx - bw / 2:.1f}" y="{top_y:.1f}" width="{bw:.1f}" '
                         f'height="{h * v / vmax:.1f}" fill="{color}"><title>{esc(label)} {esc(name)}: {v}</title></rect>')
            base += v
        if i % max(1, len(labels) // 8) == 0:
            parts.append(f'<text x="{cx:.1f}" y="{height - 8}" text-anchor="middle" class="tick">{esc(label)}</text>')
    lx = left
    for name, _, color in stacks:
        parts.append(f'<rect x="{lx}" y="8" width="10" height="10" fill="{color}"/>'
                     f'<text x="{lx + 14}" y="17" class="lbl">{esc(name)}</text>')
        lx += 14 + 8 * len(name) + 16
    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------- data
def weekly(conn):
    rows = conn.execute("""
        SELECT c.week,
               COUNT(*) AS changes,
               SUM(c.author_kind = 'agent') AS agent_changes,
               SUM(EXISTS (SELECT 1 FROM runs r WHERE r.commit_id = c.commit_id AND r.outcome = 'flaky')) AS flaky_red,
               (SELECT SUM(r.duration_s) FROM runs r JOIN commits c2 ON c2.commit_id = r.commit_id
                 WHERE c2.week = c.week) / 3600.0 AS test_hours
        FROM commits c GROUP BY c.week ORDER BY c.week""").fetchall()
    bugs = {r["week"]: dict(r) for r in conn.execute("""
        SELECT c.week, COUNT(*) AS bugs, SUM(b.detected_stage = 'ci') AS ci,
               SUM(b.detected_stage = 'replay') AS replay, SUM(b.detected_stage = 'production') AS prod
        FROM bugs b JOIN commits c ON c.commit_id = b.introduced_in GROUP BY c.week""")}
    out = []
    for r in rows:
        b = bugs.get(r["week"], {"bugs": 0, "ci": 0, "replay": 0, "prod": 0})
        out.append({**dict(r), **{k: b[k] or 0 for k in ("bugs", "ci", "replay", "prod")}})
    return out


def team_scorecard(conn, efficacy, recent_weeks):
    manifests = collateral.load_manifests()
    by_team = {}
    for r in efficacy:
        by_team.setdefault(r["team"], []).append(r)
    bug_rows = conn.execute(f"""
        SELECT b.team, COUNT(*) AS bugs, SUM(b.detected_stage = 'ci') AS ci,
               SUM(b.detected_stage = 'replay') AS replay, SUM(b.escaped) AS escaped,
               SUM(b.escaped AND b.severity = 'sev1') AS sev1_escaped
        FROM bugs b JOIN commits c ON c.commit_id = b.introduced_in
        WHERE c.week >= {recent_weeks} GROUP BY b.team""").fetchall()
    bugs = {r["team"]: dict(r) for r in bug_rows}
    cards = []
    for team, m in sorted(manifests.items()):
        tests = by_team.get(team, [])
        over_slo = [t for t in tests if t["recent_flake_rate"] > m.flake_rate_slo]
        quarantined = [t for t in tests if t["decision"] == "quarantine"]
        risky_q = [t for t in quarantined if t["unique_catches"] > 0]
        deletable = [t for t in tests if t["decision"] == "delete-candidate"]
        runtime = sum(t["runtime_s"] for t in tests if t["decision"] not in ("quarantine", "demote"))
        b = bugs.get(team, {"bugs": 0, "ci": 0, "replay": 0, "escaped": 0, "sev1_escaped": 0})
        caught_ci = (b["ci"] or 0) / b["bugs"] if b["bugs"] else 1.0
        status = "good"
        if (b["sev1_escaped"] or 0) > 0 or risky_q:
            status = "bad"
        elif (b["escaped"] or 0) > 0 or over_slo:
            status = "warn"
        cards.append({
            "team": team, "owner": m.owner, "criticality": m.criticality, "tests": len(tests),
            "slo": m.flake_rate_slo, "over_slo": len(over_slo), "quarantined": len(quarantined),
            "risky_quarantine": len(risky_q), "delete": len(deletable),
            "runtime": runtime, "bugs": b["bugs"] or 0, "caught_ci": caught_ci,
            "replay": b["replay"] or 0, "escaped": b["escaped"] or 0,
            "sev1_escaped": b["sev1_escaped"] or 0, "status": status,
        })
    return cards


# ---------------------------------------------------------------- page
def build_page() -> str:
    conn = history.require()
    efficacy = _load(EFFICACY_REPORT, [])
    sel = _load(SELECTOR_EVAL)
    pipe = _load(PIPELINE_EVAL)
    cert = _load(OUT / "cd" / "certificate.json")
    weeks = weekly(conn)
    last = weeks[-4:]
    recent_week = weeks[-8]["week"] if len(weeks) >= 8 else 0
    labels = [f"W{w['week'] + 1}" for w in weeks]

    changes4 = sum(w["changes"] for w in last)
    bugs4 = sum(w["bugs"] for w in last)
    ci4 = sum(w["ci"] for w in last)
    prod4 = sum(w["prod"] for w in last)
    flaky4 = sum(w["flaky_red"] for w in last) / changes4 if changes4 else 0
    agent4 = sum(w["agent_changes"] for w in last) / changes4 if changes4 else 0
    tiles = [
        ("Escaped defects", f"{prod4}", "last 4 weeks, found by customers", BAD if prod4 else GOOD),
        ("Caught before merge", f"{ci4 / bugs4:.0%}" if bugs4 else "n/a", f"{ci4} of {bugs4} bugs, last 4 weeks", INK),
        ("Changes hit by flakes", f"{flaky4:.0%}", "at least one flaky failure, last 4 weeks", WARN if flaky4 > 0.1 else GOOD),
        ("Agent-written changes", f"{agent4:.0%}", f"{changes4} changes in the last 4 weeks", ACCENT),
    ]
    if sel:
        from rvl.policy import release_policy
        strategy = release_policy()["selection"]["strategy"]
        m30 = next(c for c in sel["curves"][strategy] if c["budget"] == 0.3)
        r30 = next(c for c in sel["curves"]["random"] if c["budget"] == 0.3)
        tiles.append(("Selector at 30% budget", f"{m30['change_recall']:.0%}",
                      f"of bad changes caught (random: {r30['change_recall']:.0%}); "
                      f"{m30['test_recall']:.0%} of failing tests", INK))
    if pipe:
        s = pipe["summary"]
        tiles.append(("Pipeline eval", f"{s['caught_by_pipeline']}/{s['faults']}",
                      f"seeded faults caught; escaped: {', '.join(s['escaped']) or 'none'}",
                      BAD if s["escaped"] else GOOD))

    trend_agents = stacked_bars(labels, [("human", [w["changes"] - w["agent_changes"] for w in weeks], "#98a2b3"),
                                         ("agent", [w["agent_changes"] for w in weeks], ACCENT)],
                                title="Changes per week by author")
    trend_quality = line_chart(labels, [
        ("% changes hit by a flake", [100 * w["flaky_red"] / w["changes"] for w in weeks], WARN, False),
        ("bugs per 100 changes", [100 * w["bugs"] / w["changes"] for w in weeks], BAD, False)],
        fmt=lambda v: f"{v:.0f}", title="Flakiness and bug rate per week")
    trend_cost = line_chart(labels, [("full-suite test-hours", [w["test_hours"] for w in weeks], INK, False)],
                            fmt=lambda v: f"{v:.0f}h", title="Test-hours per week if every change ran everything")
    sel_chart = ""
    if sel:
        from rvl.policy import release_policy
        strat = release_policy()["selection"]["strategy"]
        b = [f"{c['budget']:.0%}" for c in sel["curves"][strat]]
        sel_chart = line_chart(b, [
            ("model: bad changes", [100 * c["change_recall"] for c in sel["curves"][strat]], ACCENT, False),
            ("model: failing tests", [100 * c["test_recall"] for c in sel["curves"][strat]], ACCENT, True),
            ("random: bad changes", [100 * c["change_recall"] for c in sel["curves"]["random"]], "#98a2b3", False),
            ("random: failing tests", [100 * c["test_recall"] for c in sel["curves"]["random"]], "#98a2b3", True)],
            y_max=100, fmt=lambda v: f"{v:.0f}%", title="Recall versus test budget", legend=True, height=230)

    cards = team_scorecard(conn, efficacy, recent_week)
    color = {"good": GOOD, "warn": WARN, "bad": BAD}
    team_rows = "".join(
        f"<tr><td><span class='dot' style='background:{color[c['status']]}'></span><b>{esc(c['team'])}</b>"
        f"<div class='sub'>{esc(c['owner'])} · {esc(c['criticality'])} criticality</div></td>"
        f"<td class='num'>{c['tests']}</td>"
        f"<td class='num'>{c['over_slo']} <span class='sub'>/ SLO {c['slo']:.1%}</span></td>"
        f"<td class='num'>{c['quarantined']}{' <b style=color:' + BAD + '>(' + str(c['risky_quarantine']) + ' sole catcher' + ('s' if c['risky_quarantine'] > 1 else '') + ')</b>' if c['risky_quarantine'] else ''}</td>"
        f"<td class='num'>{c['delete']}</td>"
        f"<td class='num'>{c['runtime']:.0f}s</td>"
        f"<td class='num'>{c['bugs']}</td><td class='num'>{c['caught_ci']:.0%}</td>"
        f"<td class='num'>{c['replay']}</td>"
        f"<td class='num' style='color:{BAD if c['sev1_escaped'] else INK}'>{c['escaped']}"
        f"{' <span class=sub>(' + str(c['sev1_escaped']) + ' sev1)</span>' if c['sev1_escaped'] else ''}</td></tr>"
        for c in cards)

    def test_list(decision, note):
        rows = [r for r in efficacy if r["decision"] == decision]
        if not rows:
            return f"<p class='sub'>None.</p>"
        items = "".join(
            f"<tr><td><code>{esc(r['test_id'].replace('tests/', ''))}</code></td><td>{esc(r['team'])}</td>"
            f"<td class='num'>{r['recent_flake_rate']:.1%}</td><td class='num'>{r['bugs_caught']}</td>"
            f"<td class='num' style='color:{BAD if r['unique_catches'] and decision == 'quarantine' else INK}'>"
            f"{r['unique_catches']}</td><td class='num' style='color:{BAD if r['mutation_kills'] and decision == 'quarantine' else INK}'>{r['mutation_kills']}</td>"
            f"<td class='sub'>{esc(r['why'])}</td></tr>" for r in rows)
        return (f"<p class='sub'>{note}</p><table><tr><th>Test</th><th>Team</th><th>Recent flake rate</th>"
                f"<th>Bugs caught</th><th>Sole catcher of</th><th>Seeded faults killed</th><th>Why</th></tr>{items}</table>")

    pipe_html = ""
    if pipe:
        stage_color = lambda s: BAD if s.startswith("ESCAPED") else (WARN if s.startswith("CD") else GOOD)  # noqa: E731
        pipe_html = "<table><tr><th>Fault</th><th>What broke</th><th>Kind</th><th>Risk tier</th><th>Caught at</th></tr>" + "".join(
            f"<tr><td>{esc(r['fault'])}</td><td>{esc(r['title'])}</td><td>{esc(r['kind'])}</td>"
            f"<td>{esc(r['risk_tier'])}</td><td style='color:{stage_color(r['caught_at'])}'><b>{esc(r['caught_at'])}</b></td></tr>"
            for r in pipe["faults"]) + "</table>"

    cert_html = "<p class='sub'>No release candidate yet. Run <code>python -m rvl cd</code>.</p>"
    if cert:
        v = cert["blessing"]["verdict"]
        cert_html = (f"<p><b style='color:{GOOD if v == 'BLESSED' else BAD}'>{esc(v)}</b> · "
                     f"{esc(cert['release_id'])} · candidate {esc(cert['candidate']['label'])} vs baseline "
                     f"{esc(cert['baseline']['label'])} · policy {esc(cert['policy_version'])} · {esc(cert['created'])}</p>"
                     "<table><tr><th>Check</th><th>Result</th><th>Detail</th></tr>" + "".join(
                         f"<tr><td>{esc(c['check'])}</td><td style='color:{GOOD if c['passed'] else BAD}'>"
                         f"{'pass' if c['passed'] else 'FAIL'}</td><td>{esc(c['detail'])}</td></tr>"
                         for c in cert["blessing"]["checks"]) + "</table>")

    tile_html = "".join(f"<div class='tile'><div class='k'>{esc(k)}</div><div class='v' style='color:{c}'>{esc(v)}</div>"
                        f"<div class='sub'>{esc(s)}</div></div>" for k, v, s, c in tiles)
    generated = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Release validation dashboard</title>
<style>
 body {{ font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: {INK};
        margin: 0; background: #f7f8fa; }}
 main {{ max-width: 1180px; margin: 0 auto; padding: 28px 24px 60px; }}
 h1 {{ font-size: 22px; margin: 0 0 4px; }} h2 {{ font-size: 16px; margin: 32px 0 10px; }}
 .sub {{ color: {MUTED}; font-size: 12.5px; }}
 .tiles {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-top: 18px; }}
 .tile, .panel {{ background: #fff; border: 1px solid {GRID}; border-radius: 10px; padding: 14px 16px; }}
 .tile .k {{ font-size: 12.5px; color: {MUTED}; }} .tile .v {{ font-size: 26px; font-weight: 650; margin: 2px 0; }}
 .grid2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 12px; }}
 .panel h3 {{ font-size: 13.5px; margin: 0 0 6px; }}
 .chart {{ width: 100%; height: auto; }} .tick {{ font-size: 11px; fill: {MUTED}; }} .lbl {{ font-size: 11.5px; fill: {INK}; }}
 table {{ border-collapse: collapse; width: 100%; background: #fff; border: 1px solid {GRID}; border-radius: 10px; overflow: hidden; }}
 th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid {GRID}; vertical-align: top; }}
 th {{ font-size: 12px; color: {MUTED}; font-weight: 600; background: #fbfbfc; }}
 td.num {{ text-align: right; white-space: nowrap; }} code {{ font-size: 12px; }}
 .dot {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 7px; }}
</style></head><body><main>
<h1>Release validation · org dashboard</h1>
<div class="sub">minisnow · {len(weeks)} weeks of history · generated {generated} · data: data/history.db (simulated)</div>
<div class="tiles">{tile_html}</div>

<h2>Trends</h2>
<div class="grid2">
 <div class="panel"><h3>Change volume is growing, and agents write a rising share</h3>{trend_agents}</div>
 <div class="panel"><h3>Flakiness and bug rate per week</h3>{trend_quality}</div>
 <div class="panel"><h3>What running everything on every change would cost</h3>{trend_cost}</div>
 <div class="panel"><h3>Test selection: recall versus budget (held-out history)</h3>{sel_chart}
   <div class="sub">Solid: share of bad changes caught. Dashed: share of failing tests caught. Budget = share of full-suite runtime.</div></div>
</div>

<h2>Team scorecard</h2>
<div class="sub" style="margin-bottom:8px">Bugs are counted for the last 8 weeks. Red: a severity-1 escape, or a quarantined test that was the only one catching some bugs. Amber: any other escape, or tests over the flake SLO.</div>
<table><tr><th>Team</th><th>Tests</th><th>Over flake SLO</th><th>Quarantined</th><th>Delete candidates</th>
<th>Blocking runtime</th><th>Bugs</th><th>Caught in CI</th><th>Caught by replay</th><th>Escaped</th></tr>{team_rows}</table>

<h2>Test health decisions</h2>
<div class="panel"><h3>Quarantined: flaky beyond the team's SLO (not blocking merges)</h3>
{test_list("quarantine", "A quarantined test that is the sole catcher of past bugs, or the only killer of a seeded fault, is a hole in the net: fix it, do not leave it in quarantine.")}</div>
<div class="panel" style="margin-top:12px"><h3>Demoted: expensive and never the only catcher</h3>{test_list("demote", "These run after merge and in CD instead of on every pull request.")}</div>
<div class="panel" style="margin-top:12px"><h3>Delete candidates: caught (almost) nothing and kill no seeded fault</h3>{test_list("delete-candidate", "A human decides. Low efficacy usually means weak assertions.")}</div>

<h2>Pipeline eval: where would each seeded bug be caught today?</h2>
{pipe_html or "<p class='sub'>Run <code>python -m rvl eval pipeline</code>.</p>"}

<h2>Latest release candidate</h2>
<div class="panel">{cert_html}</div>
</main></body></html>
"""


def main(args) -> None:
    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(build_page())
    print(f"Wrote {rel(out_dir / 'index.html')}")
