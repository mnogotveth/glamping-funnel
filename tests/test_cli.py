"""Командная строка целиком, как её запускает пользователь."""

import json
import subprocess
import sys

import pytest

from funnel.cli import main
from tests.helpers import ROOT, SAMPLE


def test_import_twice_then_report_json(tmp_path, capsys):
    database = str(tmp_path / "f.sqlite3")
    assert main(["--db", database, "import", str(SAMPLE)]) == 0
    assert "Новых записей: 9, повторов: 2" in capsys.readouterr().out
    assert main(["--db", database, "import", str(SAMPLE)]) == 0
    assert "Новых записей: 0, повторов: 11" in capsys.readouterr().out

    assert main(["--db", database, "report", "--date", "2026-07-11", "--format", "json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["total"] == {"leads": 3, "first_prepayments": 1, "house_nights": 2}


def test_table_and_csv_formats(tmp_path, capsys):
    database = str(tmp_path / "f.sqlite3")
    main(["--db", database, "import", str(SAMPLE)])
    capsys.readouterr()

    main(["--db", database, "report", "--date", "2026-07-11"])
    table = capsys.readouterr().out
    assert table.splitlines()[-1].split() == ["ИТОГО", "3", "1", "2"]

    main(["--db", database, "report", "--date", "2026-07-11", "--format", "csv"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "date,channel,leads,first_prepayments,house_nights"
    assert lines[-1] == "2026-07-11,ИТОГО,3,1,2"


def test_bad_lines_give_exit_code_1(tmp_path, capsys):
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"type": "lead"}\n', encoding="utf-8")
    assert main(["--db", str(tmp_path / "f.sqlite3"), "import", str(bad)]) == 1
    assert "bad.jsonl:1" in capsys.readouterr().err


def test_missing_file_gives_exit_code_2(tmp_path, capsys):
    assert main(["--db", str(tmp_path / "f.sqlite3"), "import", str(tmp_path / "nope.jsonl")]) == 2


def test_module_entry_point(tmp_path):
    database = str(tmp_path / "f.sqlite3")
    run = [sys.executable, "-m", "funnel", "--db", database]
    subprocess.run(run + ["import", str(SAMPLE)], cwd=ROOT, check=True, capture_output=True)
    out = subprocess.run(run + ["report", "--date", "2026-07-11"], cwd=ROOT, check=True,
                         capture_output=True, encoding="utf-8").stdout
    assert out.splitlines()[-1].split() == ["ИТОГО", "3", "1", "2"]


def test_report_date_out_of_range_is_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--db", str(tmp_path / "f.sqlite3"), "report", "--date", "9999-12-31"])
    assert exc.value.code == 2
    assert "вне диапазона" in capsys.readouterr().err


def test_not_a_database_is_reported_without_traceback(tmp_path, capsys):
    bogus = tmp_path / "not.sqlite3"
    bogus.write_text("это не база", encoding="utf-8")
    assert main(["--db", str(bogus), "report", "--date", "2026-07-11"]) == 2
    assert "ошибка:" in capsys.readouterr().err


def test_stdin_import(tmp_path):
    database = str(tmp_path / "f.sqlite3")
    run = [sys.executable, "-m", "funnel", "--db", database, "import", "-"]
    done = subprocess.run(run, cwd=ROOT, input=SAMPLE.read_bytes(), capture_output=True)
    assert done.returncode == 0
    assert "Новых записей: 9, повторов: 2" in done.stdout.decode("utf-8")
