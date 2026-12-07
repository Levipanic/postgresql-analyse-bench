from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt


INK = "142F49"
SECONDARY = "456075"
ACCENT = "00776D"
PAPER = "F5F8FA"


def rgb(hex_value):
    return RGBColor.from_string(hex_value)


def text(slide, value, x, y, width, height, *, size=22, color=INK, bold=False):
    textbox = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(height))
    frame = textbox.text_frame
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = Pt(0)
    frame.margin_top = frame.margin_bottom = Pt(0)
    for line_index, line in enumerate(value.splitlines() or [""]):
        paragraph = frame.paragraphs[0] if line_index == 0 else frame.add_paragraph()
        paragraph.text = line
        paragraph.space_after = Pt(7)
        paragraph.font.name = "Aptos"
        paragraph.font.size = Pt(size)
        paragraph.font.bold = bold
        paragraph.font.color.rgb = rgb(color)
    return textbox


def panel(slide, x, y, width, height, fill="FFFFFF"):
    surface = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(width), Inches(height))
    surface.fill.solid()
    surface.fill.fore_color.rgb = rgb(fill)
    surface.line.fill.background()


def image(slide, filename, x, y, width, height):
    if not filename.is_file():
        return
    with Image.open(filename) as picture:
        px, py = picture.size
    scale = min(width / px, height / py)
    shown_width, shown_height = px * scale, py * scale
    slide.shapes.add_picture(
        str(filename), Inches(x + (width - shown_width) / 2), Inches(y),
        width=Inches(shown_width), height=Inches(shown_height),
    )


def points(slide, values, x=0.78, y=1.55, width=11.75):
    cursor = y
    for title, description in values:
        panel(slide, x, cursor + 0.12, 0.07, 0.49, ACCENT)
        text(slide, title, x + 0.23, cursor, width - 0.23, 0.42, size=21, bold=True)
        text(slide, description, x + 0.23, cursor + 0.47, width - 0.25, 0.72, size=17, color=SECONDARY)
        cursor += 1.16


def grid(slide, headings, rows, x=0.77, y=1.63, width=11.82, height=2.25):
    table = slide.shapes.add_table(
        len(rows) + 1, len(headings), Inches(x), Inches(y), Inches(width), Inches(height),
    ).table
    table.columns[0].width = Inches(3.2)
    for column in range(1, len(headings)):
        table.columns[column].width = Inches((width - 3.2) / (len(headings) - 1))
    for row_index, row in enumerate([headings, *rows]):
        for column, content in enumerate(row):
            cell = table.cell(row_index, column)
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb(INK if row_index == 0 else "FFFFFF" if row_index % 2 else "E8F1F6")
            cell.text = str(content)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            paragraph = cell.text_frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.CENTER if column else PP_ALIGN.LEFT
            paragraph.font.name = "Aptos"
            paragraph.font.size = Pt(15)
            paragraph.font.color.rgb = rgb("FFFFFF" if row_index == 0 else INK)


def make_deck(path, assets, cover, results, resources, notes, preliminary):
    deck = Presentation()
    deck.slide_width = Inches(13.333)
    deck.slide_height = Inches(7.5)
    deck.core_properties.title = "Прогнозирование активности PostgreSQL"

    def slide(title, topic):
        current = deck.slides.add_slide(deck.slide_layouts[6])
        current.background.fill.solid()
        current.background.fill.fore_color.rgb = rgb(PAPER)
        panel(current, 0, 0, 13.333, 0.11, ACCENT)
        text(current, topic, 0.76, 0.28, 11.8, 0.31, size=12, color=ACCENT, bold=True)
        text(current, title, 0.76, 0.69, 11.8, 0.65, size=34, bold=True)
        text(current, "РТУ МИРЭА  /  PostgreSQL 17", 0.76, 7.03, 8, 0.28, size=10, color=SECONDARY)
        text(current, f"{len(deck.slides):02}", 12.15, 6.97, 0.45, 0.32, size=12, color=SECONDARY)
        return current

    cover_slide = deck.slides.add_slide(deck.slide_layouts[6])
    cover_slide.background.fill.solid()
    cover_slide.background.fill.fore_color.rgb = rgb(INK)
    panel(cover_slide, 0.76, 0.76, 0.10, 5.99, "20B2A2")
    text(cover_slide, "РТУ МИРЭА  /  КУРСОВАЯ РАБОТА", 1.10, 0.82, 11.3, 0.42, size=17, color="8FE5DA", bold=True)
    text(cover_slide, "Прогнозирование\nактивности PostgreSQL", 1.10, 1.53, 11.5, 2.00, size=52, color="FFFFFF", bold=True)
    text(cover_slide, "Временные ряды, предупреждения и рекомендации", 1.11, 3.84, 11, 0.65, size=25, color="D3E8F1")
    text(cover_slide, f"{' · '.join(cover['authors'])}\n{cover['group']}  /  Москва, 2026", 1.13, 5.28, 11.1, 1.05, size=18, color="FFFFFF")
    if preliminary:
        text(cover_slide, "МАТЕРИАЛЫ ДО ОКОНЧАНИЯ ДЛИТЕЛЬНЫХ ИЗМЕРЕНИЙ", 1.13, 6.65, 10.4, 0.31, size=11, color="8FE5DA")

    points(slide("Что прогнозируем и зачем", "01  /  ЦЕЛЬ"), [
        ("TPS", "Число завершённых транзакций в секунду, включая откаты."),
        ("15 и 30 минут", "Рабочие горизонты для разработчика; до 180 минут — в эксперименте."),
        ("Управляемый сценарий", "Одна тестовая база PostgreSQL. Предупреждение о превышении порога и окно фоновой задачи."),
        ("Граница интерпретации", "TPS характеризует активность. Для оценки перегрузки нужны также задержки и ресурсы."),
    ])

    current = slide("Из PostgreSQL в браузер", "02  /  АРХИТЕКТУРА")
    image(current, assets / "architecture.png", 0.75, 1.54, 11.85, 4.90)
    text(current, "Планировщик вызывает PL/Python. FastAPI читает готовые выпуски.", 0.82, 6.54, 11.6, 0.29, size=16, color=SECONDARY)

    points(slide("От накопительных счётчиков к прогнозу", "03  /  АЛГОРИТМ"), [
        ("Снимки", "pg_stat_database, pg_stat_statements и pg_stat_bgwriter опрашиваются каждые 10 секунд."),
        ("Закрытая минута", "Приращения распределяются по длительности. Ноль, пропуск и сброс различаются."),
        ("Применение модели", "Коэффициенты подбираются во внешней команде. PL/Python использует доступную историю."),
        ("Публикация", "30 точек в одной транзакции. Версия, исходная минута и время выпуска сохраняются."),
    ])

    current = slide("Интерфейс разработчика", "04  /  ПРИЛОЖЕНИЕ")
    image(current, assets / "dashboard.png", 0.77, 1.42, 8.06, 5.41)
    text(current, "График факта, прогноза и порога\nВремя последнего снимка\nПредупреждение и окно фоновых задач\nЗапросы по суммарному времени", 9.0, 1.66, 3.58, 4.4, size=20)

    points(slide("Четыре режима с основным и контрольным прогонами", "05  /  МЕТОДИКА"), [
        ("S1 и S2", "Повторяющиеся пики и постепенный рост заданной частоты."),
        ("S3 и S4", "Смена состава SQL-запросов и единичный внезапный всплеск."),
        ("Сравнение моделей", "Последнее значение, сезонное повторение, ARIMA и Prophet."),
        ("Последовательная оценка", "Обучение, валидация и тест разделены по времени, факт сопоставляется на общих парах."),
    ])

    current = slide("Качество прогноза", "06  /  РЕЗУЛЬТАТЫ")
    if results["slide_rows"]:
        grid(current, ["Модель", "15 мин", "30 мин", "60 мин", "120 мин", "180 мин"], results["slide_rows"], height=2.0)
        text(current, "В ячейках: средние MAE / RMSE, TPS. Размеры выборок — в работе и CSV.", 0.79, 3.77, 11.6, 0.37, size=14)
        image(current, assets / "forecast.png", 0.79, 4.21, 6.98, 2.56)
        text(current, results["spoken"], 7.95, 4.38, 4.57, 2.27, size=17)
    else:
        points(current, [
            ("Короткий реальный S1", "Проверены сбор, хронологическое воспроизведение, таблицы MAE/RMSE и расчёт предупреждений."),
            ("Технический контроль длинного горизонта", "Путь расчёта 180 минут проверен отдельно на контрольном ряду."),
            ("Статус исследования", "Окончательная оценка горизонтов 15–180 минут появится по завершении длительных прогонов."),
        ])

    current = slide("Предупреждения и вычислительные затраты", "07  /  ОЦЕНКА")
    timings = resources["median"]
    latency = "Сопоставляем режимы без сборщика и интервалы 10 и 5 секунд."
    if {0, 5, 10} <= timings.keys():
        latency = "Медианы задержки: " + " · ".join(
            f"{'без опроса' if cadence == 0 else str(cadence) + ' с'} — {timings[cadence][2]:.3f} мс".replace(".", ",")
            for cadence in (0, 10, 5)
        )
    points(current, [
        ("Предупреждение считается отдельно", "Точность, полнота, ложные предупреждения и упреждение."),
        ("S4 — отдельный результат", results["alert_summary"] or
         "Одиночный неожиданный всплеск позволяет увидеть границы прогноза по прошлой активности."),
        ("Сбор и SQL", latency),
        ("Повторы и протокол", "Команды, параметры и замеры хранятся вместе с идентификатором прогона."),
    ])

    current = slide("Проверка архива на реальном выпуске", "08  /  ДЕМОНСТРАЦИЯ")
    image(current, assets / "archive.png", 0.76, 1.53, 7.75, 5.32)
    text(current, "1. Открыть статус источников\n2. Переключить горизонт\n3. Выбрать сохранённый выпуск\n4. Сопоставить факт и прогноз\n5. Показать окно и топ запросов", 8.77, 1.69, 3.73, 4.7, size=20)

    points(slide("Итог", "09  /  ВЫВОДЫ"), [
        ("Модуль работает сквозным образом", "Реальная нагрузка проходит через статистику, прогноз и предупреждение до архива."),
        ("Проверены сбои и роли", "Пропуски сохраняют смысл, интерфейс показывает устаревание и восстанавливает обновления."),
        ("Гипотеза", f"Выбор по валидации: {results['preferred']}." if results["preferred"] else "Окончательная проверка гипотезы ожидает полного набора реальных измерений."),
        ("Материалы для повторения", "Команды запуска, манифесты, таблицы прогонов и OpenAPI."),
    ])
    for index, current in enumerate(deck.slides, 1):
        frame = current.notes_slide.notes_text_frame
        if frame is not None:
            frame.text = notes.get(index, "")
    deck.save(path)
