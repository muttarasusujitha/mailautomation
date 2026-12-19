"""Confirmed-batch ToC workbook using the supplied client workbook structure."""

import io


PURPLE = "FF5B21B6"
LIGHT_PURPLE = "FFF3EEFF"
DARK_PURPLE = "FF2E1065"
BODY = "FF1F2937"
MUTED = "FF6B7280"
WHITE = "FFFFFFFF"


def _text(value):
    if isinstance(value, dict):
        return str(value.get("topic") or value.get("title") or value.get("name") or "").strip()
    if isinstance(value, (list, tuple, set)):
        return "\n".join(text for item in value if (text := _text(item)))
    return str(value or "").strip()


def _items(value):
    if isinstance(value, (list, tuple)):
        return [text for item in value if (text := _text(item))]
    text = _text(value)
    return [text] if text else []


def render_confirmed_batch_toc(toc):
    """Render the shared ten-sheet client ToC without copying sample content."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins

    topic_only = bool(toc.get("topic_only"))
    proposal_batch = topic_only or toc.get("excel_layout") == "proposal_batch"
    days = (toc.get("proposal_modules") or toc.get("topics") or []) if topic_only else (toc.get("days") or [])
    if topic_only:
        days = [item if isinstance(item, dict) else {"topic": item} for item in days]
    title = _text(toc.get("title") or toc.get("domain") or "Training Programme")
    duration = None if topic_only else int(toc.get("duration_days") or len(days) or 0)
    hours = "To be confirmed" if topic_only or (proposal_batch and not toc.get("hours_per_day_confirmed")) else (toc.get("hours_per_day") or "To be confirmed")
    mode = _text(toc.get("mode") or "To be confirmed")
    audience = _text(toc.get("audience_level") or toc.get("level") or "To be confirmed")
    tools = list(dict.fromkeys(
        tool for day in days for tool in _items(day.get("tools"))
    ))

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="FFD9D1E8")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill("solid", fgColor=PURPLE)
    stripe_fill = PatternFill("solid", fgColor=LIGHT_PURPLE)
    title_font = Font(name="Calibri", size=16, bold=True, color=PURPLE)
    section_font = Font(name="Calibri", size=12, bold=True, color=DARK_PURPLE)
    header_font = Font(name="Calibri", size=11, bold=True, color=WHITE)
    body_font = Font(name="Calibri", size=10, color=BODY)
    muted_font = Font(name="Calibri", size=10, italic=True, color=MUTED)

    def add_sheet(name, headers, rows, widths):
        ws = wb.create_sheet(name)
        last_col = get_column_letter(len(headers))
        ws.merge_cells(f"A1:{last_col}1")
        ws["A1"] = title
        ws["A1"].font = title_font
        ws["A1"].alignment = Alignment(vertical="center", wrap_text=True)
        ws.row_dimensions[1].height = 28
        ws.merge_cells(f"A2:{last_col}2")
        ws["A2"] = name
        ws["A2"].font = section_font
        ws["A2"].alignment = Alignment(vertical="center")
        ws.row_dimensions[2].height = 22
        for col, header in enumerate(headers, 1):
            cell = ws.cell(4, col, header)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border
        ws.row_dimensions[4].height = 30
        for row_num, values in enumerate(rows, 5):
            for col, value in enumerate(values, 1):
                if isinstance(value, (list, tuple, set, dict)):
                    value = _text(value)
                cell = ws.cell(row_num, col, value if value not in (None, "") else "To be confirmed")
                cell.font = body_font if str(cell.value) != "To be confirmed" else muted_font
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = border
                if row_num % 2:
                    cell.fill = stripe_fill
            ws.row_dimensions[row_num].height = 42
        for col, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(col)].width = width
        ws.freeze_panes = "A5"
        ws.auto_filter.ref = f"A4:{last_col}{max(4, ws.max_row)}"
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_margins = PageMargins(left=0.25, right=0.25, top=0.5, bottom=0.5, header=0.2, footer=0.2)
        ws.print_title_rows = "1:4"
        return ws

    sheet_names = [
        "Course Overview", "Course Outline", "Module Outcomes", "Topic Breakdown",
        "Labs & Deliverables", "Day-wise Schedule", "Assessment", "Lab Environment",
        "Trainer & Support",
    ]
    contents = add_sheet("Contents", ["#", "Sheet"], [[i, name] for i, name in enumerate(sheet_names, 1)], [8, 42])
    for row_num, name in enumerate(sheet_names, 5):
        contents.cell(row_num, 2).hyperlink = f"#'{name}'!A1"
        contents.cell(row_num, 2).font = Font(name="Calibri", size=10, color=PURPLE, underline="single")

    overview = [
        ["Course Name", title],
        ["Duration (hours)", f"{hours} hours/day × {duration} days" if duration else "To be confirmed"],
        ["Number of Days", duration or "To be confirmed"],
        ["Level", _text(toc.get("level") or "To be confirmed")],
        ["Audience", audience],
        ["Prerequisites", _text(toc.get("prerequisites") or "To be confirmed")],
        ["Delivery Mode", mode],
        ["Training Dates", _text(toc.get("training_dates") or "To be confirmed")],
        ["Tools Required", tools or "To be confirmed"],
        ["Certificate", _text(toc.get("certificate") or "Certificate of completion")],
        ["Curriculum Source", "; ".join(toc.get("curriculum_sources") or []) or "No curriculum record found; client scope only"],
    ]
    if proposal_batch:
        overview.append(["Plan Status", "Proposal scope; module allocation, dates, and session timings require client confirmation."])
    objectives = list(dict.fromkeys(
        objective for day in days for objective in _items(day.get("learning_objectives"))
    ))
    overview.extend([["Learning Objective", item] for item in objectives] or [["Learning Objective", "To be confirmed"]])
    add_sheet("Course Overview", ["Course Detail", "Value"], overview, [27, 82])

    outline_rows, outcome_rows, topic_rows, lab_rows, schedule_rows, assessment_rows = [], [], [], [], [], []
    for index, day in enumerate(days, 1):
        day_no = (day.get("day") or "To be confirmed") if topic_only else (day.get("day") or index)
        module = _text(day.get("focus_area") or day.get("category") or day.get("title") or f"Day {day_no}")
        topics = _items(day.get("subtopics"))
        if not topics:
            topics = _items(day.get("topics"))
        if not topics:
            topics = [module]
        lab = _text(day.get("lab") or day.get("lab_task") or day.get("practical_hands_on"))
        outcomes = _items(day.get("learning_objectives") or day.get("outcomes"))
        output = _text(day.get("deliverable") or day.get("participant_output") or lab or (outcomes[0] if outcomes else ""))
        outline_rows.append([index, module, day_no, hours, "\n".join(topics), f"Lab {index}" if lab else "To be confirmed", output])
        for outcome in outcomes or ["To be confirmed"]:
            outcome_rows.append([index, outcome, _text(day.get("assessment") or f"Lab {index} review")])
        topic_rows.append([
            index, module, "\n".join(topics), day.get("minutes") or "To be confirmed", mode,
            _text(day.get("failure_scenario") or day.get("scenario") or "To be confirmed"),
            _text(day.get("best_practice") or "To be confirmed"),
        ])
        lab_rows.append([
            f"Lab {index}", _text(day.get("lab_title") or f"{module} Lab"), index,
            _text(day.get("scenario") or "To be confirmed"), lab or "To be confirmed",
            _text(day.get("deliverable") or day.get("participant_output") or lab),
            _text(day.get("success_measure") or "To be confirmed"),
        ])
        if not topic_only:
            for session_name, session_key in (("Theory", "morning_session"), ("Practical", "afternoon_session")):
                session = day.get(session_key) or {}
                session_topics = _items(session.get("topics")) if isinstance(session, dict) else []
                session_title = _text(session.get("title")) if isinstance(session, dict) else ""
                schedule_rows.append([
                    day_no,
                    "To be confirmed" if proposal_batch else (_text(session.get("start") or session.get("start_time") or "To be confirmed") if isinstance(session, dict) else "To be confirmed"),
                    "To be confirmed" if proposal_batch else (_text(session.get("end") or session.get("end_time") or "To be confirmed") if isinstance(session, dict) else "To be confirmed"),
                    index, module if not session_title else session_title,
                    "\n".join(session_topics) or session_name,
                ])
        assessment_rows.append([
            f"{('Proposed' if topic_only else 'Day ' + str(day_no))} learning outcomes", "To be confirmed", "To be confirmed", index,
            "; ".join(outcomes) or "To be confirmed",
        ])

    if topic_only:
        schedule_rows.append([
            "To be confirmed", "To be confirmed", "To be confirmed", "To be confirmed",
            "Schedule pending client confirmation", "Confirm delivery dates, daily timing, and module allocation after the scope is approved.",
        ])

    add_sheet("Course Outline", ["Module No.", "Module Name", "Day", "Duration (hrs)", "Topics Covered", "Lab Reference", "Participant Output"], outline_rows, [11, 30, 8, 15, 60, 14, 40])
    add_sheet("Module Outcomes", ["Module No.", "Outcome", "Assessed By"], outcome_rows, [12, 82, 72])
    add_sheet("Topic Breakdown", ["Module No.", "Topic", "Sub-topics", "Minutes", "Mode", "Failure Scenario", "Best Practice"], topic_rows, [12, 30, 52, 12, 16, 48, 48])
    add_sheet("Labs & Deliverables", ["Lab No.", "Lab Name", "Module No.", "Scenario", "Tasks Participants Do", "Deliverable", "Success Measure"], lab_rows, [12, 32, 12, 40, 54, 46, 42])
    add_sheet("Day-wise Schedule", ["Day", "Start", "End", "Module No.", "Module Name", "Session Type"], schedule_rows, [8, 13, 13, 12, 48, 42])
    add_sheet("Assessment", ["Assessment Item", "Weight %", "Pass Mark", "Modules Covered", "Evidence"], assessment_rows, [34, 14, 15, 18, 82])
    add_sheet("Lab Environment", ["Tool", "Version", "Account or Access", "Setup Owner", "Cost per Participant"], [[tool, "To be confirmed", "To be confirmed", "To be confirmed", "To be confirmed"] for tool in tools] or [["To be confirmed"] * 5], [28, 24, 40, 30, 40])
    add_sheet("Trainer & Support", ["Trainer Profile", "Batch Size", "Post-training Support"], [[_text(toc.get("trainer_name") or "Shared separately in the trainer profile"), toc.get("participant_count") or "To be confirmed", _text(toc.get("post_training_support") or "To be confirmed with the client")]], [48, 18, 48])

    wb.active = 0
    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()
