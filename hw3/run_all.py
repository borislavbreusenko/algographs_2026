"""Полный цикл: python3 run_all.py. Проверки интерфейса: python3 run_all.py --check."""

import argparse
import csv
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import random
import shlex
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch


VERSIONS = ("baseline", "gr", "hl", "optimized")
CUSTOM_SIZES = (130, 258, 514, 1026, 2050)


def CheckLayout():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        tests = root / "tests"
        generated = root / "generated_graph"
        tests.mkdir()
        (tests / "answers.json").write_text("[]\n")
        (tests / "original.txt").write_text("2 1 0 1\n0 1 7\n")
        before = {p.name: p.read_bytes() for p in tests.iterdir()}
        calls = []

        def Run(command, **kwargs):
            calls.append(command)
            if "--generate" in command:
                kwargs["stdout"].write("4 4 0 3\n0 1 1\n0 2 1\n1 3 1\n2 3 1\n")
            return subprocess.CompletedProcess(command, 0)

        args = ["run_all.py", "--tests-dir", str(tests), "--generated-dir", str(generated),
                "--report-dir", str(root / "report")]
        with patch.object(sys, "argv", args), patch.object(subprocess, "run", Run), \
             patch.dict(sys.modules, {"matplotlib": object()}), redirect_stdout(io.StringIO()):
            main()
        assert {p.name: p.read_bytes() for p in tests.iterdir()} == before
        assert {p.name for p in generated.glob("*.txt")} == {f"n{n}.txt" for n in CUSTOM_SIZES}
        assert len(json.loads((generated / "answers.json").read_text())) == len(CUSTOM_SIZES)
        runs = [command for command in calls if "--run_tests" in command]
        actual = [(c[c.index("--version") + 1], c[c.index("--tests-dir") + 1],
                   c[c.index("--report-dir") + 1]) for c in runs]
        expected = [(v, str(folder), str(output)) for v in VERSIONS
                    for folder, output in ((tests, root / "report"),
                                           (generated, root / "report/generated_graph"))]
        assert actual == expected, actual
    print("PASS: generated graphs are outside tests; both data sets run once per version", flush=True)


def Check(binary):
    CheckLayout()
    def Solve(data, expected, version):
        result = subprocess.run([str(binary), "--version", version, "--stats"],
                                input=data, text=True, capture_output=True, check=True, timeout=10)
        assert int(result.stdout) == expected, (version, data, result.stdout)
        stats = dict(line.split("=", 1) for line in result.stderr.splitlines())
        n = int(data.split()[0])
        calls = (int(stats["pushes"]) + int(stats["relabels"])) // n
        assert int(stats["global_relabels"]) == (calls if version in ("gr", "optimized") else 0)
        return stats

    for version in VERSIONS:
        assert Solve("2 1 0 1\n0 1 7\n", 7, version)["pushes"] == "1"
        Solve("4 6 0 3\n0 1 10\n1 0 7\n1 2 6\n2 1 4\n2 3 6\n3 2 5\n", 6, version)
        stats = Solve("4 4 0 3\n0 1 10\n1 3 1\n1 2 1\n2 3 1\n", 2, version)
        if version in ("gr", "optimized"):
            assert (stats["pushes"], stats["relabels"], stats["global_relabels"]) == ("4", "1", "1")
    stats = Solve("4 5 0 3\n0 1 1\n0 2 1\n1 2 1\n1 3 1\n2 3 1\n", 2, "hl")
    assert (stats["pushes"], stats["relabels"]) == ("6", "3")

    rng = random.Random(20261208)
    for _ in range(30):
        n = 6
        edges = [(u, v, rng.randint(1, 1000000)) for u in range(n) for v in range(n)
                 if u != v and rng.random() < 0.4]
        rng.shuffle(edges)
        cuts = [{0} | {v for v in range(1, n - 1) if mask & (1 << (v - 1))}
                for mask in range(1 << (n - 2))]
        expected = min(sum(c for u, v, c in edges if u in cut and v not in cut) for cut in cuts)
        data = f"{n} {len(edges)} 0 {n-1}\n" + "".join(f"{u} {v} {c}\n" for u, v, c in edges)
        for version in VERSIONS:
            Solve(data, expected, version)

    for n in (4, 7, 18):
        data = subprocess.check_output([str(binary), "--generate", str(n)], text=True)
        lines = [tuple(map(int, line.split())) for line in data.splitlines()]
        k = (n - 2) // 2
        assert lines[0] == (n, 2 * k + 1 + (n - 2 - k) ** 2, 0, n - 1)
        assert len(lines) == lines[0][1] + 1
        assert len(set((u, v) for u, v, c in lines[1:])) == lines[0][1]
        assert all(u != v and c == 1 for u, v, c in lines[1:])
        for version in VERSIONS:
            Solve(data, k + 1, version)

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "tests/nested").mkdir(parents=True)
        (root / "tests/nested/graph.txt").write_text("2 1 0 1\n0 1 7\n")
        answers = root / "tests/answers.json"
        answers.write_text(json.dumps([{"path": "nested/graph.txt", "max_flow": 7}]))
        command = [str(binary), "--run_tests", "--tests-dir", str(root / "tests"),
                   "--report-dir", str(root / "report")]
        for version in VERSIONS:
            subprocess.run([*command, "--version", version], check=True, capture_output=True)
            with (root / f"report/{version}.csv").open() as source:
                rows = list(csv.DictReader(source))
            assert len(rows) == 1 and rows[0]["status"] == "pass" and rows[0]["max_flow"] == "7"
            assert "passed=1" in (root / f"report/run_{version}.txt").read_text()
        answers.write_text(json.dumps([{"path": "nested/graph.txt", "max_flow": 8}]))
        assert subprocess.run(command, capture_output=True).returncode == 1
        with (root / "report/baseline.csv").open() as source:
            assert next(csv.DictReader(source))["status"] == "wrong_answer"
        answers.unlink()
        assert subprocess.run(command, capture_output=True).returncode == 1
        with (root / "report/baseline.csv").open() as source:
            assert next(csv.DictReader(source))["status"] == "missing_answer"
        subprocess.run([*command, "--time-limit", "0.000000001"], check=True, capture_output=True)
        with (root / "report/baseline.csv").open() as source:
            row = next(csv.DictReader(source))
        assert row["status"] == "timeout" and row["time_ms"] == "" and row["pushes"] == ""

        generated = root / "generated_graph"
        generated.mkdir()
        (generated / "n4.txt").write_text("4 4 0 3\n0 1 1\n0 2 1\n1 3 1\n2 3 1\n")
        (generated / "answers.json").write_text(json.dumps([{"path": "n4.txt", "max_flow": 2}]))
        subprocess.run([str(binary), "--run_tests", "--tests-dir", str(generated),
                        "--report-dir", str(root / "own_report")], check=True, capture_output=True)
        with (root / "own_report/baseline.csv").open() as source:
            row = next(csv.DictReader(source))
        assert row["family"] == "generated_graph" and row["status"] == "pass", row

    with subprocess.Popen([str(binary), "--time-limit", "0.05"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        time.sleep(0.2)
        assert process.poll() is None, "Reading input consumed the algorithm time limit"
        output, error = process.communicate("2 1 0 1\n0 1 7\n", timeout=5)
        assert process.returncode == 0 and output == "7\n", error
    assert subprocess.run([str(binary), "--version", "unknown"], capture_output=True).returncode == 1
    print("PASS: flows, FIFO ties, Global schedule, generator, test reports and time limits", flush=True)


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tests-dir", type=Path, default=root / "tests")
    parser.add_argument("--generated-dir", type=Path, default=root / "generated_graph")
    parser.add_argument("--report-dir", type=Path, default=root / "report")
    parser.add_argument("--compiler", default="c++")
    parser.add_argument("--check", action="store_true", help="Compile and run regression checks only")
    args = parser.parse_args()
    tests_dir = args.tests_dir.resolve()
    generated_dir = args.generated_dir.resolve()
    report_dir = args.report_dir.resolve()
    if not args.check:
        if generated_dir.is_relative_to(tests_dir) or tests_dir.is_relative_to(generated_dir):
            parser.error("tests and generated_graph must be separate, non-nested directories")
        if not (tests_dir / "answers.json").is_file():
            parser.error(f"Expected the homework tests and answers.json in {tests_dir}")
        try:
            import matplotlib  # noqa: F401
        except ImportError:
            parser.error(f"Install matplotlib: {sys.executable} -m pip install matplotlib")
    report_dir.mkdir(parents=True, exist_ok=True)
    binary = report_dir / "solution"
    command = [args.compiler, "-std=c++23", "-O3", "-DNDEBUG", "-Wall", "-Wextra", "-Werror",
               "-Wsign-compare", str(root / "solution.cpp"), "-o", str(binary)]
    print(shlex.join(command), flush=True)
    subprocess.run(command, check=True)
    if args.check:
        Check(binary)
        return

    generated_dir.mkdir(parents=True, exist_ok=True)
    answers = []
    for n in CUSTOM_SIZES:
        path = generated_dir / f"n{n}.txt"
        with path.open("w") as target:
            subprocess.run([str(binary), "--generate", str(n)], stdout=target, check=True)
        k = (n - 2) // 2
        answers.append({"path": path.name, "n": n, "m": 2 * k + 1 + (n - 2 - k) ** 2,
                        "family": generated_dir.name, "max_flow": k + 1})
    (generated_dir / "answers.json").write_text(json.dumps(answers, indent=2) + "\n")

    failed = False
    for version in VERSIONS:
        for folder, output in ((tests_dir, report_dir),
                               (generated_dir, report_dir / "generated_graph")):
            command = [str(binary), "--version", version, "--run_tests",
                       "--tests-dir", str(folder), "--report-dir", str(output)]
            print(shlex.join(command), flush=True)
            failed |= subprocess.run(command).returncode != 0
    subprocess.run([sys.executable, str(root / "plot_report.py"),
                    "--report-dir", str(report_dir)], check=True)
    if failed:
        raise SystemExit("Some tests failed; see the CSV tables and run logs in report")
    print(f"Completed: {report_dir / 'report.pdf'}")


if __name__ == "__main__":
    main()
