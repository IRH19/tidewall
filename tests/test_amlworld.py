from datetime import date

import pytest

from ml import amlworld


def write(tmp_path, header=amlworld.HEADER):
    """Ten ordinary days, then a short tail with laundering only."""
    lines = [header]
    for day in range(1, 11):
        for i in range(400):
            time = f"2022/09/{day:02d} {i // 60:02d}:{i % 60:02d}"
            lines.append(f"{time},1,A,2,B,1.00,Euro,1.00,Euro,ACH,{int(i % 200 == 0)}")
    lines += [f"2022/09/{day} 10:00,1,A,2,B,1.00,Euro,1.00,Euro,ACH,1" for day in (11, 11, 14)]
    path = tmp_path / amlworld.FILE
    path.write_text("\n".join(reversed(lines[1:])).join([lines[0] + "\n", "\n"]), encoding="utf-8")
    return path


def test_the_tail_is_found_and_left_out(tmp_path):
    rows = amlworld.read(write(tmp_path))
    assert rows["at"].is_sorted()
    trimmed = amlworld.without_tail(rows)
    assert (rows.height, trimmed.height) == (4_003, 4_000)
    assert trimmed["at"].max().date() == date(2022, 9, 10)


def test_the_split_follows_time_and_keeps_every_row(tmp_path):
    rows = amlworld.read(write(tmp_path))
    parts = amlworld.split(rows)
    assert parts["part"].to_list() == ["train", "validation", "test"]
    assert parts["rows"].sum() == rows.height
    assert parts["laundering"].sum() == 23
    assert parts["last"][0] < parts["first"][1] and parts["last"][1] < parts["first"][2]


def test_the_report_shows_both_splits(tmp_path):
    text = amlworld.describe(write(tmp_path))
    assert "Rows: 4,003. Laundering: 23 (0.575%)" in text
    assert "left out of the headline split: 3. Laundering among them: 3 (100.0%)" in text
    assert "| 2022-09-14 | 1 | 1 | 100.000% |" in text


def test_another_file_is_refused(tmp_path):
    with pytest.raises(ValueError, match="expected columns"):
        amlworld.read(write(tmp_path, header="a,b"))


def test_a_file_of_the_wrong_size_is_refused(tmp_path, monkeypatch):
    write(tmp_path)
    monkeypatch.setattr(amlworld, "FOLDER", tmp_path)
    with pytest.raises(SystemExit, match="not the expected version"):
        amlworld.download()
