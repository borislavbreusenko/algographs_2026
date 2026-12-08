"""Сборка report/report.pdf из таблиц, записанных solution --run_tests."""

import argparse
from collections import Counter
import csv
import math
from pathlib import Path
import textwrap

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.ticker import FixedLocator, FuncFormatter


STYLES = {
    "baseline": ("Baseline (FIFO)", "#333333", "o", "-"),
    "gr": ("Global relabel", "#0072B2", "s", "--"),
    "hl": ("Highest-label", "#D55E00", "^", "-."),
    "optimized": ("Global + Highest-label", "#009E73", "D", ":"),
}
METRICS = (("time_ms", "Время алгоритма, мс"), ("pushes", "Число операций push"),
           ("relabels", "Число обычных relabel"))


def ReadResults(report_dir):
    rows = []
    paths_by_version = {version: set() for version in STYLES}
    datasets = [("tests", report_dir)]
    if (report_dir / "generated_graph").is_dir():
        datasets.append(("generated_graph", report_dir / "generated_graph"))
    for dataset, directory in datasets:
        for version in STYLES:
            with (directory / f"{version}.csv").open(newline="") as source:
                batch = list(csv.DictReader(source))
            paths = {f"{dataset}/{row['path']}" for row in batch}
            if not batch or len(paths) != len(batch):
                raise ValueError(f"Expected exactly one run per graph in {directory / (version + '.csv')}")
            paths_by_version[version].update(paths)
            for row in batch:
                row["path"] = f"{dataset}/{row['path']}"
                row["generated"] = dataset == "generated_graph"
                if row["version"] != version:
                    raise ValueError(f"Wrong version in {version}.csv")
                if row["status"] not in ("pass", "wrong_answer", "timeout", "missing_answer", "error"):
                    raise ValueError(f"Unknown run status: {row}")
                for key in ("n", "m", "expected", "max_flow", "pushes", "relabels", "global_relabels"):
                    row[key] = int(row[key]) if row[key] else None
                for key in ("time_ms", "time_limit_ms"):
                    row[key] = float(row[key]) if row[key] else None
                if row["status"] == "pass":
                    if row["max_flow"] != row["expected"] or row["n"] < 2:
                        raise ValueError(f"Invalid successful result: {row}")
                    if any(row[key] is None or row[key] < 0 for key in ("pushes", "relabels", "global_relabels")):
                        raise ValueError(f"Missing counters: {row}")
                    if row["time_ms"] is None or not math.isfinite(row["time_ms"]) or row["time_ms"] <= 0:
                        raise ValueError(f"Invalid elapsed time: {row}")
                    calls = (row["pushes"] + row["relabels"]) // row["n"] if version in ("gr", "optimized") else 0
                    if row["global_relabels"] != calls:
                        raise ValueError(f"Invalid Global relabel frequency: {row}")
                rows.append(row)
    if any(paths != paths_by_version["baseline"] for paths in paths_by_version.values()):
        raise ValueError("The four CSV tables contain different sets of graphs; rerun the full cycle")
    for path in paths_by_version["baseline"]:
        metadata = {(r["family"], r["n"], r["m"], r["expected"], r["time_limit_ms"])
                    for r in rows if r["path"] == path}
        if len(metadata) != 1:
            raise ValueError(f"Inconsistent graph data across versions: {path}")
    return rows


def SavePage(pdf, fig):
    fig.text(0.94, 0.025, str(pdf.get_pagecount() + 1), ha="right", fontsize=8, color="#666666")
    pdf.savefig(fig)
    plt.close(fig)


def Summary(pdf, rows):
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.07, 0.95, "Push-Relabel: домашнее задание 3", fontsize=19, weight="bold")
    counts = Counter(row["status"] for row in rows)
    graph_count = len({row["path"] for row in rows})
    fig.text(0.07, 0.915, f"{graph_count} графов · 4 версии · 1 запуск на пару граф/версия", fontsize=11)
    fig.text(0.07, 0.89, f"PASS: {counts['pass']}   TIMEOUT: {counts['timeout']}   "
             f"Ошибки: {len(rows) - counts['pass'] - counts['timeout']}", fontsize=10)
    cells = []
    for version in STYLES:
        selected = [r for r in rows if r["version"] == version]
        totals = [sum(r["time_ms"] for r in selected if r["status"] == "pass" and
                      r["generated"] == custom) for custom in (False, True)]
        cells.append([version, *(f"{value:.3f}" for value in totals),
                      f"{sum(r['status'] == 'pass' for r in selected)}/{len(selected)}"])
    original_count = len({r["path"] for r in rows if not r["generated"]})
    own_count = len({r["path"] for r in rows if r["generated"]})
    ax = fig.add_axes((0.07, 0.66, 0.86, 0.19))
    ax.axis("off")
    table = ax.table(cellText=cells, colLabels=["Версия",
                     f"Графы из задания ({original_count})\nСуммарное время, мс",
                     f"Графы генератора ({own_count})\nСуммарное время, мс", "PASS"],
                     cellLoc="center", bbox=(0, 0, 1, 1))
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    SavePage(pdf, fig)


def PlotFamily(pdf, family, rows):
    fig, axes = plt.subplots(3, 1, figsize=(8.27, 11.69))
    fig.suptitle(family, y=0.965, fontsize=15, weight="bold")
    sizes = sorted({row["n"] for row in rows if row["n"] and row["n"] > 0})
    for ax, (metric, label) in zip(axes, METRICS):
        for version, (name, color, marker, line) in STYLES.items():
            series = sorted((r for r in rows if r["version"] == version and r["n"] and r["n"] > 0),
                            key=lambda r: r["n"])
            values = [r[metric] if r["status"] == "pass" else math.nan for r in series]
            ax.plot([r["n"] for r in series], values, label=name, color=color, marker=marker,
                    linestyle=line, markersize=5, linewidth=1.6)
            if metric == "time_ms":
                timed_out = [r for r in series if r["status"] == "timeout"]
                ax.scatter([r["n"] for r in timed_out], [r["time_limit_ms"] for r in timed_out],
                           marker="x", color=color, s=60)
        ax.set_xlabel("Число вершин |V|")
        ax.set_ylabel(label)
        ax.set_xscale("log", base=2)
        ax.xaxis.set_major_locator(FixedLocator(sizes))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda value, _: str(round(value))))
        if metric == "time_ms":
            ax.set_yscale("log")
        else:
            ax.set_yscale("symlog", linthresh=1)
            values = [r[metric] for r in rows if r["status"] == "pass"]
            if values:
                ax.set_ylim(min(values) / 1.5, max(1, max(values) * 1.5))
            else:
                ax.set_ylim(0, 1)
        ax.grid(True, which="major", linewidth=0.5, alpha=0.35)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 0.94), ncol=2, frameon=False)
    counts = Counter(r["status"] for r in rows)
    fig.text(0.10, 0.035, f"Один запуск. PASS {counts['pass']}/{len(rows)}. "
             "× на графике времени означает тайм-аут; счётчики неполных запусков не изображены.", fontsize=8)
    fig.subplots_adjust(left=0.12, right=0.96, top=0.86, bottom=0.09, hspace=0.4)
    SavePage(pdf, fig)


def Conclusions(pdf, rows):
    def Change(baseline, measured):
        if measured <= baseline:
            return f"быстрее в {baseline / measured:.2f} раза"
        return f"медленнее в {measured / baseline:.2f} раза"

    parts = ["К базовому Push-Relabel с FIFO добавлены две эвристики: Global relabel (gr) "
             "пересчитывает расстояния до стока обратным BFS после каждых |V| операций "
             "push/relabel, включая начальные push; Highest-label (hl) выбирает активную "
             "вершину максимальной высоты, при равенстве высот используется FIFO. "
             "optimized сочетает обе эвристики."]
    if all(r["status"] == "pass" for r in rows):
        parts.append(f"Во всех {len(rows)} запусках получен правильный максимальный поток.")
    else:
        parts.append(f"Правильный ответ получен в {sum(r['status'] == 'pass' for r in rows)} "
                     f"из {len(rows)} запусков.")
    parts.append("Выигрыш зависит от структуры графа, а сочетание эвристик "
                 "не всегда лучше каждой по отдельности. Выводы относятся к одному запуску "
                 "на граф и режим; время чтения файлов не учитывается.")
    paragraphs = [" ".join(parts)]

    own = [r for r in rows if r["generated"]]
    if own:
        text = ("Для генерации выбран граф с короткими путями и плотным блоком. При n вершинах "
                "k=floor((n-2)/2) вершин образуют пути s-u-t; оставшиеся d=n-2-k внутренних "
                "вершин образуют блок с дугами в обе стороны между каждой парой. Исток соединён "
                "с одной вершиной блока, каждая вершина блока соединена со стоком. Все ёмкости "
                "равны 1, максимальный поток равен k+1. Дуги в сток записываются перед внутренними "
                "дугами блока, поэтому единственная единица потока, поступившая в блок, сразу "
                "отправляется в сток. Baseline выполняет O(n) работы, а Global при BFS "
                "просматривает O(n²) дуг, экономя лишь O(n) обычной работы. ")
        largest = max(r["n"] for r in own)
        pair = {r["version"]: r for r in own if r["n"] == largest}
        if all(pair[v]["status"] == "pass" for v in ("baseline", "gr")):
            base, gr = pair["baseline"], pair["gr"]
            text += (f"Это видно при n={largest}: baseline {base['time_ms']:.6f} мс, "
                     f"gr {gr['time_ms']:.6f} мс, то есть gr {Change(base['time_ms'], gr['time_ms'])}. "
                     f"Обычных relabel стало {gr['relabels']} вместо {base['relabels']}, "
                     f"но потребовалось глобальных обходов: {gr['global_relabels']}.")
        paragraphs.append(text)

    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.07, 0.95, "Выводы", fontsize=19, weight="bold")
    y = 0.90
    for paragraph in paragraphs:
        lines = textwrap.wrap(paragraph, width=94)
        bottom = y - len(lines) * 10 * 1.45 / (11.69 * 72)
        if bottom < 0.07:
            SavePage(pdf, fig)
            fig = plt.figure(figsize=(8.27, 11.69))
            fig.text(0.07, 0.95, "Выводы (продолжение)", fontsize=19, weight="bold")
            y = 0.90
            bottom = y - len(lines) * 10 * 1.45 / (11.69 * 72)
        fig.text(0.07, y, "\n".join(lines), va="top", fontsize=10, linespacing=1.45)
        y = bottom - 0.045
    SavePage(pdf, fig)



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, default=Path(__file__).resolve().parent / "report")
    args = parser.parse_args()
    rows = ReadResults(args.report_dir)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "pdf.fonttype": 42})
    target = args.report_dir / "report.pdf"
    with PdfPages(target, metadata={"Title": "Push-Relabel: домашнее задание 3"}) as pdf:
        Summary(pdf, rows)
        families = sorted({(r["generated"], r["family"]) for r in rows})
        for generated, family in families:
            selected = [r for r in rows if r["generated"] == generated and r["family"] == family]
            PlotFamily(pdf, family, selected)
        Conclusions(pdf, rows)
    print(target.resolve())


if __name__ == "__main__":
    main()
