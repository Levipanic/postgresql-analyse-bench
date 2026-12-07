from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


INK = "#193753"
ACCENT = "#097b77"
LINE = "#4b6b83"


def font(size, bold=False):
    fonts = (
        Path(r"C:\Windows\Fonts") / ("arialbd.ttf" if bold else "arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu") / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
    )
    return ImageFont.truetype(next(path for path in fonts if path.is_file()), size)


def box(draw, bounds, title, detail, strong=False):
    x, y, right, bottom = bounds
    draw.rounded_rectangle(bounds, radius=18, fill="#e7f6f2" if strong else "#edf4fb", outline=ACCENT if strong else LINE, width=3)
    center = (x + right) / 2
    draw.text((center, y + 17), title, fill=INK, font=font(30, True), anchor="mt")
    draw.multiline_text((center, y + 58), detail, fill=INK, font=font(23), anchor="ma", align="center", spacing=5)


def arrow(draw, source, destination):
    sx, sy = source
    x, y = destination
    draw.line((sx, sy, x, y), fill=LINE, width=4)
    if x == sx:
        offset = 13 if y > sy else -13
        head = ((x - 9, y - offset), (x + 9, y - offset))
    else:
        offset = 13 if x > sx else -13
        head = ((x - offset, y - 9), (x - offset, y + 9))
    draw.polygon(((x, y), *head), fill=LINE)


def label(draw, coordinates, message):
    draw.text(coordinates, message, fill=INK, font=font(20), anchor="mm")


def architecture(path):
    image = Image.new("RGB", (1400, 600), "white")
    draw = ImageDraw.Draw(image)
    box(draw, (35, 32, 386, 160), "pgbench", "SQL-сценарии нагрузки")
    box(draw, (35, 218, 386, 373), "База workload", "Транзакции и статистика")
    box(draw, (35, 442, 386, 574), "Сборщик Python", "Снимки и закрытые минуты")
    box(draw, (526, 32, 875, 160), "Обучение Python", "Подбор и запись параметров")
    box(draw, (526, 218, 875, 373), "База monitor", "Ряды, версии, выпуски\nPL/Python · forecast_tps", strong=True)
    box(draw, (526, 442, 875, 574), "Планировщик", "Вызов SQL и публикация")
    box(draw, (1014, 218, 1365, 373), "FastAPI", "Чтение готовых данных")
    box(draw, (1014, 442, 1365, 574), "Веб-страница", "График, архив, рекомендации")
    for source, end in [
        ((210, 160), (210, 218)), ((210, 373), (210, 442)),
        ((665, 218), (665, 160)), ((735, 160), (735, 218)),
        ((665, 442), (665, 373)), ((875, 291), (1014, 291)),
        ((1190, 373), (1190, 442)),
    ]:
        arrow(draw, source, end)
    draw.line((386, 507, 463, 507, 463, 340), fill=LINE, width=4)
    arrow(draw, (463, 340), (526, 340))
    label(draw, (945, 265), "SELECT")
    label(draw, (1240, 408), "HTTP")
    image.save(path)


def storage(path):
    image = Image.new("RGB", (1400, 590), "white")
    draw = ImageDraw.Draw(image)
    box(draw, (25, 40, 431, 169), "snapshot_batches", "snapshot_id · источник · время", strong=True)
    box(draw, (25, 232, 431, 391), "Снимки источников", "db_stat_snapshots\nstatement_snapshots\nbgwriter_snapshots")
    box(draw, (495, 40, 905, 169), "metric_minutes", "source_id · minute_end · TPS", strong=True)
    box(draw, (495, 232, 905, 391), "Другие минутные ряды", "statement_minutes\nbgwriter_minutes")
    box(draw, (970, 40, 1375, 169), "model_versions", "Версия · параметры · обучение")
    box(draw, (970, 232, 1375, 391), "forecast_runs", "run_id · версия · origin_at\nissued_at · горизонт", strong=True)
    box(draw, (970, 455, 1375, 574), "load_forecast", "run_id · шаг · target_at · TPS", strong=True)
    for source, end in [
        ((226, 169), (226, 232)), ((431, 101), (495, 101)), ((702, 169), (702, 232)),
        ((1170, 169), (1170, 232)), ((1170, 391), (1170, 455)),
    ]:
        arrow(draw, source, end)
    draw.line((900, 149, 935, 149, 935, 514), fill=LINE, width=3)
    arrow(draw, (935, 514), (970, 514))
    label(draw, (710, 515), "Сверка: источник и целевая минута")
    image.save(path)
