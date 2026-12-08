from __future__ import annotations

import json

import typer

from songspindle.cli._context import open_session
from songspindle.core import validate as VAL
from songspindle.errors import ValidationFindings


def validate(ctx: typer.Context, json_out: bool = typer.Option(False, "--json"),
            allow_large_expansion: bool = typer.Option(False, "--allow-large-expansion")) -> None:
    """Check every note, view and configuration for schema and state violations. Reports; never repairs. Exit 4 on findings."""
    s = open_session(ctx, writing=False)
    findings = VAL.run_checks(VAL.context_from_session(s, allow_large_expansion=allow_large_expansion))
    if s.paths:
        VAL.write_findings(s.paths, findings)
    if json_out:
        typer.echo(json.dumps({"findings": [f.as_dict() for f in findings]}, indent=2))
    else:
        for f in findings:
            typer.echo(f"{f.ref}: [{f.check}] {f.message}" + (f"  ({f.severity})" if f.severity != "finding" else ""))
        typer.echo(f"{len(findings)} finding(s)")
    if VAL.blocking(findings):
        raise ValidationFindings(f"{len(VAL.blocking(findings))} finding(s)") if not json_out else typer.Exit(4)
