"""Running as a Home Assistant add-on: read the add-on's options, sync the house
config from its git repository, then serve, pulling the repository again every
``config_poll`` (the server reloads the config when its files change).

The Supervisor writes the options to ``/data/options.json``, maps the add-on's
config folder at ``/config`` and its private data at ``/data`` (included in
Home Assistant backups). The house config is either cloned from a git
repository into ``/config/house`` (with a read-only deploy key), or placed in
``/config`` by hand. The alert board and history live in ``/data``.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from mfdhome.config.schema import parse_duration

logger = logging.getLogger(__name__)

#: The container port displays connect to; Home Assistant maps it to a host port.
PORT = 8099
#: Where a cloned config repository is checked out, inside the config folder.
CHECKOUT = "house"
#: How often the repository is pulled by default.
DEFAULT_POLL = timedelta(minutes=5)
#: The longest a git command may take: a dead network must not stall the pulls.
GIT_TIMEOUT = 120.0


@dataclass(frozen=True)
class AddonOptions:
    """The add-on's options, as set in Home Assistant.

    ``config_repo`` is the house config's git URL (``git@github.com:me/house.git``),
    or empty to use the config folder as is. ``config_path`` is the config
    directory inside the repository. ``deploy_key`` is a private key with read
    access to it. ``display_token`` gates the display URLs. ``config_poll`` is how
    often the repository is pulled while serving (zero: only at start).
    """

    config_repo: str = ""
    config_branch: str = "main"
    config_path: str = "config"
    deploy_key: str = ""
    display_token: str = ""
    config_poll: timedelta = DEFAULT_POLL


def read_options(path: Path) -> AddonOptions:
    """Read the Supervisor's options file. The deploy key may be one string or a list
    of lines (Home Assistant's option fields are single-line)."""
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    key = raw.get("deploy_key") or ""
    if isinstance(key, list):
        key = "\n".join(str(line) for line in key)
    poll = parse_duration(raw.get("config_poll") or DEFAULT_POLL)
    if poll is None:
        logger.warning("config_poll %r is not a duration; using 5m", raw.get("config_poll"))
        poll = DEFAULT_POLL
    return AddonOptions(
        config_repo=str(raw.get("config_repo") or "").strip(),
        config_branch=str(raw.get("config_branch") or "main").strip(),
        config_path=str(raw.get("config_path", "config") or "").strip().strip("/"),
        deploy_key=str(key).strip(),
        display_token=str(raw.get("display_token") or ""),
        config_poll=poll,
    )


def git_environment(options: AddonOptions, data_dir: Path) -> dict[str, str]:
    """The environment for git: ssh with the deploy key (written to ``data_dir`` for
    the owner only) and a known-hosts file kept there, trusting a host on first
    use. The key never appears on a command line or in the checkout's config."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if not options.deploy_key:
        return env
    key_file = data_dir / "deploy_key"
    descriptor = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as out:
        out.write(options.deploy_key + "\n")  # OpenSSH needs the final newline
    known_hosts = data_dir / "known_hosts"
    # Batch mode and timeouts: an unreachable host fails a pull instead of stalling it.
    env["GIT_SSH_COMMAND"] = (
        f"ssh -i {key_file} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new "
        f"-o UserKnownHostsFile={known_hosts} -o BatchMode=yes -o ConnectTimeout=20 "
        "-o ServerAliveInterval=15 -o ServerAliveCountMax=2"
    )
    return env


def _git(args: list[str], env: dict[str, str]) -> str:
    done = subprocess.run(
        ["git", *args], env=env, check=True, capture_output=True, text=True, timeout=GIT_TIMEOUT
    )
    return done.stdout.strip()


def _reason(exc: Exception) -> str:
    """One line on why git failed."""
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"no answer within {exc.timeout:.0f} s"
    stderr = exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
    return ((stderr or "").strip().splitlines() or ["git failed"])[-1]


#: What a failed pull raises: git's own error, a timeout, git missing.
GIT_ERRORS = (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError)


class ConfigRepo:
    """The house config's checkout of ``config_repo`` in ``config_dir/house``."""

    def __init__(self, options: AddonOptions, config_dir: Path, data_dir: Path) -> None:
        self.options = options
        self.checkout = config_dir / CHECKOUT
        self.env = git_environment(options, data_dir)
        self.failing = False

    @property
    def config(self) -> Path:
        """The config directory inside the checkout."""
        path = self.options.config_path
        return self.checkout / path if path else self.checkout

    def update(self) -> bool:
        """Clone the branch, or fetch it and reset to it (discarding local edits).
        An existing checkout follows a changed ``config_repo``.
        Returns whether the checkout moved; raises one of ``GIT_ERRORS``."""
        repo, branch, git = self.options.config_repo, self.options.config_branch, self.checkout
        if not (git / ".git").is_dir():
            _git(["clone", "--depth", "1", "--branch", branch, repo, str(git)], self.env)
            return True
        if _git(["-C", str(git), "remote", "get-url", "origin"], self.env) != repo:
            _git(["-C", str(git), "remote", "set-url", "origin", repo], self.env)
            logger.info("config repository is now %s", repo)
        _git(["-C", str(git), "fetch", "--depth", "1", "origin", branch], self.env)
        head, fetched = _git(["-C", str(git), "rev-parse", "HEAD", "FETCH_HEAD"], self.env).split()
        _git(["-C", str(git), "reset", "--hard", "FETCH_HEAD"], self.env)
        return head != fetched

    def pull(self) -> None:
        """Update the checkout while serving: a failure (no network, the host down)
        keeps the current copy and is logged once until a pull succeeds again."""
        try:
            moved = self.update()
        except GIT_ERRORS as exc:
            if not self.failing:
                logger.warning("could not pull the config (%s); retrying", _reason(exc))
            self.failing = True
            return
        if self.failing:
            logger.info("config repository reachable again")
        self.failing = False
        if moved:
            logger.info("config repository updated (%s)", self.options.config_branch)


def sync_config(
    options: AddonOptions, config_dir: Path, data_dir: Path
) -> tuple[Path, Callable[[], None] | None]:
    """The house config directory to serve, after bringing its repository up to date,
    and what pulls it again (``None`` without a repository).

    Without ``config_repo`` it's ``config_dir`` itself. Otherwise the branch is
    cloned (or fetched and reset) into ``config_dir/house``. If that fails, an
    earlier checkout is used, with a warning; with no checkout at all, the error
    is logged and the server starts without a config (showing why) while the
    pulls keep trying.
    """
    if not options.config_repo:
        logger.info("serving the config in %s", config_dir)
        return config_dir, None
    repo = ConfigRepo(options, config_dir, data_dir)
    try:
        repo.update()
        logger.info("config updated from %s (%s)", options.config_repo, options.config_branch)
    except GIT_ERRORS as exc:
        repo.failing = True  # a pull that fails the same way isn't logged again
        if (repo.checkout / ".git").is_dir():
            logger.warning("could not update the config (%s); serving the last copy", _reason(exc))
        else:
            logger.error("could not clone %s (%s); retrying", options.config_repo, _reason(exc))
    return repo.config, repo.pull


def serve_args(config: Path, data_dir: Path) -> list[str]:
    """The ``mfdhome`` arguments that serve ``config`` with state kept in ``data_dir``."""
    return [
        "serve",
        str(config),
        "--port",
        str(PORT),
        "--board",
        str(data_dir / "board.json"),
        "--history",
        str(data_dir / "history.jsonl"),
        "--events",
    ]
