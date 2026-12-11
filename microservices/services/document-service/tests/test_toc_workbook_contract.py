import io
import openpyxl
import pytest
from app.routes.excel import _toc_to_excel


@pytest.mark.parametrize('mode', ['template', 'ai'])
def test_export_preserves_scope_dates_and_template_format(mode):
    toc = {'generation_mode': mode, 'days': [{
        'day': 1, 'date': '2026-11-02', 'timing': '7:30 PM - 11:30 PM IST',
        'focus_area': 'DevOps CI/CD', 'subtopics': ['Git branching', 'Pipeline gates'],
        'lab': 'Build and validate a CI pipeline',
        'learning_objectives': ['Demonstrate successful deployment'],
    }]}
    wb = openpyxl.load_workbook(io.BytesIO(_toc_to_excel(toc)))
    sheet = wb['ToC Template'] if 'ToC Template' in wb.sheetnames else wb.active
    values = [cell.value for cell in sheet[2]]
    assert 'DevOps CI/CD' in values
    assert 'Git branching\nPipeline gates' in values
    assert '7:30 PM - 11:30 PM IST' in values
    assert sheet.cell(2, 2).value.year == 2026
    assert all(sheet.cell(2, col).alignment.wrap_text for col in range(1, 9))
    assert sheet.freeze_panes == 'A2'


def test_confirmed_batch_export_uses_the_client_reference_workbook_structure():
    toc = {
        'excel_layout': 'confirmed_batch',
        'title': 'DevOps Confirmed Training',
        'duration_days': 1,
        'hours_per_day': 6,
        'level': 'Intermediate',
        'mode': 'Online',
        'days': [{
            'day': 1,
            'focus_area': 'CI/CD foundations',
            'subtopics': ['Pipeline design', 'Build validation'],
            'tools': ['GitHub Actions'],
            'lab': 'Build a CI pipeline',
            'learning_objectives': ['Deploy a validated application'],
        }],
    }
    workbook = openpyxl.load_workbook(io.BytesIO(_toc_to_excel(toc)))
    assert workbook.sheetnames == [
        'Contents', 'Course Overview', 'Course Outline', 'Module Outcomes',
        'Topic Breakdown', 'Labs & Deliverables', 'Day-wise Schedule',
        'Assessment', 'Lab Environment', 'Trainer & Support',
    ]
    outline = workbook['Course Outline']
    assert [outline.cell(4, col).value for col in range(1, 8)] == [
        'Module No.', 'Module Name', 'Day', 'Duration (hrs)',
        'Topics Covered', 'Lab Reference', 'Participant Output',
    ]
    assert outline['B5'].value == 'CI/CD foundations'
    assert outline['E5'].value == 'Pipeline design\nBuild validation'
    assert outline['A4'].fill.fgColor.rgb == 'FF5B21B6'
    assert workbook['Contents']['B5'].hyperlink.target == "#'Course Overview'!A1"
