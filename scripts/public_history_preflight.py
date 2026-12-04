#!/usr/bin/env python3
"""Audit every reachable public ref, historical path and object without printing content.

Policy lives outside the repository in two owner-only files. The manifest contains
public_dataset_sha256, public_baseline_sha256, forbidden_sha256, and
forbidden_names (a list of private fixture basenames). This is a read-only preflight, never a
history writer. GitHub's read-only pull refs must be included in the local mirror
and handled separately from pushable heads/tags during cleanup.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

IDENTITY = b"monkey2jack <monkey2jack@users.noreply.github.com>"
DATASET = "benchmarks/regression_v3.json"


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.PIPE)


def private_policy(path: str, repo: Path) -> bytes:
    if not path:
        raise ValueError("required external policy is missing")
    p = Path(path).expanduser()
    if p.is_symlink() or not p.is_file():
        raise ValueError("policy must be a regular file, not a symlink")
    resolved = p.resolve()
    git_dir = Path(git(repo, "rev-parse", "--absolute-git-dir").decode().strip())
    if resolved.is_relative_to(repo.resolve()) or resolved.is_relative_to(git_dir):
        raise ValueError("policy must be outside the repository and its git directory")
    if stat.S_IMODE(p.stat().st_mode) != 0o600 or p.stat().st_uid != os.getuid():
        raise ValueError("policy must be owned by the caller with mode 0600")
    return p.read_bytes()


def read_object(proc: subprocess.Popen, oid: str) -> tuple[str, bytes]:
    proc.stdin.write(oid.encode() + b"\n")
    proc.stdin.flush()
    header = proc.stdout.readline().split()
    if len(header) != 3 or header[0].decode() != oid:
        raise ValueError("git object could not be read")
    size = int(header[2])
    data = proc.stdout.read(size)
    if len(data) != size or proc.stdout.read(1) != b"\n":
        raise ValueError("git object read was incomplete")
    return header[1].decode(), data


def audit(repo: Path, wordlist: str, manifest_path: str) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.release_scan import scan_bytes

    raw_words = private_policy(wordlist, repo)
    words = [line.strip().lower() for line in raw_words.splitlines()
             if line.strip() and not line.lstrip().startswith(b"#")]
    if not words:
        raise ValueError("wordlist is empty")
    raw_manifest = private_policy(manifest_path, repo)
    manifest = json.loads(raw_manifest)
    expected_dataset = manifest["public_dataset_sha256"]
    allowed_baselines = set(manifest["public_baseline_sha256"])
    forbidden = set(manifest["forbidden_sha256"])
    names = manifest["forbidden_names"]
    if not isinstance(names, list) or not names or any(
        not isinstance(name, str) or not name.strip() or name in {".", ".."}
        or any(ch in name for ch in ("/", "\\", "\x00"))
        for name in names
    ):
        raise ValueError("fixture manifest needs a nonempty list of forbidden basenames")
    forbidden_names = set(names)
    approved_synthetic_blobs = set(manifest.get("approved_synthetic_blob_sha256", []))
    hashes = {expected_dataset, *allowed_baselines, *forbidden}
    if not allowed_baselines or not forbidden or any(
        not isinstance(h, str) or len(h) != 64 or any(c not in "0123456789abcdef" for c in h)
        for h in hashes
    ):
        raise ValueError("fixture manifest needs valid public and private sha256 sets")
    if {expected_dataset, *allowed_baselines} & forbidden:
        raise ValueError("public fixtures must differ from every private fixture")

    refs = git(repo, "for-each-ref", "--format=%(refname)").decode().splitlines()
    commits = git(repo, "rev-list", "--all").decode().splitlines()
    if not refs or not commits:
        raise ValueError("empty repository is not a clean public history")
    issues: list[dict] = []
    generic_findings: dict[str, int] = {}
    generic_exemptions: dict[str, int] = {}
    paths_by_oid: dict[str, set[str]] = {}
    # ls-tree for each commit avoids rev-list --objects' single representative
    # path hiding a forbidden filename that shares a blob with another path.
    seen_trees = set()
    for commit in commits:
        tree = git(repo, "rev-parse", commit + "^{tree}").strip()
        if tree in seen_trees:
            continue
        seen_trees.add(tree)
        for entry in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0"):
            if not entry:
                continue
            meta, raw_path = entry.split(b"\t", 1)
            _, kind, oid = meta.split()
            path = raw_path.decode("utf-8", "surrogateescape")
            if Path(path).name in forbidden_names:
                issues.append({"code": "forbidden_historical_path", "commit": commit})
            if kind == b"blob":
                paths_by_oid.setdefault(oid.decode(), set()).add(path)

    objects = [line.split()[0] for line in git(repo, "rev-list", "--objects", "--all").decode().splitlines()]
    proc = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # Whole identifiers are matched as tokens; paths, addresses and filenames
    # retain exact substring matching because their separators are meaningful.
    token_patterns = [re.compile(rb"(?<![a-z0-9])" + re.escape(w) + rb"(?![a-z0-9])")
                      if re.fullmatch(rb"[a-z0-9._-]+", w) else None for w in words]
    counts = {"blob": 0, "commit": 0, "tag": 0, "tree": 0}
    dataset_hashes = set()
    try:
        for oid in objects:
            kind, data = read_object(proc, oid)
            counts[kind] = counts.get(kind, 0) + 1
            if kind in {"blob", "commit", "tag"}:
                lower = data.lower()
                hits = [hashlib.sha256(w).hexdigest()[:12]
                        for w, pattern in zip(words, token_patterns)
                        if (pattern.search(lower) if pattern else w in lower)]
                if hits:
                    issues.append({"code": "private_identifier", "object": oid, "word_hashes": hits})
                blob_digest = hashlib.sha256(data).hexdigest() if kind == "blob" else ""
                patterns, exempt_patterns = scan_bytes(data, [])
                if blob_digest in approved_synthetic_blobs:
                    exempt_patterns.update(patterns)
                    patterns = {}
                for label, count in patterns.items():
                    # Never put a matched IP/token/key into the receipt.
                    category = label.split(":", 1)[0]
                    generic_findings[category] = generic_findings.get(category, 0) + count
                for label, count in exempt_patterns.items():
                    category = label.split(":", 1)[0]
                    generic_exemptions[category] = generic_exemptions.get(category, 0) + count
                if patterns:
                    issues.append({"code": "generic_sensitive_pattern", "object": oid,
                                   "categories": sorted({k.split(":", 1)[0] for k in patterns})})
            if kind in {"commit", "tag"}:
                headers = data.split(b"\n\n", 1)[0].splitlines()
                keys = (b"author ", b"committer ") if kind == "commit" else (b"tagger ",)
                for key in keys:
                    values = [line[len(key):].rsplit(b" ", 2)[0] for line in headers if line.startswith(key)]
                    if kind == "commit" and not values:
                        issues.append({"code": "missing_identity", "object": oid})
                    elif any(value != IDENTITY for value in values):
                        issues.append({"code": "nonpublic_identity", "object": oid})
            if kind != "blob":
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest in forbidden:
                issues.append({"code": "private_fixture_blob", "object": oid})
            for path in paths_by_oid.get(oid, ()):
                if path == DATASET:
                    dataset_hashes.add(digest)
                    try:
                        public = json.loads(data)
                        valid = public.get("version") == "v3.0-public-synthetic"
                    except (ValueError, AttributeError):
                        valid = False
                    if digest != expected_dataset or not valid:
                        issues.append({"code": "noncanonical_public_dataset", "object": oid})
                if path.startswith("benchmarks/regression_v3_baseline") and path.endswith(".json"):
                    if digest not in allowed_baselines:
                        issues.append({"code": "unreviewed_public_baseline", "object": oid})
    finally:
        proc.stdin.close()
        proc.stdout.close()
        proc.stderr.close()
        if proc.wait(timeout=10) != 0:
            raise ValueError("git object reader failed")
    if dataset_hashes != {expected_dataset}:
        issues.append({"code": "public_dataset_history_not_single_canonical_blob"})
    # Content, author values and private words never appear in the receipt.
    unique = {json.dumps(i, sort_keys=True): i for i in issues}
    return {"status": "FAIL" if issues else "PASS", "refs": len(refs),
            "github_pull_refs": sum(r.startswith("refs/pull/") for r in refs),
            "commits": len(commits), "objects": counts, "issues": list(unique.values()),
            "generic_patterns": generic_findings, "generic_pattern_exemptions": generic_exemptions,
            "policy_sha256": {"words": hashlib.sha256(raw_words).hexdigest(),
                              "fixtures": hashlib.sha256(raw_manifest).hexdigest()}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", type=Path, default=Path.cwd())
    ap.add_argument("--wordlist", default=os.environ.get("AIDUMEI_HISTORY_SCAN_WORDLIST", ""))
    ap.add_argument("--fixture-manifest", default=os.environ.get("AIDUMEI_PUBLIC_FIXTURE_MANIFEST", ""))
    args = ap.parse_args(argv)
    try:
        result = audit(args.repo.resolve(), args.wordlist, args.fixture_manifest)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}, ensure_ascii=True))
        return 2
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
