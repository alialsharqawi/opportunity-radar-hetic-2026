"""Self-contained HTML report renderer with Business Value, Critical Thinking, and EN/AR RTL toggle."""

from __future__ import annotations

import html
import json
from typing import Any

from src.schemas import EvaluatedOpportunity, PipelineReport


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _flag_label(val: bool | None) -> str:
    if val is True:
        return "Yes"
    if val is False:
        return "No"
    return "Unconfirmed"


def _evidence_badge(status: str) -> tuple[str, str]:
    if status == "Verified":
        return "badge-verified", "Verified"
    if status == "Conditional":
        return "badge-conditional", "Conditional"
    return "badge-blocked", "Blocked - Manual Check Required"


def _prize_badge(opp: EvaluatedOpportunity) -> tuple[str, str, str]:
    p = opp.prize
    if p.prize_type == "cash":
        return "badge-cash", f"Cash: {p.cash_amount_display}", "cash"
    if p.prize_type == "credits":
        return "badge-credits", f"Credits: {p.cash_amount_display}", "non_cash"
    if p.prize_type == "zero_value":
        return "badge-zero", "$0 Non-Cash", "zero"
    if p.prize_type == "non_cash":
        return "badge-noncash", "Non-Cash Perks", "non_cash"
    return "badge-zero", "Prize Unverified", "zero"


def _deadline_pill(opp: EvaluatedOpportunity) -> tuple[str, str]:
    st = opp.deadline_status
    if st == "closing_today":
        return "dl-urgent", f"Closing Today ({opp.deadline})"
    if st == "urgent":
        return "dl-urgent", f"{opp.days_left}d left ({opp.deadline})"
    if st == "upcoming":
        return "dl-ok", f"{opp.days_left}d left ({opp.deadline})"
    if st == "rolling":
        return "dl-rolling", "Rolling Intake"
    return "dl-blocked", "Deadline Unverified"


def _render_card(opp: EvaluatedOpportunity) -> str:
    ev_cls, ev_label = _evidence_badge(opp.evidence_status)
    pz_cls, pz_label, pz_filter = _prize_badge(opp)
    dl_cls, dl_label = _deadline_pill(opp)

    score_cls = "score-high" if opp.fit_score >= 75 else ("score-mid" if opp.fit_score >= 55 else "score-low")
    search_blob = " ".join([
        opp.title,
        opp.organizer,
        opp.location,
        opp.track,
        opp.prize.raw_prize_text,
        opp.source_excerpt,
        opp.why_it_fits,
        " ".join(opp.devils_advocate),
    ]).lower()

    da_items = "".join(f"<li>{_esc(flag)}</li>" for flag in opp.devils_advocate)
    merged_note = ""
    if opp.merged_duplicate_titles:
        merged_note = (
            f'<div class="dup-note">Merged near-duplicate: {_esc(", ".join(opp.merged_duplicate_titles))} '
            f'(sources: {_esc(", ".join(opp.sources))})</div>'
        )
    elif len(opp.sources) > 1:
        merged_note = f'<div class="dup-note">Corroborated across sources: {_esc(", ".join(opp.sources))}</div>'

    excerpt_html = (
        f'<div class="excerpt-box"><strong>Source Excerpt:</strong> {_esc(opp.source_excerpt)}</div>'
        if opp.source_excerpt
        else f'<div class="excerpt-box excerpt-warn"><strong>Verification Notice:</strong> {_esc(opp.evidence_reason)}</div>'
    )

    ics_btn = ""
    if opp.deadline_status in {"closing_today", "urgent", "upcoming"} and len(opp.deadline) == 10:
        ics_btn = (
            f'<button type="button" class="btn btn-sec export-ics-btn" '
            f'data-title="{_esc(opp.title)}" data-org="{_esc(opp.organizer)}" '
            f'data-date="{_esc(opp.deadline)}" data-url="{_esc(opp.url)}" '
            f'data-en="Export .ics" data-ar="تصدير .ics">Export .ics</button>'
        )

    syn_badge = '<span class="badge badge-syn">Synthetic</span>' if opp.is_synthetic else ""

    return f"""
    <article class="opp-card {'card-blocked' if opp.evidence_status == 'UNVERIFIED_BLOCKED' else ''}"
      data-id="{_esc(opp.id)}"
      data-track="{_esc(opp.track)}"
      data-evidence="{_esc(opp.evidence_status)}"
      data-prize="{_esc(pz_filter)}"
      data-deadline-status="{_esc(opp.deadline_status)}"
      data-fit="{opp.fit_score}"
      data-search="{_esc(search_blob)}">
      <div class="card-head">
        <div class="badge-row">
          <span class="badge badge-track">{_esc(opp.track.title())}</span>
          <span class="badge {ev_cls}">{_esc(ev_label)}</span>
          <span class="badge {pz_cls}">{_esc(pz_label)}</span>
          {syn_badge}
        </div>
        <div class="score-dl-row">
          <span class="score-pill {score_cls}" data-base-score="{opp.fit_score}" title="{_esc('; '.join(opp.score_breakdown))}">
            Fit: <span class="score-val">{opp.fit_score}</span>%
            <span class="override-tag" hidden>(Human Override)</span>
          </span>
          <span class="dl-pill {dl_cls}">{_esc(dl_label)}</span>
        </div>
      </div>

      <h3 class="card-title">{_esc(opp.title)}</h3>
      <div class="card-meta">
        <span>{_esc(opp.organizer)}</span> · <span>{_esc(opp.location)}</span> ·
        <span>Sources: {_esc(', '.join(opp.sources) or 'Unknown')}</span>
      </div>
      {merged_note}

      <div class="fineprint-box">
        <div class="fp-header">
          <span class="fp-title" data-en="Fine Print Check" data-ar="فحص الشروط الدقيقة">Fine Print Check</span>
          <span class="fp-status">{_esc(ev_label)}</span>
        </div>
        <div class="fp-grid">
          <div><span class="fp-k" data-en="Student Eligible:" data-ar="متاح للطلاب:">Student Eligible:</span> <strong>{_flag_label(opp.eligibility.undergrad_eligible)}</strong></div>
          <div><span class="fp-k" data-en="Team:" data-ar="الفريق:">Team:</span> <strong>{_esc(opp.eligibility.team_requirement)}</strong></div>
          <div><span class="fp-k" data-en="Stage:" data-ar="المرحلة:">Stage:</span> <strong>{_esc(opp.eligibility.stage_requirement)}</strong></div>
          <div><span class="fp-k" data-en="Company Required:" data-ar="يتطلب شركة:">Company Required:</span> <strong>{_flag_label(opp.eligibility.requires_company)}</strong></div>
          <div><span class="fp-k" data-en="Free Entry:" data-ar="مجاني:">Free Entry:</span> <strong>{_flag_label(opp.eligibility.is_free)}</strong></div>
          <div><span class="fp-k" data-en="Invite Only:" data-ar="بدعوة فقط:">Invite Only:</span> <strong>{'Yes' if opp.eligibility.invite_only else 'No'}</strong></div>
        </div>
        {excerpt_html}
      </div>

      <div class="da-box">
        <div class="da-title" data-en="Devil's Advocate — Why You Might Skip This" data-ar="رأي نقدي — لماذا قد تتجاهل هذه الفرصة">Devil's Advocate — Why You Might Skip This</div>
        <ul class="da-list">{da_items}</ul>
      </div>

      <details class="brief-box">
        <summary data-en="Deep Event Brief (5 Decisive Founder Questions)" data-ar="ملخص الحدث العميق (5 أسئلة حاسمة للمؤسسين)">Deep Event Brief (5 Decisive Founder Questions)</summary>
        <div class="brief-grid">
          <div><strong data-en="1. Organizer & Legitimacy:" data-ar="1. الجهة المنظمة والموثوقية:">1. Organizer & Legitimacy:</strong> {_esc(opp.brief.organizer_legitimacy)}</div>
          <div><strong data-en="2. Actual Offering (Cash vs. Non-Cash):" data-ar="2. العائد الفعلي (نقدي أم غير نقدي):">2. Actual Offering (Cash vs. Non-Cash):</strong> {_esc(opp.brief.actual_offering)}</div>
          <div><strong data-en="3. Format & Commitment:" data-ar="3. الصيغة والالتزام:">3. Format & Commitment:</strong> {_esc(opp.brief.format_commitment)}</div>
          <div><strong data-en="4. Recurrence & Scarcity:" data-ar="4. التكرار والندرة:">4. Recurrence & Scarcity:</strong> {_esc(opp.brief.recurrence_scarcity)}</div>
          <div><strong data-en="5. Effort vs. ROI:" data-ar="5. المجهود مقابل العائد:">5. Effort vs. ROI:</strong> {_esc(opp.brief.effort_vs_roi)}</div>
        </div>
      </details>

      <div class="why-line">
        <strong data-en="Relevance:" data-ar="سبب الملاءمة:">Relevance:</strong> {_esc(opp.why_it_fits)}
      </div>

      <div class="card-actions">
        <div class="action-links">
          <a class="btn btn-primary" href="{_esc(opp.url)}" target="_blank" rel="noopener noreferrer" data-en="Official Link ↗" data-ar="الرابط الرسمي ↗">Official Link ↗</a>
          {ics_btn}
        </div>
        <div class="decision-btns" role="group" aria-label="Human decision gate">
          <button type="button" class="trk-btn" data-action="saved" data-en="Save" data-ar="حفظ">Save</button>
          <button type="button" class="trk-btn" data-action="applied" data-en="Applied" data-ar="تم التقديم">Applied</button>
          <button type="button" class="trk-btn" data-action="dismissed" data-en="Dismiss" data-ar="تجاهل">Dismiss</button>
          <button type="button" class="trk-btn override-toggle-btn" data-en="Override Score" data-ar="تعديل التقييم">Override Score</button>
        </div>
      </div>

      <div class="human-inputs">
        <input type="text" class="note-input" data-note-id="{_esc(opp.id)}" placeholder="Quick founder note (saved in browser localStorage)..." />
        <div class="override-panel" hidden>
          <label>Score (0–100): <input type="number" class="override-score-input" min="0" max="100" value="{opp.fit_score}" /></label>
          <input type="text" class="override-reason-input" placeholder="Why are you overriding the AI/heuristic score?" />
          <button type="button" class="btn btn-sec save-override-btn" data-en="Apply Override" data-ar="تطبيق التعديل">Apply Override</button>
          <button type="button" class="btn btn-sec clear-override-btn" data-en="Reset" data-ar="إعادة ضبط">Reset</button>
        </div>
      </div>
    </article>"""


def render_html_report(report: PipelineReport) -> str:
    """Render a complete, self-contained HTML5 report with client-side HITL decision state."""
    bv = report.business_value
    fg = report.frugality
    cards_html = "\n".join(_render_card(opp) for opp in report.opportunities)
    filtered_rows = "".join(
        f"<tr><td>{_esc(f.title)}</td><td>{_esc(f.organizer)}</td><td>{_esc(f.reason)}</td></tr>"
        for f in report.filtered_out
    )

    tracks = sorted({opp.track for opp in report.opportunities})
    track_options = "".join(f'<option value="{_esc(t)}">{_esc(t.title())}</option>' for t in tracks)

    report_meta_json = json.dumps(
        {
            "profile_name": report.profile_name,
            "generated_at": report.generated_at,
            "provider": fg.provider,
            "model": fg.model,
        },
        ensure_ascii=False,
    )

    return f"""<!DOCTYPE html>
<html lang="en" dir="ltr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Opportunity Radar — {_esc(report.profile_name)}</title>
  <style>
    :root {{
      --bg: #f4f6f9;
      --surface: #ffffff;
      --border: #dde3ea;
      --text: #16202a;
      --muted: #526171;
      --primary: #1d4ed8;
      --primary-hover: #1e40af;
      --ok-bg: #ecfdf5;
      --ok-fg: #065f46;
      --warn-bg: #fffbeb;
      --warn-fg: #92400e;
      --bad-bg: #fef2f2;
      --bad-fg: #991b1b;
      --da-bg: #fff7ed;
      --da-border: #fdba74;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .container {{ max-width: 1120px; margin: 0 auto; padding: 20px 16px 64px; }}
    header.topbar {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px 20px;
      margin-bottom: 16px;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
    }}
    .brand h1 {{ margin: 0; font-size: 1.35rem; }}
    .brand .subtitle {{ color: var(--muted); font-size: 0.88rem; margin-top: 4px; }}
    .header-controls {{ display: flex; gap: 8px; flex-wrap: wrap; }}
    .btn, .trk-btn {{
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      border-radius: 8px;
      padding: 7px 12px;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 5px;
    }}
    .btn-primary {{ background: var(--primary); color: #fff; border-color: var(--primary); }}
    .btn-primary:hover {{ background: var(--primary-hover); }}
    .btn-sec:hover, .trk-btn:hover {{ background: #eef2f7; }}
    .trk-btn.active[data-action="saved"] {{ background: #fef3c7; border-color: #f59e0b; color: #92400e; }}
    .trk-btn.active[data-action="applied"] {{ background: var(--ok-bg); border-color: #10b981; color: var(--ok-fg); }}
    .trk-btn.active[data-action="dismissed"] {{ background: #e5e7eb; border-color: #9ca3af; color: #374151; }}

    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 10px;
      margin-bottom: 12px;
    }}
    .kpi-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px 14px;
    }}
    .kpi-val {{ font-size: 1.4rem; font-weight: 700; color: var(--primary); }}
    .kpi-lbl {{ font-size: 0.8rem; color: var(--muted); }}
    .kpi-sub {{ font-size: 0.74rem; color: var(--muted); margin-top: 2px; }}

    .frugality-bar {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 14px;
      margin-bottom: 16px;
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      font-size: 0.82rem;
      color: var(--muted);
    }}
    .frugality-bar strong {{ color: var(--text); }}

    .filter-bar {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px;
      margin-bottom: 18px;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(155px, 1fr));
      gap: 10px;
      align-items: center;
    }}
    .filter-bar select, .filter-bar input[type="search"] {{
      width: 100%;
      padding: 7px 10px;
      border: 1px solid var(--border);
      border-radius: 7px;
      font-size: 0.85rem;
      background: #fff;
    }}
    .filter-check {{ font-size: 0.84rem; display: flex; align-items: center; gap: 6px; }}

    .cards-list {{ display: flex; flex-direction: column; gap: 14px; }}
    .opp-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px 18px;
    }}
    .opp-card.card-blocked {{ border-left: 4px solid #dc2626; }}
    [dir="rtl"] .opp-card.card-blocked {{ border-left: 1px solid var(--border); border-right: 4px solid #dc2626; }}

    .card-head {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      margin-bottom: 8px;
    }}
    .badge-row, .score-dl-row {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .badge {{
      padding: 3px 8px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }}
    .badge-track {{ background: #e0e7ff; color: #1e3a8a; }}
    .badge-verified {{ background: var(--ok-bg); color: var(--ok-fg); }}
    .badge-conditional {{ background: var(--warn-bg); color: var(--warn-fg); }}
    .badge-blocked {{ background: var(--bad-bg); color: var(--bad-fg); }}
    .badge-cash {{ background: #dcfce7; color: #166534; }}
    .badge-credits {{ background: #e0f2fe; color: #075985; }}
    .badge-noncash, .badge-zero {{ background: #f3f4f6; color: #4b5563; }}
    .badge-syn {{ background: #f3e8ff; color: #6b21a8; }}

    .score-pill, .dl-pill {{
      padding: 3px 9px;
      border-radius: 8px;
      font-size: 0.78rem;
      font-weight: 700;
    }}
    .score-high {{ background: var(--ok-bg); color: var(--ok-fg); }}
    .score-mid {{ background: var(--warn-bg); color: var(--warn-fg); }}
    .score-low {{ background: var(--bad-bg); color: var(--bad-fg); }}
    .dl-urgent {{ background: var(--bad-bg); color: var(--bad-fg); }}
    .dl-ok {{ background: #eff6ff; color: #1e40af; }}
    .dl-rolling {{ background: #f3f4f6; color: #374151; }}
    .dl-blocked {{ background: var(--bad-bg); color: var(--bad-fg); }}

    .card-title {{ margin: 4px 0; font-size: 1.12rem; }}
    .card-meta {{ color: var(--muted); font-size: 0.84rem; margin-bottom: 8px; }}
    .dup-note {{
      font-size: 0.8rem;
      color: #1e40af;
      background: #eff6ff;
      padding: 5px 9px;
      border-radius: 6px;
      margin-bottom: 8px;
    }}

    .fineprint-box {{
      border: 1px solid var(--border);
      background: #f8fafc;
      border-radius: 8px;
      padding: 10px 12px;
      margin-bottom: 10px;
      font-size: 0.84rem;
    }}
    .fp-header {{ display: flex; justify-content: space-between; font-weight: 700; margin-bottom: 6px; }}
    .fp-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 6px 12px;
      margin-bottom: 8px;
    }}
    .fp-k {{ color: var(--muted); }}
    .excerpt-box {{
      background: #ffffff;
      border: 1px dashed var(--border);
      border-radius: 6px;
      padding: 7px 9px;
      font-size: 0.8rem;
      color: var(--muted);
    }}
    .excerpt-warn {{ border-color: #fca5a5; background: #fef2f2; color: var(--bad-fg); }}

    .da-box {{
      background: var(--da-bg);
      border: 1px solid var(--da-border);
      border-radius: 8px;
      padding: 9px 12px;
      margin-bottom: 10px;
      font-size: 0.84rem;
    }}
    .da-title {{ font-weight: 700; color: #9a3412; margin-bottom: 4px; }}
    .da-list {{ margin: 0; padding-inline-start: 18px; color: #7c2d12; }}

    details.brief-box {{
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 12px;
      margin-bottom: 10px;
      font-size: 0.84rem;
    }}
    details.brief-box summary {{ cursor: pointer; font-weight: 700; }}
    .brief-grid {{ display: flex; flex-direction: column; gap: 6px; margin-top: 8px; }}
    .why-line {{ font-size: 0.85rem; margin-bottom: 10px; color: var(--muted); }}

    .card-actions {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      margin-bottom: 8px;
    }}
    .action-links, .decision-btns {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    .human-inputs {{ display: flex; flex-direction: column; gap: 6px; }}
    .note-input {{
      width: 100%;
      padding: 7px 10px;
      border: 1px solid var(--border);
      border-radius: 7px;
      font-size: 0.83rem;
    }}
    .override-panel {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      background: #f8fafc;
      border: 1px solid var(--border);
      padding: 8px;
      border-radius: 7px;
      font-size: 0.83rem;
    }}
    .override-panel[hidden] {{ display: none; }}
    .override-score-input {{ width: 70px; padding: 5px; border: 1px solid var(--border); border-radius: 6px; }}
    .override-reason-input {{ flex: 1; min-width: 200px; padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; }}

    details.filtered-section {{
      margin-top: 24px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px 14px;
      font-size: 0.85rem;
    }}
    table.audit-tbl {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
    table.audit-tbl th, table.audit-tbl td {{ text-align: start; padding: 6px 8px; border-bottom: 1px solid var(--border); }}
    .empty-msg {{ text-align: center; padding: 32px; color: var(--muted); background: var(--surface); border-radius: 10px; border: 1px solid var(--border); }}
  </style>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <div class="brand">
        <h1 data-en="Opportunity Radar — Founder Decision Report" data-ar="رادار الفرص — تقرير قرارات المؤسسين">Opportunity Radar — Founder Decision Report</h1>
        <div class="subtitle">
          <span data-en="Profile:" data-ar="الملف:">Profile:</span> <strong>{_esc(report.profile_name)}</strong> ·
          <span data-en="Generated:" data-ar="تاريخ التوليد:">Generated:</span> {_esc(report.generated_at)} ({_esc(report.timezone)})
          {' · <strong>OFFLINE DEMO MODE (Synthetic Data)</strong>' if report.demo_mode else ''}
        </div>
      </div>
      <div class="header-controls">
        <button type="button" id="lang-toggle" class="btn btn-sec">EN / AR</button>
        <button type="button" id="export-decisions-btn" class="btn btn-primary" data-en="Export decisions.json" data-ar="تصدير decisions.json">Export decisions.json</button>
      </div>
    </header>

    <section class="kpi-grid" aria-label="Business value metrics">
      <div class="kpi-card">
        <div class="kpi-val">{bv.raw_scanned}</div>
        <div class="kpi-lbl" data-en="Raw Items Scanned" data-ar="إجمالي العناصر المفحوصة">Raw Items Scanned</div>
        <div class="kpi-sub">−{bv.duplicates_collapsed} dupes −{bv.expired_or_excluded_filtered} filtered = {bv.actionable_cards} surfaced</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-val">{bv.duplicates_collapsed}</div>
        <div class="kpi-lbl" data-en="Duplicates Collapsed" data-ar="التكرارات المدمجة">Duplicates Collapsed</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-val">{bv.expired_or_excluded_filtered}</div>
        <div class="kpi-lbl" data-en="Expired / Excluded Filtered" data-ar="المنتهية أو المستبعدة">Expired / Excluded Filtered</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-val">{bv.actionable_cards}</div>
        <div class="kpi-lbl" data-en="Actionable Cards Surfaced" data-ar="البطاقات المعروضة للمراجعة">Actionable Cards Surfaced</div>
        <div class="kpi-sub">{bv.ready_or_conditional_cards} ready/conditional + {bv.unverified_blocked_flagged} UNVERIFIED_BLOCKED</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-val">~{bv.estimated_minutes_saved:g} min ({bv.time_saved_pct:g}%)</div>
        <div class="kpi-lbl" data-en="Est. Net Time Saved (Assumed)" data-ar="الوقت التقديري الموفّر (افتراضي)">Est. Net Time Saved (Assumed)</div>
        <div class="kpi-sub" title="{_esc(bv.formula_description)}">Before {bv.manual_baseline_minutes:g}m → After {bv.agent_assisted_human_minutes:g}m (100-item week: ~{bv.scaled_100_saved_minutes:g}m saved)</div>
      </div>
    </section>

    <section class="frugality-bar" aria-label="Frugality telemetry">
      <span><strong>Provider:</strong> {_esc(fg.provider)} ({_esc(fg.model)})</span>
      <span><strong>Runtime Cost:</strong> ${fg.estimated_cost_usd:.2f}</span>
      <span><strong>Deterministic Steps:</strong> {fg.deterministic_steps}</span>
      <span><strong>LLM Calls Attempted / Succeeded:</strong> {fg.llm_calls_attempted} / {fg.llm_calls_succeeded}</span>
      <span><strong>LLM Calls Skipped Deterministically:</strong> {fg.llm_calls_skipped_by_determinism}</span>
      <span><strong>Schema Retries:</strong> {fg.schema_validation_retries}</span>
      <span><strong>Latency:</strong> {fg.latency_ms} ms</span>
    </section>

    <details class="filtered-section" style="margin-top:0; margin-bottom:16px;">
      <summary><strong data-en="Before vs. After Time-Saved Formula & Projected Live Ollama Token Budget (Assumptions)" data-ar="معادلة توفير الوقت والميزانية التقديرية لنموذج Ollama المحلي">Before vs. After Time-Saved Formula & Projected Live Ollama Token Budget (Assumptions)</strong></summary>
      <table class="audit-tbl">
        <thead>
          <tr><th>Metric / Scenario</th><th>Manual Baseline (Before)</th><th>Agent + Human Checkpoint (After)</th><th>Net Saved (Assumed)</th></tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>Current Batch ({bv.raw_scanned} raw listings)</strong><br><span style="color:var(--muted);font-size:0.78rem;">Assumes {bv.review_minutes_per_listing_assumption:g}m manual/listing vs. {bv.human_checkpoint_minutes_per_ready_card_assumption:g}m/ready card + {bv.human_manual_minutes_per_blocked_card_assumption:g}m/blocked card</span></td>
            <td>{bv.manual_baseline_minutes:g} min</td>
            <td>{bv.agent_assisted_human_minutes:g} min ({bv.ready_or_conditional_cards} ready + {bv.unverified_blocked_flagged} blocked)</td>
            <td><strong>{bv.estimated_minutes_saved:g} min ({bv.time_saved_pct:g}%)</strong></td>
          </tr>
          <tr>
            <td><strong>Illustrative Scaled Week (100 raw listings)</strong><br><span style="color:var(--muted);font-size:0.78rem;">Projected using current batch pass-through ratios</span></td>
            <td>{bv.scaled_100_manual_minutes:g} min</td>
            <td>{bv.scaled_100_assisted_minutes:g} min</td>
            <td><strong>{bv.scaled_100_saved_minutes:g} min (~{bv.scaled_100_saved_minutes / 60:.1f} hrs/wk)</strong></td>
          </tr>
        </tbody>
      </table>
      <div style="margin-top:8px; font-size:0.8rem; color:var(--muted);">
        <strong>Projected Live Ollama Budget (if run with <code>--provider ollama</code>):</strong>
        {fg.projected_live_budget.eligible_items_for_llm} of {bv.raw_scanned} items invoke the LLM ({fg.projected_live_budget.skipped_items_by_determinism} skipped deterministically)
        → ~{fg.projected_live_budget.projected_prompt_tokens:,} prompt + ~{fg.projected_live_budget.projected_completion_tokens:,} completion tokens
        @ ${fg.projected_live_budget.projected_cost_usd:.2f} local runtime cost.
      </div>
    </details>

    <section class="filter-bar" aria-label="Filters">
      <select id="f-track" aria-label="Filter by track">
        <option value="all">All Tracks</option>
        {track_options}
      </select>
      <select id="f-evidence" aria-label="Filter by evidence status">
        <option value="all">All Statuses</option>
        <option value="Verified">Verified</option>
        <option value="Conditional">Conditional</option>
        <option value="UNVERIFIED_BLOCKED">Blocked (Manual Check)</option>
      </select>
      <select id="f-prize" aria-label="Filter by cash vs non-cash">
        <option value="all">Cash & Non-Cash</option>
        <option value="cash">Cash Prize Only</option>
        <option value="non_cash">Credits / Non-Cash</option>
        <option value="zero">$0 / Unverified</option>
      </select>
      <select id="f-deadline" aria-label="Filter by deadline window">
        <option value="all">All Deadlines</option>
        <option value="urgent_window">Closing Soon (<=7d)</option>
        <option value="upcoming">Upcoming (>7d)</option>
        <option value="rolling">Rolling</option>
        <option value="unverified">Unverified</option>
      </select>
      <input type="search" id="f-search" placeholder="Search title, organizer, prize..." />
      <label class="filter-check">
        <input type="checkbox" id="f-hide-dismissed" checked />
        <span data-en="Hide Dismissed" data-ar="إخفاء المتجاهل">Hide Dismissed</span>
      </label>
    </section>

    <main id="cards-container" class="cards-list">
      {cards_html}
    </main>
    <div id="empty-state" class="empty-msg" hidden>No opportunities match the active filters.</div>

    <details class="filtered-section">
      <summary><span data-en="Filtered Out Audit Log" data-ar="سجل العناصر المستبعدة">Filtered Out Audit Log</span> ({len(report.filtered_out)})</summary>
      <table class="audit-tbl">
        <thead><tr><th>Title</th><th>Organizer</th><th>Deterministic Reason</th></tr></thead>
        <tbody>{filtered_rows or '<tr><td colspan="3">None</td></tr>'}</tbody>
      </table>
    </details>
  </div>

  <script>
    (function () {{
      const STORAGE_KEY = "opportunity_radar_decisions_v1";
      const REPORT_META = {report_meta_json};
      let currentLang = "en";

      function loadState() {{
        try {{
          return JSON.parse(localStorage.getItem(STORAGE_KEY) || "{{}}");
        }} catch (e) {{
          return {{}};
        }}
      }}
      function saveState(state) {{
        try {{
          localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
        }} catch (e) {{}}
      }}

      const state = loadState();
      const cards = Array.from(document.querySelectorAll(".opp-card"));

      function applyCardState(card) {{
        const id = card.dataset.id;
        const entry = state[id] || {{}};
        card.dataset.userStatus = entry.status || "none";
        card.querySelectorAll(".trk-btn[data-action]").forEach((btn) => {{
          btn.classList.toggle("active", btn.dataset.action === entry.status);
        }});
        const noteInput = card.querySelector(".note-input");
        if (noteInput && typeof entry.note === "string") {{
          noteInput.value = entry.note;
        }}
        const scorePill = card.querySelector(".score-pill");
        const scoreVal = card.querySelector(".score-val");
        const ovTag = card.querySelector(".override-tag");
        const baseScore = Number(scorePill.dataset.baseScore);
        if (typeof entry.override_score === "number") {{
          scoreVal.textContent = String(entry.override_score);
          ovTag.hidden = false;
          ovTag.title = entry.override_reason || "Human override";
        }} else {{
          scoreVal.textContent = String(baseScore);
          ovTag.hidden = true;
        }}
      }}

      function applyFilters() {{
        const trk = document.getElementById("f-track").value;
        const ev = document.getElementById("f-evidence").value;
        const pz = document.getElementById("f-prize").value;
        const dl = document.getElementById("f-deadline").value;
        const q = document.getElementById("f-search").value.trim().toLowerCase();
        const hideDis = document.getElementById("f-hide-dismissed").checked;

        let visible = 0;
        cards.forEach((card) => {{
          let ok = true;
          if (trk !== "all" && card.dataset.track !== trk) ok = false;
          if (ev !== "all" && card.dataset.evidence !== ev) ok = false;
          if (pz !== "all" && card.dataset.prize !== pz) ok = false;
          if (dl !== "all") {{
            const dst = card.dataset.deadlineStatus;
            if (dl === "urgent_window" && dst !== "closing_today" && dst !== "urgent") ok = false;
            else if (dl !== "urgent_window" && dst !== dl) ok = false;
          }}
          if (hideDis && card.dataset.userStatus === "dismissed") ok = false;
          if (q && !(card.dataset.search || "").includes(q)) ok = false;
          card.hidden = !ok;
          if (ok) visible += 1;
        }});
        document.getElementById("empty-state").hidden = visible > 0;
      }}

      cards.forEach((card) => {{
        const id = card.dataset.id;
        applyCardState(card);

        card.querySelectorAll(".trk-btn[data-action]").forEach((btn) => {{
          btn.addEventListener("click", () => {{
            const action = btn.dataset.action;
            state[id] = state[id] || {{}};
            state[id].status = state[id].status === action ? "none" : action;
            state[id].updated_at = new Date().toISOString();
            saveState(state);
            applyCardState(card);
            applyFilters();
          }});
        }});

        const noteInput = card.querySelector(".note-input");
        noteInput.addEventListener("change", () => {{
          state[id] = state[id] || {{}};
          state[id].note = noteInput.value;
          state[id].updated_at = new Date().toISOString();
          saveState(state);
        }});

        const ovToggle = card.querySelector(".override-toggle-btn");
        const ovPanel = card.querySelector(".override-panel");
        ovToggle.addEventListener("click", () => {{
          ovPanel.hidden = !ovPanel.hidden;
        }});

        card.querySelector(".save-override-btn").addEventListener("click", () => {{
          const val = Number(card.querySelector(".override-score-input").value);
          const reason = card.querySelector(".override-reason-input").value.trim();
          if (Number.isNaN(val) || val < 0 || val > 100) return;
          state[id] = state[id] || {{}};
          state[id].override_score = Math.round(val);
          state[id].override_reason = reason || "Manual founder judgment override";
          state[id].updated_at = new Date().toISOString();
          saveState(state);
          applyCardState(card);
          ovPanel.hidden = true;
        }});

        card.querySelector(".clear-override-btn").addEventListener("click", () => {{
          if (state[id]) {{
            delete state[id].override_score;
            delete state[id].override_reason;
            saveState(state);
          }}
          applyCardState(card);
          ovPanel.hidden = true;
        }});

        const icsBtn = card.querySelector(".export-ics-btn");
        if (icsBtn) {{
          icsBtn.addEventListener("click", () => {{
            const dt = (icsBtn.dataset.date || "").replace(/-/g, "");
            if (dt.length !== 8) return;
            const title = icsBtn.dataset.title || "Opportunity Deadline";
            const org = icsBtn.dataset.org || "";
            const url = icsBtn.dataset.url || "";
            const ics = [
              "BEGIN:VCALENDAR",
              "VERSION:2.0",
              "PRODID:-//OpportunityRadar//HETIC2026//EN",
              "BEGIN:VEVENT",
              "UID:" + id + "@opportunity-radar",
              "DTSTART;VALUE=DATE:" + dt,
              "SUMMARY:[Deadline] " + title,
              "DESCRIPTION:Organizer: " + org + "\\nURL: " + url,
              "END:VEVENT",
              "END:VCALENDAR"
            ].join("\\r\\n");
            const blob = new Blob([ics], {{ type: "text/calendar;charset=utf-8" }});
            const a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = "deadline-" + id + ".ics";
            a.click();
          }});
        }}
      }});

      ["f-track", "f-evidence", "f-prize", "f-deadline", "f-hide-dismissed"].forEach((fid) => {{
        document.getElementById(fid).addEventListener("change", applyFilters);
      }});
      document.getElementById("f-search").addEventListener("input", applyFilters);

      document.getElementById("export-decisions-btn").addEventListener("click", () => {{
        const payload = {{
          exported_at: new Date().toISOString(),
          report_meta: REPORT_META,
          decisions: state,
        }};
        const blob = new Blob([JSON.stringify(payload, null, 2)], {{ type: "application/json" }});
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "decisions.json";
        a.click();
      }});

      document.getElementById("lang-toggle").addEventListener("click", () => {{
        currentLang = currentLang === "en" ? "ar" : "en";
        document.documentElement.lang = currentLang;
        document.documentElement.dir = currentLang === "ar" ? "rtl" : "ltr";
        document.querySelectorAll("[data-en][data-ar]").forEach((el) => {{
          el.textContent = el.getAttribute("data-" + currentLang);
        }});
      }});

      // Optional URL query-param presets for deep-linking (e.g. ?evidence=UNVERIFIED_BLOCKED&open_brief=1)
      const params = new URLSearchParams(window.location.search);
      if (params.get("track")) document.getElementById("f-track").value = params.get("track");
      if (params.get("evidence")) document.getElementById("f-evidence").value = params.get("evidence");
      if (params.get("prize")) document.getElementById("f-prize").value = params.get("prize");
      if (params.get("deadline")) document.getElementById("f-deadline").value = params.get("deadline");
      if (params.get("search")) document.getElementById("f-search").value = params.get("search");

      applyFilters();

      const onlyParam = params.get("only");
      if (onlyParam) {{
        const terms = onlyParam.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
        let vis = 0;
        cards.forEach((card) => {{
          const blob = card.dataset.search || "";
          const match = terms.some((t) => blob.includes(t));
          card.hidden = !match;
          if (match) vis += 1;
        }});
        document.getElementById("empty-state").hidden = vis > 0;
      }}
      if (params.get("open_brief") === "1") {{
        cards.filter((c) => !c.hidden).slice(0, 1).forEach((c) => {{
          const det = c.querySelector("details.brief-box");
          if (det) det.open = true;
        }});
      }}
      if (params.get("open_override") === "1") {{
        cards.filter((c) => !c.hidden).slice(0, 1).forEach((c) => {{
          const ov = c.querySelector(".override-panel");
          if (ov) ov.hidden = false;
        }});
      }}
    }})();
  </script>
</body>
</html>
"""
