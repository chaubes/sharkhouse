"""sharkhouse CLI.

Phase 1 commands:
    sharkhouse pitch submit --from FILE     # POST a pitch and pretty-print result
    sharkhouse health                       # ping orchestrator + every investor

The CLI runs on the host (outside compose). By default it talks to
http://localhost:8000 (the host-mapped orchestrator port). Override with
``--orchestrator-url`` or ``ORCHESTRATOR_PUBLIC_URL`` env var.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import typer
from rich.console import Console
from rich.json import JSON
from rich.panel import Panel
from rich.table import Table

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

app = typer.Typer(help="sharkhouse — pitch your startup to five AI investor sharks.")
pitch_app = typer.Typer(help="Submit and inspect pitches.")
app.add_typer(pitch_app, name="pitch")

console = Console()


def _default_url() -> str:
    """CLI runs on the host — pick the host-mapped URL, not the compose-internal one."""
    return os.environ.get(
        "ORCHESTRATOR_PUBLIC_URL",
        os.environ.get("NEXT_PUBLIC_ORCHESTRATOR_URL", "http://localhost:8000"),
    )


@app.command()
def health(
    orchestrator_url: str = typer.Option(None, "--orchestrator-url", "-u"),
) -> None:
    """Check the orchestrator is reachable."""
    url = orchestrator_url or _default_url()
    try:
        resp = httpx.get(f"{url.rstrip('/')}/health", timeout=5.0)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        console.print(f"[red]ERROR:[/red] orchestrator unreachable at {url}: {exc}")
        raise typer.Exit(1) from exc
    console.print(f"[green]OK[/green] {url}: {resp.json()}")


@pitch_app.command("submit")
def pitch_submit(
    pitch_file: Path = typer.Option(
        None, "--from", "-f", help="Read pitch text from a file."
    ),
    pitch_inline: str = typer.Option(
        None, "--text", "-t", help="Inline pitch text."
    ),
    title: str = typer.Option(None, "--title", help="Optional pitch title."),
    orchestrator_url: str = typer.Option(None, "--orchestrator-url", "-u"),
    show_raw: bool = typer.Option(False, "--raw", help="Dump raw JSON instead of formatted."),
) -> None:
    """Submit a pitch and pretty-print the assessment."""
    if pitch_file is None and pitch_inline is None:
        console.print("[red]ERROR:[/red] pass --from FILE or --text TEXT")
        raise typer.Exit(2)

    pitch = pitch_inline if pitch_inline is not None else pitch_file.read_text().strip()
    if not pitch:
        console.print("[red]ERROR:[/red] pitch is empty")
        raise typer.Exit(2)

    url = orchestrator_url or _default_url()
    payload = {"pitch": pitch}
    if title:
        payload["title"] = title

    console.print(f"[dim]→ POST {url}/api/pitches  ({len(pitch)} chars)[/dim]")
    try:
        resp = httpx.post(
            f"{url.rstrip('/')}/api/pitches", json=payload, timeout=120.0
        )
    except httpx.HTTPError as exc:
        console.print(f"[red]ERROR:[/red] orchestrator unreachable: {exc}")
        raise typer.Exit(1) from exc

    if resp.status_code != 200:
        console.print(f"[red]HTTP {resp.status_code}:[/red] {resp.text}")
        raise typer.Exit(1)

    body = resp.json()
    if show_raw:
        console.print(JSON.from_data(body))
        return

    _render_assessments(body)


def _render_assessments(body: dict) -> None:
    debate_id = body["debate_id"]
    status = body["status"]
    console.print(
        Panel(
            f"[bold]debate_id[/bold] {debate_id}\n[bold]status[/bold] {status}",
            title="sharkhouse debate",
            expand=False,
        )
    )
    for investor_id, assessment in body.get("assessments", {}).items():
        # Withdrawn investor — render a slim panel so the user can see who
        # dropped out without crowding the screen.
        if assessment.get("status") == "withdrew":
            console.print(
                Panel(
                    f"[dim]withdrew: {assessment.get('error', 'no detail')}[/dim]",
                    title=f"[bold yellow]{investor_id}[/bold yellow]",
                    expand=True,
                )
            )
            continue

        position = assessment.get("position", "?")
        confidence = assessment.get("confidence", 0.0)
        colour = {"invest": "green", "pass": "red", "revise": "yellow"}.get(
            position, "white"
        )

        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_row(
            "[bold]position[/bold]",
            f"[{colour}]{position.upper()}[/{colour}] @ {confidence:.2f}",
        )
        if assessment.get("top_concerns"):
            table.add_row(
                "[bold]concerns[/bold]",
                "\n".join(f"  • {c}" for c in assessment["top_concerns"]),
            )
        if assessment.get("top_strengths"):
            table.add_row(
                "[bold]strengths[/bold]",
                "\n".join(f"  • {s}" for s in assessment["top_strengths"]),
            )
        if assessment.get("reasoning"):
            table.add_row("[bold]reasoning[/bold]", assessment["reasoning"])

        console.print(
            Panel(table, title=f"[bold]{investor_id}[/bold]", expand=True)
        )


def main() -> int:
    try:
        app()
        return 0
    except SystemExit as exc:
        return int(exc.code or 0)


if __name__ == "__main__":
    sys.exit(main())
