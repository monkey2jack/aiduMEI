#!/usr/bin/env python3
"""Pin a delivery range to a live target branch, never an arbitrary local SHA."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
import re
import subprocess


class DeliveryScopeError(RuntimeError):
    """The live destination or local provenance could not be verified."""


_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_REMOTE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_REPOSITORY_ENV = frozenset((
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_OBJECT_DIRECTORY",
    "GIT_DIR", "GIT_WORK_TREE", "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE",
    "GIT_INDEX_FILE", "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE",
    "GIT_PREFIX", "GIT_SHALLOW_FILE", "GIT_COMMON_DIR", "GIT_NAMESPACE",
))
_LIVE_HELPER_ENV = frozenset((
    "MIRASIM_GIT_SESSION", "MIRASIM_GIT_HELPER_URL", "MIRASIM_GIT_SHARED",
))


def git_environment(*, live: bool = False) -> dict[str, str]:
    """Keep official command config and helper context only for live Git."""
    env = os.environ.copy()
    for key in list(env):
        command_config = (key in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")
                          or key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")))
        if key in _REPOSITORY_ENV or (not live and (command_config or key in _LIVE_HELPER_ENV)):
            env.pop(key)
    return env


def _git(repo: Path, *args: str, live: bool = False) -> bytes:
    try:
        result = subprocess.run(["git", *args], cwd=repo, env=git_environment(live=live), capture_output=True,
                                timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DeliveryScopeError("Destination verification unavailable") from exc
    if result.returncode:
        raise DeliveryScopeError("Destination verification unavailable")
    return result.stdout


def _remote(repo: Path, remote: str) -> None:
    if not _REMOTE.fullmatch(remote) or remote in (".", "..", "HEAD"):
        raise DeliveryScopeError("A configured remote name is required")
    _git(repo, "remote", "get-url", remote, live=True)


def _push_location(repo: Path, remote: str, location: str | None = None) -> str:
    _remote(repo, remote)
    urls = _git(repo, "remote", "get-url", "--push", "--all", remote, live=True).decode().splitlines()
    if not urls or any(not url or url.startswith("-") for url in urls):
        raise DeliveryScopeError("Destination push location is invalid")
    if location is None:
        if len(set(urls)) != 1:
            raise DeliveryScopeError("A unique actual push location is required")
        return urls[0]
    if location not in urls:
        raise DeliveryScopeError("Hook destination does not match configured push locations")
    return location


def live_remote_refs(repo: Path, remote: str,
                     location: str | None = None) -> dict[str, str]:
    """Read actual advertised refs; stale local tracking refs are not evidence."""
    target = _push_location(repo, remote, location)
    raw = _git(repo, "ls-remote", "--refs", target, live=True)
    refs: dict[str, str] = {}
    for line in raw.decode("ascii").splitlines():
        fields = line.split()
        if len(fields) != 2:
            raise DeliveryScopeError("Invalid destination ref listing")
        sha, ref = fields
        if (not _SHA.fullmatch(sha) or not ref.startswith("refs/")
                or ref in refs):
            raise DeliveryScopeError("Invalid destination ref listing")
        # Missing remote objects make the reachable set unknowable: stop rather
        # than silently ignore a ref or fall back to a local tracking cache.
        _git(repo, "cat-file", "-e", sha + "^{object}")
        refs[ref] = sha
    return refs


def resolve_delivery_base(repo: Path, remote: str, branch: str,
                          head: str = "HEAD") -> dict[str, str]:
    target = _push_location(repo, remote)
    if (not branch or branch.upper() == "HEAD" or _SHA.fullmatch(branch)
            or branch.startswith(("-", "refs/"))):
        raise DeliveryScopeError("A destination branch name is required")
    remote_ref = "refs/heads/" + branch
    _git(repo, "check-ref-format", remote_ref)
    tracking_ref = "refs/remotes/" + remote + "/" + branch
    # Exact ref, not rev-parse's ambiguous short-name or revision expressions.
    tracking = _git(repo, "show-ref", "--verify", "--hash", tracking_ref).decode("ascii").strip()
    listing = _git(repo, "ls-remote", "--exit-code", "--refs", target, remote_ref, live=True)
    rows = [row.split() for row in listing.decode("ascii").splitlines()]
    if (len(rows) != 1 or len(rows[0]) != 2 or rows[0][1] != remote_ref
            or not _SHA.fullmatch(rows[0][0]) or not _SHA.fullmatch(tracking)
            or rows[0][0] != tracking):
        raise DeliveryScopeError("Tracking ref does not match the live destination")
    sha = rows[0][0]
    if _git(repo, "cat-file", "-t", sha).strip() != b"commit":
        raise DeliveryScopeError("Destination branch is not a commit")
    _git(repo, "merge-base", "--is-ancestor", sha, head)
    return {"remote": remote, "branch": branch, "remote_ref": remote_ref,
            "tracking_ref": tracking_ref, "sha": sha,
            "push_location_sha256": hashlib.sha256(target.encode()).hexdigest(),
            "head": _git(repo, "rev-parse", "--verify", head + "^{commit}").decode("ascii").strip()}


def resolve_public_identity_base(repo: Path, tracking_ref: str) -> str:
    """Bind the independent public identity source to its live fetch branch."""
    prefix = "refs/remotes/"
    if not tracking_ref.startswith(prefix):
        raise DeliveryScopeError("An exact public remote-tracking ref is required")
    remote, separator, branch = tracking_ref[len(prefix):].partition("/")
    if not separator or not branch or branch.upper() == "HEAD":
        raise DeliveryScopeError("A public source branch is required")
    _remote(repo, remote)
    ref = "refs/heads/" + branch
    _git(repo, "check-ref-format", ref)
    locations = _git(repo, "remote", "get-url", "--all", remote, live=True).decode().splitlines()
    if len(set(locations)) != 1 or not locations[0] or locations[0].startswith("-"):
        raise DeliveryScopeError("A unique public source location is required")
    tracking = _git(repo, "show-ref", "--verify", "--hash", tracking_ref).decode("ascii").strip()
    rows = [line.split() for line in _git(
        repo, "ls-remote", "--exit-code", "--refs", locations[0], ref, live=True,
    ).decode("ascii").splitlines()]
    if (len(rows) != 1 or len(rows[0]) != 2 or rows[0][1] != ref
            or not _SHA.fullmatch(tracking) or rows[0][0] != tracking
            or _git(repo, "cat-file", "-t", tracking).strip() != b"commit"):
        raise DeliveryScopeError("Public tracking ref does not match its live source")
    return tracking


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    try:
        result = resolve_delivery_base(Path.cwd(), args.remote, args.branch)
        if args.receipt:
            args.receipt.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            args.receipt.chmod(0o600)
    except (DeliveryScopeError, OSError, UnicodeError):
        print("Delivery range unverifiable; stop", file=sys.stderr)
        return 2
    print(result["sha"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
