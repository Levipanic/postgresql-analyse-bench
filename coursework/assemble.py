"""Assemble the established chapter template and the actual evidence into coursework files."""

import argparse
import json
import re
import shutil
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt
from pptx import Presentation

from . import diagrams, evidence, slides


SOURCE = Path(__file__).resolve().parent
TITLE = "Реализация модуля прогнозирования нагрузки на PostgreSQL на основе временных рядов и алгоритмов машинного обучения"
GROUP = re.compile(r"\b[А-ЯЁA-Z]{2,10}-\d{2}-\d{2}\b")
AUTHOR = re.compile(r"[А-ЯЁ][а-яё-]+\s+[А-ЯЁ][а-яё-]+\s+[А-ЯЁ][а-яё-]+")
FIGURE = re.compile(r"!\[(.+)]\(([^)]+)\)")
REFERENCES = (
    "14. FastAPI. Документация [Электронный ресурс]. — URL: https://fastapi.tiangolo.com/ (дата обращения: 07.12.2026).",
    "15. Docker Inc. Docker Compose. Документация [Электронный ресурс]. — URL: https://docs.docker.com/compose/ "
    "(дата обращения: 07.12.2026).",
    "16. Microsoft. Подсистема Windows для Linux [Электронный ресурс]. — URL: "
    "https://learn.microsoft.com/windows/wsl/ (дата обращения: 07.12.2026).",
)


def title_details(path):
    initial = Presentation(path)
    strings = [line.strip() for shape in initial.slides[0].shapes if shape.has_text_frame for line in shape.text.splitlines()]
    authors = [line for line in strings if AUTHOR.fullmatch(line)]
    group = next((match[0] for line in strings if (match := GROUP.search(line))), None)
    if not authors or group is None:
        raise ValueError(f"Authors or group are missing from {path}")
    return {"authors": authors, "group": group}


def plain(paragraph, value):
    paragraph.add_run(value)
    return paragraph


def cover_page(doc, details):
    contents = next(paragraph for paragraph in doc.paragraphs if paragraph.text.strip() == "СОДЕРЖАНИЕ")
    contents.paragraph_format.page_break_before = True
    lines = [
        ("Министерство науки и высшего образования Российской Федерации", 12, 6, False),
        ("Федеральное государственное бюджетное образовательное учреждение высшего образования", 12, 6, False),
        ("«МИРЭА — Российский технологический университет»", 14, 12, True),
        ("Институт кибербезопасности и цифровых технологий", 13, 6, False),
        ("Кафедра КБ-3 «Разработка программных решений и системное программирование»", 12, 55, False),
        ("КУРСОВАЯ РАБОТА", 17, 10, True),
        ("по дисциплине «Технологии и инструменты систем управления данными»", 13, 12, False),
        (TITLE, 16, 62, True),
        (f"Выполнили студенты группы {details['group']}:", 13, 10, False),
        *((author, 13, 6, False) for author in details["authors"]),
        ("Руководитель: ____________________________", 13, 0, False),
        ("Москва, 2026", 13, 0, False),
    ]
    for index, (line, size, after, bold) in enumerate(lines):
        p = contents.insert_paragraph_before()
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if 8 <= index < len(lines) - 1 else WD_ALIGN_PARAGRAPH.CENTER
        settings = p.paragraph_format
        settings.first_line_indent = Cm(0)
        settings.line_spacing = 1.15
        settings.space_after = Pt(after)
        if index == len(lines) - 1:
            settings.space_before = Pt(70)
        run = p.add_run(line)
        run.font.name = "Times New Roman"
        run.font.size = Pt(size)
        run.bold = bold
    section = doc.sections[0]
    section.different_first_page_header_footer = True
    for paragraph in section.first_page_footer.paragraphs:
        paragraph.clear()
    doc.core_properties.title = TITLE
    doc.core_properties.author = "; ".join(details["authors"])


def add_table(doc, anchor, data):
    contents = [
        [cell.strip() for cell in row.strip().strip("|").split("|")]
        for row in data if not re.fullmatch(r"[|\s-]+", row)
    ]
    table = doc.add_table(rows=len(contents), cols=len(contents[0]))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    if anchor is not None:
        anchor._p.addprevious(table._tbl)
    for index, values in enumerate(contents):
        for column, value in enumerate(values):
            cell = table.cell(index, column)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            p = cell.paragraphs[0]
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.line_spacing = 1.0
            p.paragraph_format.space_after = Pt(4)
            if column:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER if len(contents[0]) >= 4 else WD_ALIGN_PARAGRAPH.LEFT
            run = p.add_run(value)
            run.font.name = "Times New Roman"
            run.font.size = Pt(10 if len(contents[0]) >= 5 else 11)
            run.bold = index == 0
            if index == 0:
                fill = OxmlElement("w:shd")
                fill.set(qn("w:fill"), "ECF2F7")
                cell._tc.get_or_add_tcPr().append(fill)
        properties = table.rows[index]._tr.get_or_add_trPr()
        properties.append(OxmlElement("w:cantSplit"))
        if index == 0:
            properties.append(OxmlElement("w:tblHeader"))


def add_blocks(doc, source, assets, anchor=None):
    def paragraph(style=None):
        return anchor.insert_paragraph_before(style=style) if anchor is not None else doc.add_paragraph(style=style)

    lines = source.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line:
            continue
        if line.startswith("|"):
            table_lines = [line]
            while index < len(lines) and lines[index].startswith("|"):
                table_lines.append(lines[index])
                index += 1
            add_table(doc, anchor, table_lines)
        elif line.startswith("```"):
            while index < len(lines) and not lines[index].startswith("```"):
                p = paragraph()
                p.paragraph_format.first_line_indent = Cm(0)
                p.paragraph_format.line_spacing = 1.1
                run = p.add_run(lines[index])
                run.font.name = "Consolas"
                run.font.size = Pt(9)
                index += 1
            index += 1
        elif match := re.match(r"(#{1,3}) (.+)", line):
            level, heading = len(match[1]), match[2]
            p = plain(paragraph(f"Heading {level}"), heading)
            if level == 1:
                p.paragraph_format.page_break_before = True
        elif picture := FIGURE.fullmatch(line):
            image = assets / picture[2]
            if not image.is_file():
                raise FileNotFoundError(image)
            p = paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.keep_with_next = True
            p.add_run().add_picture(str(image), width=Inches(6.12))
            p = plain(paragraph(), picture[1])
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Cm(0)
        else:
            p = plain(paragraph(), line)
            if line.startswith("Таблица "):
                p.paragraph_format.keep_with_next = True
                p.paragraph_format.first_line_indent = Cm(0)


def substitute(path, replacements):
    text = path.read_text(encoding="utf-8")
    rendered = re.sub(r"{{([A-Z][A-Z0-9_]*)}}", lambda match: replacements[match[1]], text)
    if "{{" in rendered:
        raise ValueError(f"Unresolved template marker in {path}")
    return rendered


def assemble_report(path, chapter1, assets, replacements, cover, preliminary):
    doc = Document(chapter1)
    cover_page(doc, cover)
    intro = next(p for p in doc.paragraphs if p.text.startswith("В первой главе рассматриваются"))
    intro.clear().add_run(
        "В первой главе рассмотрены предметная область, методы решения и аналоги, сформулированы требования. "
        "Во второй главе описаны устройство и алгоритмы программы, интерфейс и результаты проверок, "
        "а в приложениях приведены команды запуска и воспроизведения исследования."
    )
    bibliography = next(p for p in doc.paragraphs if p.text.strip() == "СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ")
    if preliminary:
        before_toc = next(p for p in doc.paragraphs if p.text.startswith("Руководитель:"))
        notice = plain(before_toc.insert_paragraph_before(), "ПРОМЕЖУТОЧНЫЙ ЭКЗЕМПЛЯР")
        notice.alignment = WD_ALIGN_PARAGRAPH.CENTER
        notice.paragraph_format.first_line_indent = Cm(0)
    add_blocks(doc, substitute(SOURCE / "chapter2.md", replacements), assets, bibliography)
    for reference in REFERENCES:
        doc.add_paragraph(reference)
    add_blocks(doc, substitute(SOURCE / "appendices.md", replacements), assets)
    doc.save(path)


def assemble_speech(path, content, assets):
    speaker = Document()
    add_blocks(speaker, content.replace("# Текст выступления\n", ""), assets)
    speaker.paragraphs[0].insert_paragraph_before("Текст выступления", style="Title")
    speaker.sections[0].left_margin = Cm(2.5)
    speaker.sections[0].right_margin = Cm(2.0)
    speaker.save(path)


def prepare(workspace, output, prefix, preliminary):
    runs = workspace / "runs"
    checks = evidence.run_info(runs)
    if not preliminary and set(checks) != set(evidence.SMOKE):
        raise ValueError("Both platform runs must pass before assembling the final report")
    summary = runs / f"{prefix}-summary" / "summary.json"
    if summary.is_file():
        results = evidence.forecast_results(runs, prefix)
    elif preliminary:
        results = evidence.preliminary_results(runs, prefix)
    else:
        raise FileNotFoundError(summary)
    if not preliminary and results["summary"]["missing_test_horizons"]:
        raise ValueError("There are no common test pairs for some required horizons")

    resources = evidence.resources_text(runs, prefix, require_full=not preliminary)
    inputs = workspace / "coursework" / "inputs"
    chapter1 = inputs / "first-chapter.docx"
    if not chapter1.is_file():
        chapter1 = workspace / "docs" / "Курсовая — первая глава.docx"
    cover_file = inputs / "cover.json"
    cover = (
        evidence.read_json(cover_file) if cover_file.is_file()
        else title_details(workspace / "docs" / "Презентация_первого_этапа_по_шаблону.pptx")
    )
    current = checks.get("windows", {})
    archive = current.get("archive")
    example = runs / "t11-browser" / "defense-archive.json"
    if archive and example.is_file():
        updated_archive = evidence.read_json(example)
        if updated_archive["run"] != archive["run"] or [
            point["predicted_tps"] for point in updated_archive["points"]
        ] != [point["predicted_tps"] for point in archive["points"]]:
            raise ValueError("The demonstration archive must preserve the verified forecast")
        archive = updated_archive
    demo_archive = f"Архив сквозного выпуска для защиты: {archive['run']['run_id']}." if archive else ""
    demo = (demo_archive + " Для проверки сохранённой точки откройте GET /api/v1/forecasts/{run_id}. "
            "На свежем стенде создайте собственный проверочный выпуск тем же сценарием.")
    switch = {
        "E2E_TABLE": evidence.checks_text(checks), "LOAD_RESULTS": results["load"],
        "RESOURCE_RESULTS": resources["text"], "CONCLUSION_RESULTS": results["conclusion"],
        "SPEECH_FORECAST": results["spoken"], "SPEECH_RESOURCES": resources["spoken"],
        "SPEECH_CONCLUSION": results["conclusion"], "DEMONSTRATION": demo.strip(),
    }

    if output.exists():
        raise FileExistsError(f"Choose a new output directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".coursework-") as temporary:
        bundle = Path(temporary) / "bundle"
        assets = bundle / "figures"
        assets.mkdir(parents=True)
        diagrams.architecture(assets / "architecture.png")
        diagrams.storage(assets / "storage.png")
        screenshots = runs / "t11-browser"
        shutil.copy2(screenshots / "dashboard.png", assets / "dashboard.png")
        archive_figure = screenshots / "archive-alert.png"
        shutil.copy2(archive_figure if archive_figure.is_file() else screenshots / "archive.png", assets / "archive.png")
        if results["graph"]:
            shutil.copy2(results["graph"], assets / "forecast.png")
        assemble_report(bundle / "Курсовая.docx", chapter1, assets, switch, cover, preliminary)
        speech = substitute(SOURCE / "speech.md", switch)
        (bundle / "Выступление.md").write_text(speech, encoding="utf-8")
        assemble_speech(bundle / "Выступление.docx", speech, assets)
        notes = {
            int(part[1]): part[2].strip()
            for part in re.finditer(r"^## (\d+)\. [^\n]*\n(.*?)(?=^## |\Z)", speech, re.MULTILINE | re.DOTALL)
        }
        if set(notes) != set(range(1, 11)) or not all(notes.values()):
            raise ValueError("The speech must contain nonempty notes for all ten slides")
        slides.make_deck(bundle / "Защита.pptx", assets, cover, results, resources, notes, preliminary)
        if archive:
            (bundle / "archive-example.json").write_text(json.dumps(archive, indent=2, ensure_ascii=False), encoding="utf-8")
        (bundle / "sources.json").write_text(json.dumps({
            "stage": "preliminary" if preliminary else "final", "series": prefix,
            "reference_chapter": chapter1.relative_to(workspace).as_posix(),
            "checks": {name: data["run_id"] for name, data in checks.items()},
            "archive_run_id": archive["run"]["run_id"] if archive else None,
            "forecast_figure": results["graph"].relative_to(workspace).as_posix() if results["graph"] else None,
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        bundle.rename(output)
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=SOURCE.parent)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prefix", default="local-01")
    parser.add_argument("--preliminary", action="store_true")
    arguments = parser.parse_args()
    prepare(arguments.workspace.resolve(), arguments.output.resolve(), arguments.prefix, arguments.preliminary)


if __name__ == "__main__":
    main()
