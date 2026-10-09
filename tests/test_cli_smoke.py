from typer.testing import CliRunner
from tinkertune import __version__
from tinkertune.cli import app, main

runner = CliRunner()


def test_version_flag():
    r = runner.invoke(app, ["--version"])
    assert r.exit_code == 0 and __version__ in r.output


def test_main_maps_errors(monkeypatch, capsys):
    from tinkertune import errors
    import tinkertune.cli as cli

    def boom():
        raise errors.LockedError("locked by x until y")
    monkeypatch.setattr(cli, "_run", lambda argv: boom())
    assert main(["sync"]) == 5
    assert "locked by x until y" in capsys.readouterr().err


def test_main_maps_unexpected_to_1(monkeypatch, capsys):
    import tinkertune.cli as cli
    monkeypatch.setattr(cli, "_run", lambda argv: 1 / 0)
    assert main(["sync"]) == 1
    assert "internal error" in capsys.readouterr().err
