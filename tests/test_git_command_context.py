"""Official live Git context must not escape into tests or local fake repos."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from scripts import commit_metadata_scan as cms
from scripts import delivery_scope as ds
from scripts import gate_receipt as gr


ROOT = Path(__file__).resolve().parents[1]
COMMAND_KEYS = ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_KEY_0",
                "GIT_CONFIG_VALUE_0", "GIT_CONFIG_KEY_99", "GIT_CONFIG_VALUE_99")
HELPER_KEYS = ("MIRASIM_GIT_SESSION", "MIRASIM_GIT_HELPER_URL", "MIRASIM_GIT_SHARED")


def _helper_context() -> dict[str, str]:
    return {key: f"synthetic-helper-context-{n}" for n, key in enumerate(HELPER_KEYS)}


def _env(tmp_path: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in HELPER_KEYS}
    empty = tmp_path / "empty.gitconfig"
    empty.touch()
    env.update(GIT_CONFIG_GLOBAL=str(empty), GIT_CONFIG_NOSYSTEM="1",
               HOME=str(tmp_path / "home"))
    return env


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, env=env,
                                   stderr=subprocess.PIPE, text=True).strip()


def _repo(path: Path, env: dict[str, str]) -> str:
    path.mkdir()
    _git(path, env, "init", "-q", "-b", "main")
    _git(path, env, "config", "user.name", "Context Fixture")
    _git(path, env, "config", "user.email", "fixture@example.invalid")
    _git(path, env, "config", "commit.gpgsign", "false")
    _git(path, env, "commit", "-q", "--allow-empty", "-m", "baseline")
    return _git(path, env, "rev-parse", "HEAD")


def test_git_environment_keeps_command_config_only_for_live(monkeypatch, tmp_path):
    env = _env(tmp_path)
    env.update(_helper_context())
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="audit.synthetic",
               GIT_CONFIG_VALUE_0="present", GIT_CONFIG_PARAMETERS="'audit.extra=present'",
               GIT_CONFIG_KEY_99="audit.orphan", GIT_CONFIG_VALUE_99="orphan")
    for key in ds._REPOSITORY_ENV:
        env[key] = "synthetic-repository-pointer"
    monkeypatch.setattr(os, "environ", env)
    local, live = ds.git_environment(), ds.git_environment(live=True)
    assert all(key not in local for key in (*COMMAND_KEYS, *HELPER_KEYS))
    assert all(live[key] == env[key] for key in (*COMMAND_KEYS, *HELPER_KEYS))
    assert all(key not in local and key not in live for key in ds._REPOSITORY_ENV)
    assert local["GIT_CONFIG_GLOBAL"] == env["GIT_CONFIG_GLOBAL"]
    assert local["GIT_CONFIG_NOSYSTEM"] == "1"


def test_local_git_reads_ignore_command_config_and_foreign_repository(monkeypatch, tmp_path):
    env = _env(tmp_path)
    env.update(_helper_context())
    repo, foreign = tmp_path / "repo", tmp_path / "foreign"
    head = _repo(repo, env)
    _repo(foreign, env)
    _git(foreign, env, "commit", "-q", "--allow-empty", "-m", "foreign candidate")
    assert _git(foreign, env, "rev-parse", "HEAD") != head
    env.update(GIT_DIR=str(foreign / ".git"), GIT_WORK_TREE=str(foreign),
               GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="audit.synthetic",
               GIT_CONFIG_VALUE_0="present")
    monkeypatch.setattr(os, "environ", env)
    assert ds._git(repo, "rev-parse", "HEAD").decode().strip() == head
    assert cms._git(repo, "rev-parse", "HEAD").decode().strip() == head
    with pytest.raises(ds.DeliveryScopeError):
        ds._git(repo, "config", "--get", "audit.synthetic")
    assert ds._git(repo, "config", "--get", "audit.synthetic", live=True).strip() == b"present"


def test_metadata_all_local_git_paths_clear_context(monkeypatch, tmp_path):
    env = _env(tmp_path)
    env.update(_helper_context())
    repo = tmp_path / "repo"
    head = _repo(repo, env)
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="audit.synthetic",
               GIT_CONFIG_VALUE_0="present", GIT_CONFIG_PARAMETERS="'audit.extra=present'",
               GIT_CONFIG_KEY_99="audit.orphan", GIT_CONFIG_VALUE_99="orphan",
               GIT_DIR="foreign.git", GIT_WORK_TREE="foreign")
    monkeypatch.setattr(os, "environ", env)
    original = subprocess.run
    seen = []

    def observe(command, **kwargs):
        if command[0] == "git":
            child_env = kwargs.get("env")
            assert child_env is not None
            assert all(key not in child_env for key in (*COMMAND_KEYS, *HELPER_KEYS))
            assert all(key not in child_env for key in ds._REPOSITORY_ENV)
            seen.append(command[1])
        return original(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", observe)
    assert cms._peeled_commit(repo, "HEAD") == head
    assert cms.scan_commit_metadata(repo, head, "HEAD", ["synthetic-private-fragment-context"]).commits == 0
    assert "merge-base" in seen and "rev-parse" in seen and "rev-list" in seen


_PROBE = r'''
import json, os, pathlib, subprocess
keys = [k for k in os.environ if k in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")
        or k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))]
fake = pathlib.Path(os.environ["CONTEXT_PROBE"]).parent / "fake-repo"
fake.mkdir()
subprocess.run(["git", "init", "-q", str(fake)], check=True)
result = subprocess.run(["git", "config", "--get", "audit.synthetic"],
                        cwd=fake, capture_output=True)
pathlib.Path(os.environ["CONTEXT_PROBE"]).write_text(json.dumps({
    "command_config_absent": not keys,
    "helper_context_absent": all(k not in os.environ for k in
        ("MIRASIM_GIT_SESSION", "MIRASIM_GIT_HELPER_URL", "MIRASIM_GIT_SHARED")),
    "repository_pointers_absent": all(k not in os.environ for k in
        ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")),
    "fake_repo_has_no_command_config": result.returncode == 1,
}))
'''


def test_receipt_tests_entry_scrubs_even_complete_ambient(monkeypatch, tmp_path):
    env = _env(tmp_path)
    env.update(_helper_context())
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="audit.synthetic",
               GIT_CONFIG_VALUE_0="present", GIT_CONFIG_PARAMETERS="'audit.extra=present'",
               GIT_CONFIG_KEY_99="audit.orphan", GIT_CONFIG_VALUE_99="orphan",
               GIT_DIR="foreign.git", GIT_WORK_TREE="foreign",
               CONTEXT_PROBE=str(tmp_path / "probe.json"))
    monkeypatch.setattr(os, "environ", env)
    assert gr.run_step(tmp_path, tmp_path, "tests", [sys.executable, "-c", _PROBE]) == 0
    assert all(json.loads((tmp_path / "probe.json").read_text()).values())


@pytest.mark.parametrize("context_mode", ["complete", "missing-command-config", "missing-helper-context"])
@pytest.mark.parametrize("entry", ["direct", "hook"])
def test_full_gate_live_context_and_test_isolation(tmp_path, context_mode, entry):
    env = _env(tmp_path)
    repo = tmp_path / "repo"
    _repo(repo, env)
    scripts = repo / "scripts"
    scripts.mkdir()
    for name in ("push_gate.sh", "delivery_scope.py", "gate_receipt.py", "install-hooks.sh",
                 "commit_metadata_scan.py", "release_scan.py"):
        shutil.copy2(ROOT / "scripts" / name, scripts / name)
    if context_mode != "complete":
        gate = scripts / "push_gate.sh"
        source = gate.read_text()
        original = '    export "${LIVE_GIT_CONFIG_NAMES[$i]}=${LIVE_GIT_CONFIG_VALUES[$i]}"'
        assert original in source
        omitted = ("GIT_CONFIG_COUNT|GIT_CONFIG_PARAMETERS|GIT_CONFIG_KEY_*|GIT_CONFIG_VALUE_*"
                   if context_mode == "missing-command-config" else "|".join(HELPER_KEYS))
        replacement = ('    case "${LIVE_GIT_CONFIG_NAMES[$i]}" in\n'
                       f'      {omitted}) ;;\n'
                       '      *) export "${LIVE_GIT_CONFIG_NAMES[$i]}=${LIVE_GIT_CONFIG_VALUES[$i]}" ;;\n'
                       '    esac')
        gate.write_text(source.replace(original, replacement, 1))
    (repo / ".gitignore").write_text("__pycache__/\n")
    _git(repo, env, "add", "scripts", ".gitignore")
    _git(repo, env, "commit", "-qm", "gate fixture")
    base = _git(repo, env, "rev-parse", "HEAD")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], env=env, check=True)
    _git(repo, env, "push", "-q", str(remote), "HEAD:refs/heads/main")
    _git(repo, env, "remote", "add", "origin", "context-session://target/repo.git")
    _git(repo, env, "remote", "add", "upstream", "context-session://target/repo.git")
    _git(repo, env, "update-ref", "refs/remotes/origin/main", base)
    _git(repo, env, "update-ref", "refs/remotes/upstream/main", base)
    _git(repo, env, "commit", "-q", "--allow-empty", "-m", "candidate")
    head = _git(repo, env, "rev-parse", "HEAD")
    subprocess.run(["bash", "scripts/install-hooks.sh"], cwd=repo, env=env,
                   capture_output=True, check=True)
    include = tmp_path / "session.gitconfig"
    include.write_text(f'[url "{remote.as_uri()}"]\n\tinsteadOf = context-session://target/repo.git\n')
    shim = tmp_path / "python-probe"
    shim.write_text(f'#!{sys.executable}\nimport os, sys\n'
                    'if sys.argv[1:3] == ["-m", "pytest"]:\n'
                    f'    exec({_PROBE!r})\n    sys.exit(17)\n'
                    'os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n')
    shim.chmod(0o700)
    git_bin = tmp_path / "git-bin"
    git_bin.mkdir()
    real_git = shutil.which("git", path=env["PATH"])
    assert real_git is not None
    git_shim = git_bin / "git"
    git_shim.write_text(f'#!{sys.executable}\nimport json, os, sys\n'
                        f'expected = {_helper_context()!r}\n'
                        'if sys.argv[1:2] == ["ls-remote"]:\n'
                        '    complete = all(os.environ.get(k) == v for k, v in expected.items())\n'
                        '    call = {"helper_context_present": complete,\n'
                        '            "command_config_present": all(k in os.environ for k in\n'
                        '                ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")),\n'
                        '            "gate_phase": "AIDUMEI_GATE_BRANCH" in os.environ}\n'
                        '    with open(os.environ["CONTEXT_LIVE_GIT_PROBE"], "a") as probe:\n'
                        '        probe.write(json.dumps(call) + "\\n")\n'
                        '    if not complete:\n'
                        '        sys.exit(86)\n'
                        f'os.execv({real_git!r}, [{real_git!r}, *sys.argv[1:]])\n')
    git_shim.chmod(0o700)
    env["PATH"] = str(git_bin) + os.pathsep + env["PATH"]
    # Git prepends its exec path to hook PATH; keep that path on the probe too.
    env["GIT_EXEC_PATH"] = str(git_bin)
    env.update(_helper_context())
    evidence = tmp_path / "evidence"
    probe = tmp_path / "probe.json"
    live_probe = tmp_path / "live-git-probe.jsonl"
    wordlist = tmp_path / "words.txt"
    wordlist.write_text("synthetic-private-fragment-context\n")
    env.update(AIDUMEM_PYTHON=str(shim), AIDUMEI_GATE_EVIDENCE_DIR=str(evidence),
               AIDUMEI_SCAN_WORDLIST=str(wordlist),
               AIDUMEI_IDENTITY_ALLOWLIST="Context Fixture <fixture@example.invalid>",
               CONTEXT_PROBE=str(probe), CONTEXT_LIVE_GIT_PROBE=str(live_probe),
               GIT_CONFIG_COUNT="3",
               GIT_CONFIG_KEY_0="credential.helper", GIT_CONFIG_VALUE_0="",
               GIT_CONFIG_KEY_1="credential.https://synthetic.invalid.helper",
               GIT_CONFIG_VALUE_1="!synthetic-helper-private-marker",
               GIT_CONFIG_KEY_2="include.path", GIT_CONFIG_VALUE_2=str(include),
               GIT_CONFIG_PARAMETERS="'audit.synthetic=present'",
               GIT_CONFIG_KEY_99="audit.orphan", GIT_CONFIG_VALUE_99="orphan")
    if entry == "direct":
        env["AIDUMEI_GATE_BRANCH"] = "main"
    command = ["bash", "scripts/push_gate.sh"] if entry == "direct" else ["git", "push", "origin", "main"]
    result = subprocess.run(command, cwd=repo, env=env,
                            text=True, capture_output=True, timeout=45)
    assert result.returncode != 0  # The probe deliberately fails the test stage.
    live_calls = [json.loads(line) for line in live_probe.read_text().splitlines()]
    gate_calls = [call for call in live_calls if call["gate_phase"]]
    hook_calls = [call for call in live_calls if not call["gate_phase"]]
    assert len(gate_calls) == 1  # No unrelated-stage failure can satisfy a negative control.
    assert gate_calls[0]["helper_context_present"] == (context_mode != "missing-helper-context")
    assert gate_calls[0]["command_config_present"] == (context_mode != "missing-command-config")
    if entry == "hook":
        assert hook_calls
        assert all(call["helper_context_present"] and call["command_config_present"]
                   for call in hook_calls)
    else:
        assert not hook_calls
    run, = evidence.iterdir()
    delivery = run / "delivery-scope.json"
    if context_mode == "complete":
        assert delivery.is_file(), result.stdout + result.stderr
        assert json.loads(delivery.read_text())["sha"] == base
        assert all(json.loads(probe.read_text()).values())
        assert json.loads((run / "tests.step.json").read_text())["exit_code"] == 17
    else:
        assert not delivery.exists()
        assert not probe.exists()
        assert not (run / "tests.step.json").exists()
        assert "Delivery range is unverifiable" in result.stdout
    assert json.loads((run / "receipt.json").read_text())["status"] == "FAIL"
    assert _git(repo, _env(tmp_path), "rev-parse", "HEAD") == head
    assert _git(remote, _env(tmp_path), "rev-parse", "refs/heads/main") == base
    for path in run.iterdir():
        if path.is_file():
            assert b"synthetic-helper-private-marker" not in path.read_bytes()
            assert all(value.encode() not in path.read_bytes() for value in _helper_context().values())
