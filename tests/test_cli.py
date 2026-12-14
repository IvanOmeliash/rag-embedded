"""CLI smoke tests: --help works, every stub subcommand exits with code 2."""

import pytest

from docsqa.cli import STAGES, main


def test_help(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for name in STAGES:
        assert name in out


@pytest.mark.parametrize("cmd", list(STAGES))
def test_stub_exits_2(cmd, capsys):
    assert main([cmd]) == 2
    out = capsys.readouterr().out
    assert "not implemented yet" in out
    assert f"Stage {STAGES[cmd]}" in out
