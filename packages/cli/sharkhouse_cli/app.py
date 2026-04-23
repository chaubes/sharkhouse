"""sharkhouse CLI.

Phase 4 commands:
    sharkhouse pitch submit --from FILE     # full 4-phase debate, rendered
    sharkhouse health                       # ping orchestrator

The CLI runs on the host (outside compose). By default it talks to
http://localhost:8000 (the host-mapped orchestrator port). Override with
``--orchestrator-url`` or ``ORCHESTRATOR_PUBLIC_URL`` env var.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import httpx
import typer
from rich.console import Console
from rich.json import JSON
from rich.panel import Panel
from rich.rule import Rule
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

POSITION_COLOUR = {"invest": "green", "pass": "red", "revise": "yellow"}


def _default_url() -> str:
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
    pitch_file: Path = typer.Option(None, "--from", "-f", help="Read pitch text from a file."),
    pitch_inline: str = typer.Option(None, "--text", "-t", help="Inline pitch text."),
    title: str = typer.Option(None, "--title", help="Optional pitch title."),
    orchestrator_url: str = typer.Option(None, "--orchestrator-url", "-u"),
    show_raw: bool = typer.Option(False, "--raw", help="Dump raw JSON instead of formatted."),
) -> None:
    """Submit a pitch and render the 4-phase debate."""
    if pitch_file is None and pitch_inline is None:
        console.print("[red]ERROR:[/red] pass --from FILE or --text TEXT")
        raise typer.Exit(2)

    pitch = pitch_inline if pitch_inline is not None else pitch_file.read_text().strip()
    if not pitch:
        console.print("[red]ERROR:[/red] pitch is empty")
        raise typer.Exit(2)

    url = orchestrator_url or _default_url()
    payload: dict[str, Any] = {"pitch": pitch}
    if title:
        payload["title"] = title

    console.print(f"[dim]→ POST {url}/api/pitches  ({len(pitch)} chars)[/dim]")
    try:
        resp = httpx.post(
            f"{url.rstrip('/')}/api/pitches", json=payload, timeout=300.0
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

    _render_debate(body)


def _render_debate(body: dict[str, Any]) -> None:
    debate_id = body.get("debate_id", "?")
    status = body.get("status", "?")
    console.print(
        Panel(
            f"[bold]debate_id[/bold] {debate_id}\n[bold]status[/bold] {status}",
            title="sharkhouse debate",
            expand=False,
        )
    )

    # Phase 1 — opening assessments
    console.print(Rule("[bold cyan]Phase 1 — Opening Assessments[/bold cyan]"))
    for investor_id, assessment in body.get("assessments", {}).items():
        _render_opening(investor_id, assessment)

    # Phase 2 — peer debate turns
    peer_turns = body.get("peer_debate_turns", [])
    if peer_turns:
        console.print(Rule("[bold cyan]Phase 2 — Peer Debate[/bold cyan]"))
        _render_peer_turns(peer_turns)

    # Phase 3 — closings
    closings = body.get("closings", {})
    if closings:
        console.print(Rule("[bold cyan]Phase 3 — Closing Statements[/bold cyan]"))
        for investor_id, closing in closings.items():
            _render_closing(investor_id, closing, body.get("assessments", {}).get(investor_id))

    # Phase 4 — verdict
    verdict = body.get("verdict")
    if verdict:
        console.print(Rule("[bold magenta]Phase 4 — Verdict[/bold magenta]"))
        _render_verdict(verdict)


def _render_opening(investor_id: str, assessment: dict[str, Any]) -> None:
    if assessment.get("status") == "withdrew":
        console.print(
            Panel(
                f"[dim]withdrew: {assessment.get('error', 'no detail')}[/dim]",
                title=f"[bold yellow]{investor_id}[/bold yellow]",
                expand=True,
            )
        )
        return

    position = assessment.get("position", "?")
    confidence = assessment.get("confidence", 0.0)
    colour = POSITION_COLOUR.get(position, "white")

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
    console.print(Panel(table, title=f"[bold]{investor_id}[/bold]", expand=True))


def _render_peer_turns(turns: list[dict[str, Any]]) -> None:
    """Render each peer turn as a directional arrow + colour-coded panel."""
    for i, turn in enumerate(turns, start=1):
        if "challenger_id" in turn:
            speaker = turn["challenger_id"]
            target = turn.get("target_id", "?")
            kind = "challenge"
            colour = "bright_red"
        elif "responder_id" in turn:
            speaker = turn["responder_id"]
            target = turn.get("responding_to", "?")
            change = turn.get("position_change", "hold")
            kind = f"respond ({change})"
            change_colours = {
                "hold": "white",
                "soften": "yellow",
                "harden": "bright_blue",
                "flip": "bright_magenta",
            }
            colour = change_colours.get(change, "white")
        else:
            speaker = "?"
            target = "?"
            kind = "unknown"
            colour = "white"

        header = f"[bold {colour}]{speaker}[/bold {colour}] → [bold]{target}[/bold]   [dim]turn {i} · {kind}[/dim]"

        body_lines: list[str] = []
        if turn.get("attack_points"):
            body_lines.append(
                "[bold]attack:[/bold]\n" + "\n".join(f"  • {a}" for a in turn["attack_points"])
            )
        if turn.get("narrative"):
            body_lines.append(turn["narrative"])
        body = "\n\n".join(body_lines) if body_lines else "(no narrative)"
        console.print(Panel(body, title=header, expand=True))


def _render_closing(investor_id: str, closing: dict[str, Any], opening: dict[str, Any] | None) -> None:
    if not isinstance(closing, dict) or closing.get("status") == "withdrew":
        console.print(
            Panel(
                f"[dim]withdrew: {closing.get('error', 'no detail') if isinstance(closing, dict) else 'unknown'}[/dim]",
                title=f"[bold yellow]{investor_id}[/bold yellow]",
                expand=True,
            )
        )
        return

    final_position = closing.get("final_position", "?")
    confidence = closing.get("confidence", 0.0)
    delta = closing.get("final_confidence_delta", 0.0)
    colour = POSITION_COLOUR.get(final_position, "white")

    delta_str = f"{delta:+.2f}"
    delta_colour = "green" if delta > 0.05 else ("red" if delta < -0.05 else "white")

    open_pos = (opening or {}).get("position", "?") if opening else "?"
    if final_position == open_pos:
        moved = "  [dim](unchanged)[/dim]"
    else:
        moved = f"  [bold yellow](moved from {open_pos})[/bold yellow]"

    table = Table(show_header=False, box=None, padding=(0, 1))
    table.add_row(
        "[bold]final[/bold]",
        f"[{colour}]{final_position.upper()}[/{colour}] @ {confidence:.2f}{moved}",
    )
    table.add_row(
        "[bold]Δconfidence[/bold]",
        f"[{delta_colour}]{delta_str}[/{delta_colour}]",
    )
    if closing.get("narrative"):
        table.add_row("[bold]closing[/bold]", closing["narrative"])
    console.print(Panel(table, title=f"[bold]{investor_id}[/bold]", expand=True))


def _render_verdict(verdict: dict[str, Any]) -> None:
    if not isinstance(verdict, dict) or verdict.get("status") == "failed":
        err = verdict.get("error", "?") if isinstance(verdict, dict) else str(verdict)
        console.print(
            Panel(
                f"[dim red]verdict synthesis failed: {err}[/dim red]",
                title="[bold]The Chair[/bold]",
                expand=True,
            )
        )
        return

    rolling = verdict.get("verdict", "?")
    colour = POSITION_COLOUR.get(rolling, "white")
    consensus = verdict.get("consensus_strength", 0.0)
    headline = verdict.get("shareable_headline", "")

    header_lines = [
        f"[bold {colour}]{rolling.upper()}[/bold {colour}]   [dim]consensus[/dim] {consensus:.2f}",
    ]
    if headline:
        header_lines.append(f"[italic]{headline}[/italic]")
    body_lines = ["\n".join(header_lines)]

    if verdict.get("summary"):
        body_lines.append(verdict["summary"])
    if verdict.get("notable_moments"):
        body_lines.append(
            "[bold]notable moments[/bold]\n"
            + "\n".join(f"  • {m}" for m in verdict["notable_moments"])
        )

    console.print(
        Panel("\n\n".join(body_lines), title="[bold]The Chair[/bold]", expand=True)
    )


def main() -> int:
    try:
        app()
        return 0
    except SystemExit as exc:
        return int(exc.code or 0)


if __name__ == "__main__":
    sys.exit(main())
