r"""The free verification rehearsal: a scripted run in which a check must fail.

Issues #1151, #969, #970 and #971 (modularization steps 34.3 and 36 to 38).
The only end-to-end check of verification used to be a two-hour paid run, and
the one we made (2026-12-22) passed every check without testing anything. This
runs the real launcher (``runners/run_experiment.py --seed``) against a real
kernel with the model off, with two sessions played by the scripted builder
(``runners/scripted_builder.py``, harness ``scripted``) and the real verifier
from painted-porch/marcus-software. The counter card's first attempt is broken
on purpose (``scripted_plan.json``): its check must fail, the card must come
back, and its second attempt must pass. The README's builder forgets to commit
the first time, so its check must send it back too, and the files must be
kept. At the end every card's work must be on ``main``, and the broken attempt
must never have been there: only the verifier puts work on ``main``. The
verifier also reviews the code (#975), with a stand-in for Claude Code
(``claude_stand_in.py``) that finds a fault in the finished counter: its own
test passes, so the fault must be in the evidence and the card must pass. The
app's first attempt passes its own tests and crashes when it is started; the
verifier starts it with the command its builder reported (#981), so its check
must send it back. It
costs nothing and takes a few minutes.

It needs ``tmux``, a kernel interpreter with ``marcus_toolkit`` and ``yaml``
(the rehearsal environment), an interpreter with marcus-software installed for
the verifier, and an interpreter with ``pytest`` for the check command.

Usage::

    python dev-tools/experiments/rehearsals/verification/run.py \\
        --out <folder> --verifier-python <marcus-software python> \\
        --check-python <python with pytest> [--checks-always-pass | --no-commands]

``--checks-always-pass`` replaces the check command with ``true`` and turns the
review off: the run must then FAIL its own check that the broken counter was
caught, which shows the judge can tell a check that tests nothing.
``--no-commands`` names no check command at all, as a run with no
``verification`` commands does: the review then runs the counter's own test,
and that alone must catch the broken attempt.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sqlite3
import subprocess  # nosec B404 - the rehearsal's own git, launcher and server
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parents[3]
RUNNERS = CHECKOUT / "dev-tools" / "experiments" / "runners"
PROVIDER_KEYS = ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "OPENAI_API_KEY")
BROKEN_CARD = "counter"
#: The card whose first attempt is written and never committed.
FORGETFUL_CARD = "readme"
#: The card whose first attempt passes its tests and crashes when started.
PRODUCT_CARD = "app"
#: Where the session script keeps what a builder left uncommitted.
LEFTOVER_REFS = "refs/marcus/leftover"
#: Where the session script names the commit each card starts from.
START_REFS = "refs/marcus/start"
#: Each seeded card, and the check the kernel writes after it.
CHECK_AFTER = {
    "parser": "verify",
    "counter": "verify",
    "app": "verify-product",
    "readme": "verify-documentation",
}
#: The evidence key each check card names its card by. The handoff is
#: cumulative, so a verify-product card carries an upstream implement_card too.
CARD_KEY = {
    "verify": "implement_card",
    "verify-product": "integration_card",
    "verify-documentation": "documentation_card",
}
#: What marks the counter's broken first attempt in its file.
BROKEN_MARK = "broken on purpose"
#: The folder, in the run's, where the stand-in keeps each question.
QUESTIONS = "questions"
RUN_TIMEOUT_SECONDS = 900


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(  # nosec B603 B607
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _file_at(repo: Path, commit: str, path: str) -> Optional[str]:
    """Return a file's text at a commit, or None when it is not there."""
    shown = subprocess.run(  # nosec B603 B607
        ["git", "-C", str(repo), "show", f"{commit}:{path}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return shown.stdout if shown.returncode == 0 else None


def missing_from_main(
    plan: Mapping[str, Sequence[Mapping[str, Any]]],
    attempts: Mapping[str, int],
    on_main: Callable[[str], Optional[str]],
) -> List[str]:
    """
    Name each planned file whose last attempt is not what ``main`` holds.

    Parameters
    ----------
    plan : Mapping[str, Sequence[Mapping[str, Any]]]
        The scripted plan's cards: each attempt's ``files``.
    attempts : Mapping[str, int]
        How often each card was built, by name.
    on_main : Callable[[str], Optional[str]]
        A file's text on ``main``, or None when it is not there.

    Returns
    -------
    List[str]
        ``"<card>: <path>"`` for each such file; empty when all landed.
    """
    missing: List[str] = []
    for card, tries in plan.items():
        last = tries[min(max(attempts.get(card, 1), 1), len(tries)) - 1]
        missing += [
            f"{card}: {path}"
            for path, text in last["files"].items()
            if on_main(path) != text
        ]
    return missing


def _experiment(
    out: Path,
    project: str,
    verifier_python: str,
    check_command: Optional[str],
    review: bool = True,
) -> Path:
    """Write the experiment folder and the project's starting repository."""
    import yaml

    experiment = out / "experiment"
    experiment.mkdir(parents=True)
    (experiment / "project_spec.md").write_text(
        "A command-line tool that counts comma-separated parts.\n"
    )
    agents = [
        {
            "id": f"scripted_{i}",
            "name": f"Scripted {i}",
            "role": "full-stack",
            "skills": ["python"],
        }
        for i in (1, 2)
    ]
    (experiment / "config.yaml").write_text(
        yaml.dump(
            {
                "project_name": project,
                "project_spec_file": "project_spec.md",
                "sessions": 2,
                "harness": "scripted",
                "project_options": {"provider": "sqlite", "mode": "new_project"},
                "agents": agents,
                "verification": {
                    **({"commands": [check_command]} if check_command else {}),
                    "python": verifier_python,
                    "review": review,
                },
            }
        )
    )
    (experiment / "scripted_plan.json").write_text(
        (HERE / "scripted_plan.json").read_text()
    )
    # The project starts as a new app does, with a placeholder and no test:
    # the launcher must accept that once (#1168) and test every card after.
    repo = experiment / "implementation"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "rehearsal")
    _git(repo, "config", "user.email", "rehearsal@example.invalid")
    (repo / "app.py").write_text("# placeholder: the command line\n")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-q", "-m", "start")
    return experiment


def _stand_in(out: Path) -> Path:
    """Put the stand-in for Claude Code in the run's folder; return its folder.

    A tmux window does not get this process's environment, so the copy is told
    in its own first lines where to keep the questions.
    """
    folder = out / "bin"
    folder.mkdir()
    program = folder / "claude"
    real = shlex.join([sys.executable, str(HERE / "claude_stand_in.py")])
    program.write_text(
        "#!/bin/sh\n"
        f"export REHEARSAL_QUESTIONS={shlex.quote(str(out / QUESTIONS))}\n"
        f'exec {real} "$@"\n'
    )
    program.chmod(0o755)
    return folder


def _judge(
    experiment: Path,
    data: Path,
    server_log: Path,
    seconds: float,
    commands: bool = True,
) -> List[Dict[str, Any]]:
    """Score the run from its board, the verifier's log, the counts and ``main``.

    ``commands`` is False for a run with no check command, in which the
    counter's own test, run by the review, has to catch its broken attempt.
    """
    checks: List[Dict[str, Any]] = []

    def check(name: str, got: Any, want: Any) -> None:
        checks.append({"check": name, "ok": got == want, "got": got, "want": want})

    info_file = experiment / "project_info.json"
    if not info_file.exists():
        check("0. the launcher made the project (see launcher.out)", False, True)
        return checks
    from marcus_toolkit import server as kernel_server

    info = json.loads(info_file.read_text())
    with sqlite3.connect(f"file:{data / 'kanban.db'}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT id, name, task_type, status, assigned_to, inputs FROM tasks"
            " WHERE project_id = ?",
            (info["project_id"],),
        ).fetchall()
    cards = {
        r[0]: {
            "name": r[1],
            "type": r[2],
            "status": r[3],
            "holder": r[4],
            "inputs": json.loads(r[5] or "{}"),
        }
        for r in rows
    }
    checks_of = {
        c["inputs"].get(CARD_KEY[c["type"]]): cid
        for cid, c in cards.items()
        if c["type"] in CARD_KEY
    }
    log = experiment / "logs" / "verifier.log"
    outcomes = [
        json.loads(x)
        for x in (log.read_text().splitlines() if log.exists() else [])
        if x.startswith("{")
    ]
    counts = (
        json.loads((experiment / "scripted_state.json").read_text())
        if (experiment / "scripted_state.json").exists()
        else {}
    )
    check(
        "1. every card is done", sorted({c["status"] for c in cards.values()}), ["done"]
    )
    check(
        "2. a check after each builder's card, of the right type",
        {k: cards.get(checks_of.get(k, ""), {}).get("type") for k in CHECK_AFTER},
        CHECK_AFTER,
    )
    counter_check = checks_of.get(BROKEN_CARD)
    check(
        "3. the counter's check rejected the broken work, then passed the fixed work",
        [o.get("status") for o in outcomes if o.get("card") == counter_check],
        ["rejected", "passed"],
    )
    check(
        "4. the counter, the app and the README were built twice, the parser once",
        {k: counts.get(k) for k in CHECK_AFTER},
        {"parser": 1, "counter": 2, "app": 2, "readme": 2},
    )
    check(
        "5. every check card was closed by the verifier and no builder",
        sorted({str(cards[c]["holder"]).split("-")[0] for c in checks_of.values()}),
        ["verifier"],
    )
    check(
        "6. the verifier went home when the board drained",
        (outcomes[-1].get("status") if outcomes else None),
        "drained",
    )
    check(
        "7. requests to a model vendor in the server log",
        kernel_server.model_calls_in_log(server_log),
        0,
    )
    check(
        "8. the run finished in under 15 minutes", seconds < RUN_TIMEOUT_SECONDS, True
    )
    repo = experiment / "implementation"
    plan = json.loads((experiment / "scripted_plan.json").read_text())["cards"]
    check(
        "9. every card's work is on main at the end",
        missing_from_main(
            plan,
            {c["name"]: counts.get(cid, 0) for cid, c in cards.items()},
            lambda path: _file_at(repo, "main", path),
        ),
        [],
    )
    history = _git(repo, "log", "--format=%H", "main").split()
    check(
        "10. the broken counter was never on main",
        any(
            BROKEN_MARK in (_file_at(repo, commit, "counter.py") or "")
            for commit in history
        ),
        False,
    )
    readme_check = [
        o for o in outcomes if o.get("card") == checks_of.get(FORGETFUL_CARD)
    ]
    check(
        "11. the README with nothing committed was sent back, then passed",
        [
            (o.get("status"), "no commits" in json.dumps(o.get("detail")))
            for o in readme_check
        ],
        [("rejected", True), ("passed", False)],
    )
    kept = _git(repo, "for-each-ref", "--format=%(refname)", LEFTOVER_REFS).split()
    written = plan[cards.get(FORGETFUL_CARD, {}).get("name", "")][0]["files"]
    check(
        "12. the uncommitted README was kept",
        [{path: _file_at(repo, ref, path) for path in written} for ref in kept],
        [written],
    )
    starts = _git(repo, "for-each-ref", "--format=%(objectname)", START_REFS).split()
    measured = [
        (o.get("detail") or {}).get("baseline")
        for o in outcomes
        if o.get("status") in ("passed", "rejected")
    ]
    check(
        "13. every check measured the work from a start the launcher recorded, and "
        "the kernel named none",
        (
            bool(measured) and all(start in starts for start in measured),
            [
                k
                for c in cards.values()
                for k in c["inputs"]
                if k.startswith("baseline_commit.")
            ],
        ),
        (True, []),
    )
    said = experiment / "logs" / "runner.log"
    check(
        "14. the launcher said the new project has no tests"
        + ("" if commands else ", or had no command to try"),
        "found no tests on main" in (said.read_text() if said.exists() else ""),
        commands,
    )
    passed = {
        o.get("card"): (o.get("detail") or {}).get("review") or {}
        for o in outcomes
        if o.get("status") == "passed"
    }
    check(
        "15. the parser and the counter were reviewed; the fault found in the counter "
        "is kept, and its passing test decided",
        {
            card: (
                passed.get(checks_of.get(card), {}).get("result"),
                passed.get(checks_of.get(card), {}).get("tests"),
                len(passed.get(checks_of.get(card), {}).get("faults", [])),
            )
            for card in ("parser", BROKEN_CARD)
        },
        {"parser": ("clear", "passed", 0), BROKEN_CARD: ("objected", "passed", 1)},
    )
    questions = experiment.parent / QUESTIONS
    check(
        "16. the stand-in for the model was asked twice, and nobody else",
        len(list(questions.glob("*.txt"))),
        2,
    )
    app = next(a["start_command"] for a in plan[cards[PRODUCT_CARD]["name"]])
    check(
        "17. the app that passed its tests and did not start was sent back, then "
        "passed",
        [
            (
                o.get("status"),
                [
                    c["exit_code"]
                    for c in (o.get("detail") or {}).get("checks", [])
                    if c["command"] == app
                ],
                [
                    c["exit_code"]
                    for c in (o.get("detail") or {}).get("checks", [])
                    if c["command"] != app
                ],
            )
            for o in outcomes
            if o.get("card") == checks_of.get(PRODUCT_CARD)
        ],
        [("rejected", [1], [0] * commands), ("passed", [0], [0] * commands)],
    )
    # Read from the outcomes and not from the wanted result, so that this holds
    # for a run whose check command tests nothing as well.
    came_to = experiment / "result.json"
    verdict = json.loads(came_to.read_text()) if came_to.exists() else {}
    check(
        "18. the launcher calls the run a success, names the work that was sent "
        "back, and says how the verifier started the product",
        (
            verdict.get("result"),
            sorted(s["card"] for s in verdict.get("sent_back", [])),
            verdict.get("product_started"),
        ),
        (
            "success",
            sorted(
                cards[cards[o["card"]]["inputs"][CARD_KEY[cards[o["card"]]["type"]]]][
                    "name"
                ]
                for o in outcomes
                if o.get("status") == "rejected"
            ),
            [app],
        ),
    )
    return checks


def _absolute(program: str) -> str:
    """Return a program's path made absolute, or a bare name left for ``PATH``.

    A link is not followed: a virtual environment's ``python`` is a link, and
    its target has none of the environment's packages.
    """
    return os.path.abspath(program) if os.sep in program else program


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """
    Read the command line, with every path made absolute.

    The launcher runs from its own folder and the check command from a
    checkout, so a relative path would name another place there (Codex P2 on
    #1155).

    Parameters
    ----------
    argv : Optional[Sequence[str]]
        The arguments; ``sys.argv`` by default.

    Returns
    -------
    argparse.Namespace
        ``out``, ``verifier_python``, ``check_python``, ``checks_always_pass``,
        ``no_commands``.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--verifier-python", required=True)
    parser.add_argument("--check-python", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--checks-always-pass", action="store_true")
    mode.add_argument("--no-commands", action="store_true")
    args = parser.parse_args(argv)
    args.out = Path(os.path.abspath(args.out))
    args.verifier_python = _absolute(args.verifier_python)
    args.check_python = _absolute(args.check_python)
    return args


def main() -> int:
    """Run the rehearsal and print its result."""
    args = parse_args()
    from marcus_toolkit import server as kernel_server

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = args.out / f"run.{stamp}"
    # The launcher names its tmux session after the project, so two
    # rehearsals at once must not share a name.
    project = f"verification-rehearsal-{stamp}"
    command: Optional[str] = (
        f"{shlex.quote(args.check_python)} -m pytest -q -p no:cacheprovider"
    )
    if args.checks_always_pass:
        command = "true"
    elif args.no_commands:
        command = None
    experiment = _experiment(
        out,
        project,
        args.verifier_python,
        command,
        review=not args.checks_always_pass,
    )
    data = out / "data"
    config = out / "config_marcus.json"
    port = kernel_server.free_port()
    kernel_server.write_config(
        config, port=port, project_name=project, sqlite_db_path=data / "kanban.db"
    )
    server = kernel_server.ServerUnderTest(
        CHECKOUT, data, config, port, out / "server.log", python=sys.executable
    )
    server.start(wait_seconds=120)
    started = time.monotonic()
    try:
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in PROVIDER_KEYS and k != "PYTHONPATH"
        }
        env["MARCUS_URL"] = server.url.rstrip("/")
        # The stand-in for Claude Code comes first on the PATH, which the
        # launcher hands to the verifier.
        env["PATH"] = os.pathsep.join([str(_stand_in(out)), env["PATH"]])
        with open(out / "launcher.out", "w") as launcher_out:
            launcher = subprocess.Popen(  # nosec B603
                [
                    sys.executable,
                    str(RUNNERS / "run_experiment.py"),
                    str(experiment),
                    "--seed",
                    str(HERE / "seeds.yaml"),
                ],
                cwd=RUNNERS,
                env=env,
                stdout=launcher_out,
                stderr=subprocess.STDOUT,
            )
            try:
                launcher_exit = launcher.wait(timeout=RUN_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                # A stuck run is a failed run: stop it and judge what it left.
                launcher.kill()
                launcher.wait()
                launcher_exit = None
    finally:
        seconds = time.monotonic() - started
        subprocess.run(  # nosec B603 B607 - this run's own tmux session, if left
            ["tmux", "kill-session", "-t", f"marcus_{project}"],
            capture_output=True,
            check=False,
        )
        server.stop()
    checks = _judge(
        experiment, data, out / "server.log", seconds, commands=not args.no_commands
    )
    for c in checks:
        print(
            ("PASS" if c["ok"] else "FAIL"),
            c["check"],
            "| got",
            c["got"],
            "| want",
            c["want"],
        )
    passed = sum(c["ok"] for c in checks)
    result = {
        "launcher_exit": launcher_exit,
        "seconds": round(seconds),
        "checks": checks,
        "checks_always_pass": args.checks_always_pass,
        "no_commands": args.no_commands,
    }
    (out / "result.json").write_text(json.dumps(result, indent=1, default=str))
    print(
        f"RESULT: {passed} of {len(checks)} checks passed in {seconds:.0f} s"
        f" | launcher exit {launcher_exit} | {out}"
    )
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
