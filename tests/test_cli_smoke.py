from typer.testing import CliRunner
from songspindle import __version__
from songspindle.cli import app, main

runner = CliRunner()


def test_version_flag():
    r = runner.invoke(app, ["--version"])
    assert r.exit_code == 0 and __version__ in r.output


def test_main_maps_errors(monkeypatch, capsys):
    from songspindle import errors
    import songspindle.cli as cli

    def boom():
        raise errors.LockedError("locked by x until y")
    monkeypatch.setattr(cli, "_run", lambda argv: boom())
    assert main(["sync"]) == 5
    assert "locked by x until y" in capsys.readouterr().err


def test_main_maps_unexpected_to_1(monkeypatch, capsys):
    import songspindle.cli as cli
    monkeypatch.setattr(cli, "_run", lambda argv: 1 / 0)
    assert main(["sync"]) == 1
    assert "internal error" in capsys.readouterr().err


def test_main_unknown_option_exits_2(capsys):
    assert main(["--bogus-flag"]) == 2
    assert "no such option" in capsys.readouterr().err.lower()


def test_main_missing_option_value_exits_2(capsys):
    assert main(["--pair"]) == 2
    assert "requires an argument" in capsys.readouterr().err.lower()


def test_main_no_args_exits_2_with_help(capsys):
    assert main([]) == 2
    out = capsys.readouterr()
    assert "usage" in out.err.lower() or "usage" in out.out.lower()
