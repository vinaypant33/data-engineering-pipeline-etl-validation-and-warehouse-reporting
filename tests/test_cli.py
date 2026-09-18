import pytest

from etl.__main__ import main


def test_generate_run_trace(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    main(["generate", "--out", "data/incoming"])
    with pytest.raises(SystemExit) as done:
        main(["run", "--run-date", "2026-01-10"])
    assert done.value.code == 0
    out = capsys.readouterr().out
    assert "report" in out and "success" in out
    main(["trace", "INV-EU000031"])
    trace = capsys.readouterr().out
    assert "quarantined lines" in trace and "invoice dated in the future" in trace
    with pytest.raises(SystemExit) as again:
        main(["run", "--run-date", "2026-01-10"])
    assert again.value.code == 0 and "skipped" in capsys.readouterr().out
    main(["runs"])
    assert "skipped" in capsys.readouterr().out


def test_failed_run_exits_nonzero_and_resumes(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    main(["generate", "--out", "data/incoming"])
    with pytest.raises(SystemExit) as failed:
        main(["run", "--run-date", "2026-01-10", "--fail-at", "transform"])
    assert failed.value.code == 1
    run_id = capsys.readouterr().out.split("--resume ")[1].split(")")[0]
    with pytest.raises(SystemExit) as resumed:
        main(["run", "--run-date", "2026-01-10", "--resume", run_id])
    assert resumed.value.code == 0
    assert "reused" in capsys.readouterr().out
