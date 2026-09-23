"""AEP CLI entry point.

Commands:
  aep doctor       — verify proxy + Langfuse reachability (SDK-09)
  aep verify       — end-to-end synthetic task verification (SDK-10)
"""

import typer

app = typer.Typer(
    name="aep",
    help="Agent Economics Platform CLI",
    add_completion=False,
    invoke_without_command=True,
)


@app.callback()
def _root_callback(ctx: typer.Context):
    """Agent Economics Platform CLI.

    Commands:
      aep doctor       -- verify proxy + Langfuse reachability (SDK-09)
      aep verify       -- end-to-end synthetic task verification (SDK-10)
    """
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


# Register commands (added by Plan 06)
from ae.cli.doctor import doctor as _doctor_fn  # noqa: E402
from ae.cli.verify import verify as _verify_fn  # noqa: E402

app.command(name="doctor")(_doctor_fn)
app.command(name="verify")(_verify_fn)


def main():
    """Entry point registered in pyproject.toml [project.scripts]."""
    app()
