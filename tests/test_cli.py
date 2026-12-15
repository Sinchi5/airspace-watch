import json
from datetime import timedelta

import pytest

from airspace_watch import cli
from airspace_watch.collector import CollectionSummary
from tests.helpers import T0, state


def test_collect_passes_the_options_through(tmp_path, monkeypatch, capsys):
    calls = []

    def fake_collect(box, duration_s, interval_s, out):
        calls.append((duration_s, interval_s, out))
        return CollectionSummary(snapshots=4)

    monkeypatch.setattr(cli, "collect", fake_collect)
    out = tmp_path / "run.jsonl"
    code = cli.main(["collect", "--minutes", "1", "--interval", "15", "--out", str(out)])
    assert code == 0
    assert calls == [(60.0, 15.0, out)]
    assert "Saved 4 snapshots" in capsys.readouterr().out


def test_collect_fails_when_nothing_was_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "collect", lambda *args: CollectionSummary(snapshots=0, errors=5))
    assert cli.main(["collect", "--out", str(tmp_path / "run.jsonl")]) == 1


def test_a_command_is_required():
    with pytest.raises(SystemExit):
        cli.main([])


@pytest.fixture
def recording(tmp_path):
    """A made-up minute in the format `collect` writes: one aircraft, four snapshots."""
    path = tmp_path / "in" / "recording.jsonl"
    path.parent.mkdir()
    lines = [
        {
            "fetched_at": f"2026-12-04T21:00:{seconds:02d}+00:00",
            "credits_remaining": 390 - i,
            "response": {
                "time": T0 + seconds,
                "states": [state("aaa111", seconds=T0 + seconds, lon=-73.25 + seconds * 0.001)],
            },
        }
        for i, seconds in enumerate((0, 15, 30, 45))
    ]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return path


def test_report_prints_findings_and_writes_a_map(recording, tmp_path, capsys):
    out = tmp_path / "maps" / "sample.html"
    assert cli.main(["report", str(recording), "--map", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "Snapshots: 4," in printed
    assert "Aircraft in flight: 1" in printed
    assert "Lost contact:" in printed
    assert "Low flights: Manhattan below 1,000 ft" in printed
    assert f"Map: {out}" in printed
    assert out.read_text().startswith("<!DOCTYPE html>")


def test_report_without_a_map_writes_nothing(recording, tmp_path, monkeypatch, capsys):
    workdir = tmp_path / "work"
    workdir.mkdir()
    monkeypatch.chdir(workdir)
    assert cli.main(["report", str(recording), "--no-map"]) == 0
    assert "Map:" not in capsys.readouterr().out
    assert list(workdir.iterdir()) == []


def test_report_passes_the_thresholds_through(recording, monkeypatch):
    seen = {}

    def fake_analyze(times, states, box, zone, settings):
        seen.update(zone=zone, settings=settings)
        return real_analyze(times, states, box, zone, settings)

    real_analyze = cli.analyze
    monkeypatch.setattr(cli, "analyze", fake_analyze)
    args = ["report", str(recording), "--no-map", "--lost-after", "5", "--box-margin", "2000"]
    args += ["--min-speed", "10", "--floor", "1500", "--zone-margin", "100"]
    assert cli.main(args) == 0
    settings, zone = seen["settings"], seen["zone"]
    assert settings.lost_contact_after == timedelta(minutes=5)
    assert (settings.box_edge_margin_m, settings.min_flying_speed_mps) == (2000, 10)
    assert settings.zone_edge_margin_m == 100
    assert zone.name == "Manhattan below 1,500 ft"
    assert zone.floor_m == pytest.approx(457.2)


def test_report_on_a_missing_file_fails(tmp_path, capsys):
    assert cli.main(["report", str(tmp_path / "nope.jsonl")]) == 1
    assert "No such file" in capsys.readouterr().out


@pytest.mark.parametrize(
    "bad",
    [["--lost-after", "0"], ["--lost-after", "nan"], ["--floor", "-1"], ["--zone-margin", "x"]],
)
def test_report_refuses_bad_thresholds(recording, bad):
    with pytest.raises(SystemExit):
        cli.main(["report", str(recording), "--no-map", *bad])


# --- report --json ----------------------------------------------------------------------


def test_report_writes_the_findings_as_json(recording, tmp_path, capsys):
    out = tmp_path / "results" / "findings.json"
    assert cli.main(["report", str(recording), "--no-map", "--json", str(out)]) == 0
    assert f"JSON: {out}" in capsys.readouterr().out
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["source_file"] == "recording.jsonl"  # the name only, not the folders
    assert document["coverage"]["snapshots"] == 4
    assert document["aircraft_in_flight"] == 1


def test_report_passes_the_thresholds_to_the_json(recording, tmp_path):
    out = tmp_path / "findings.json"
    args = ["report", str(recording), "--no-map", "--json", str(out)]
    assert cli.main([*args, "--lost-after", "5", "--floor", "1500"]) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["settings"]["lost_contact_after_s"] == 300
    assert document["zone"]["name"] == "Manhattan below 1,500 ft"


def test_json_does_not_change_the_report_or_the_map(recording, tmp_path, capsys):
    page, out = tmp_path / "map.html", tmp_path / "findings.json"
    args = ["report", str(recording), "--map", str(page)]
    assert cli.main(args) == 0
    printed, drawn = capsys.readouterr().out, page.read_bytes()
    assert not out.exists()
    assert cli.main([*args, "--json", str(out)]) == 0
    assert capsys.readouterr().out == printed + f"JSON: {out}\n"
    assert page.read_bytes() == drawn


def test_report_refuses_to_write_json_over_the_recording(recording, capsys):
    before = recording.read_bytes()
    same_file = recording.parent / ".." / recording.parent.name / recording.name
    assert cli.main(["report", str(recording), "--no-map", "--json", str(same_file)]) == 1
    assert "would overwrite the recording" in capsys.readouterr().out
    assert recording.read_bytes() == before


def test_a_threshold_json_cannot_hold_fails_without_writing(recording, tmp_path, capsys):
    out = tmp_path / "findings.json"
    args = ["report", str(recording), "--no-map", "--min-speed", "inf"]
    assert cli.main(args) == 0  # still fine without --json
    assert cli.main([*args, "--json", str(out)]) == 1
    assert "Can't write JSON" in capsys.readouterr().out
    assert not out.exists()
