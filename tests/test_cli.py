import pytest

from airspace_watch import cli
from airspace_watch.collector import CollectionSummary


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
