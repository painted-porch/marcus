"""Have marcus-software's planner turn a description into a project (issue #992).

Marcus itself takes a list of cards only. The planner is a program of its own;
it asks the language model that Marcus's configuration file names, writes the
designs and first files, and puts the cards on the board. It runs in whichever
interpreter has marcus-software installed, as the verifier does.
"""

import json
import subprocess  # nosec B404 - runs the planner, never a shell
from pathlib import Path
from typing import Any, Dict

from runners.verification import PLANNER_MODULE
from runners.worker_host import marcus_config_file

LOG_NAME = "planner.log"
#: What the planner was asked for, beside the description.
OPTIONS_NAME = "planner-options.json"


def log_file(folder: Path) -> Path:
    """Return where the planner's log goes, in the experiment's folder."""
    return Path(folder) / "logs" / LOG_NAME


def plan_project(
    python: str,
    url: str,
    name: str,
    root: Path,
    options: Dict[str, Any],
    spec: Path,
    folder: Path,
    timeout: float,
) -> Dict[str, Any]:
    """
    Plan a project and put it on the board.

    Parameters
    ----------
    python : str
        An interpreter that has marcus-software.
    url : str
        The Marcus server's MCP address.
    name : str
        The project's name.
    root : Path
        The folder agents build in.
    options : Dict[str, Any]
        The ``create_project`` options.
    spec : Path
        The file with the description.
    folder : Path
        The experiment's folder, for the options and the log.
    timeout : float
        Seconds it may take.

    Returns
    -------
    Dict[str, Any]
        Marcus's reply to the planner, or ``error``: what went wrong.
    """
    folder = Path(folder)
    options_file = folder / OPTIONS_NAME
    options_file.write_text(json.dumps(options, indent=2))
    log = log_file(folder)
    log.parent.mkdir(parents=True, exist_ok=True)
    command = [
        *(python, "-m", PLANNER_MODULE, "--url", url, "--name", name),
        *("--project-root", str(root), "--options", f"@{options_file}"),
    ]
    settings = marcus_config_file()
    if settings.exists():
        command += ["--config", str(settings.resolve())]
    command.append(f"@{Path(spec).resolve()}")
    try:
        with open(log, "w", encoding="utf-8") as out:
            planned = subprocess.run(  # nosec B603
                command,
                cwd=folder,
                stdout=subprocess.PIPE,
                stderr=out,
                text=True,
                check=False,
                timeout=timeout,
            )
        reply = json.loads(planned.stdout)
    except subprocess.TimeoutExpired:
        return {
            "error": f"the planner was stopped after {timeout:.0f} seconds; raise "
            "timeouts.project_creation in config.yaml for a large project"
        }
    except (OSError, ValueError) as error:
        return {"error": f"the planner gave no answer ({error}); see {log}"}
    return dict(reply) if isinstance(reply, dict) else {"error": str(reply)}
