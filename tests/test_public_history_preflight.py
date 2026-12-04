"""Exercise the history boundary with real, disposable Git repositories."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "public_history_preflight.py"
CANARY = "PRIVATE-HISTORY-CANARY-7f4e"
SYNTHETIC_BLOCKED_NAME = "blocked_case_fixture.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def history(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    env = dict(os.environ, GIT_AUTHOR_NAME="monkey2jack", GIT_COMMITTER_NAME="monkey2jack",
               GIT_AUTHOR_EMAIL="monkey2jack@users.noreply.github.com",
               GIT_COMMITTER_EMAIL="monkey2jack@users.noreply.github.com")

    def git(*args, **kwargs):
        return subprocess.check_output(["git", "-C", str(repo), *args], env=env, **kwargs)

    git("init", "-q", "-b", "main")
    dataset = json.dumps({"version": "v3.0-public-synthetic", "cases": []}).encode()
    baseline = b'{"score": 0.5}'
    private = b'{"real_private_fixture": true}'
    (repo / "benchmarks").mkdir()
    (repo / "benchmarks/regression_v3.json").write_bytes(dataset)
    (repo / "benchmarks/regression_v3_baseline.json").write_bytes(baseline)
    words = tmp_path / "words.txt"
    words.write_text(CANARY + "\n")
    words.chmod(0o600)
    manifest = tmp_path / "fixtures.json"
    manifest.write_text(json.dumps({"public_dataset_sha256": digest(dataset),
                                   "public_baseline_sha256": [digest(baseline)],
                                   "forbidden_sha256": [digest(private)],
                                   "forbidden_names": [SYNTHETIC_BLOCKED_NAME]}))
    manifest.chmod(0o600)

    def commit(message="synthetic test"):
        git("add", ".")
        git("commit", "-q", "-m", message)

    commit()

    def check(*extra, policy=words):
        cmd = [sys.executable, str(SCRIPT), "--repo", str(repo), "--wordlist", str(policy),
               "--fixture-manifest", str(manifest), *extra]
        result = subprocess.run(cmd, capture_output=True, text=True, env=env)
        assert CANARY not in result.stdout + result.stderr
        return result.returncode, json.loads(result.stdout)

    return repo, git, commit, check, words, private


def test_clean_history_has_positive_coverage(history):
    _, _, _, check, _, _ = history
    code, receipt = check()
    assert code == 0 and receipt["status"] == "PASS"
    assert receipt["refs"] == 1 and receipt["commits"] == 1
    assert receipt["objects"]["blob"] >= 2


def test_deleting_private_text_at_head_does_not_clean_history(history):
    repo, _, commit, check, _, _ = history
    (repo / "old.txt").write_text(CANARY)
    commit("temporary operational note")
    (repo / "old.txt").unlink()
    commit("remove operational note")
    code, receipt = check()
    assert code == 1
    assert "private_identifier" in {i["code"] for i in receipt["issues"]}


def test_non_head_branch_and_tag_are_scanned(history):
    repo, git, commit, check, _, _ = history
    git("checkout", "-q", "-b", "old-release")
    (repo / "branch.txt").write_text(CANARY)
    commit()
    git("tag", "-a", "old-tag", "-m", CANARY)
    git("checkout", "-q", "main")
    code, receipt = check()
    assert code == 1 and receipt["refs"] == 3
    assert receipt["objects"]["tag"] == 1


def test_private_blob_is_blocked_even_under_an_unexpected_filename(history):
    repo, _, commit, check, _, private = history
    (repo / "ordinary.json").write_bytes(private)
    commit()
    code, receipt = check()
    assert code == 1
    assert "private_fixture_blob" in {i["code"] for i in receipt["issues"]}


def test_generic_secret_patterns_scan_binary_objects_and_keep_redacted_exemptions(history):
    repo, _, commit, check, _, _ = history
    # Build a clearly synthetic dirty payload at runtime; keep rejection assertions.
    synthetic_token = b"ghp_" + b"TestFixtureKey1234567890"
    (repo / "fixture.bin").write_bytes(b"prefix\x00 token=" + synthetic_token + b" suffix")
    commit()
    code, receipt = check()
    assert code == 1
    finding = next(i for i in receipt["issues"] if i["code"] == "generic_sensitive_pattern")
    assert "\nghp_" not in json.dumps(receipt)
    assert "疑似令牌" in finding["categories"]


def test_generic_private_ip_is_detected_but_reserved_example_ip_is_ignored(history):
    repo, _, commit, check, _, _ = history
    # A public DNS address is neutral test data; no deployment address is retained.
    synthetic_public_ip = ".".join(str(octet) for octet in (8, 8, 8, 8))
    (repo / "addresses.txt").write_text(f"live {synthetic_public_ip}\ndoc 192.0.2.10\n")
    commit()
    code, receipt = check()
    assert code == 1
    finding = next(i for i in receipt["issues"] if i["code"] == "generic_sensitive_pattern")
    assert finding["categories"] == ["公网IPv4"]


def test_forbidden_historical_name_sharing_a_blob_is_not_hidden(history):
    repo, _, commit, check, _, _ = history
    (repo / "safe.txt").write_text("same harmless bytes")
    (repo / SYNTHETIC_BLOCKED_NAME).write_text("same harmless bytes")
    commit()
    (repo / SYNTHETIC_BLOCKED_NAME).unlink()
    commit()
    code, receipt = check()
    assert code == 1
    assert "forbidden_historical_path" in {i["code"] for i in receipt["issues"]}
    assert SYNTHETIC_BLOCKED_NAME not in json.dumps(receipt)


def test_old_real_dataset_cannot_be_replaced_only_at_head(history):
    repo, _, commit, check, _, _ = history
    dataset = repo / "benchmarks/regression_v3.json"
    original = dataset.read_bytes()
    dataset.write_text('{"version": "real-usage"}')
    commit()
    dataset.write_bytes(original)
    commit()
    code, receipt = check()
    assert code == 1
    assert "noncanonical_public_dataset" in {i["code"] for i in receipt["issues"]}


def test_unknown_baseline_and_nonpublic_author_fail(history):
    repo, git, commit, check, _, _ = history
    (repo / "benchmarks/regression_v3_baseline.json").write_text('{"score": 0.9}')
    commit()
    git("commit", "--allow-empty", "-q", "--author", "Private Name <private@example.invalid>", "-m", "synthetic")
    code, receipt = check()
    assert code == 1
    codes = {i["code"] for i in receipt["issues"]}
    assert {"unreviewed_public_baseline", "nonpublic_identity"} <= codes


def test_identifier_matching_does_not_flag_a_substring_of_an_ordinary_word(history):
    repo, _, commit, check, words, _ = history
    words.write_text("rose\n")
    words.chmod(0o600)
    (repo / "response.txt").write_text("The service response was successful.")
    commit()
    code, receipt = check()
    assert code == 0 and receipt["status"] == "PASS"


def test_identifier_matching_still_flags_the_complete_machine_name(history):
    repo, _, commit, check, words, _ = history
    words.write_text("rose\n")
    words.chmod(0o600)
    (repo / "host.txt").write_text("connected to rose")
    commit()
    code, receipt = check()
    assert code == 1 and "private_identifier" in {i["code"] for i in receipt["issues"]}


def test_missing_empty_unsafe_or_in_repo_wordlist_is_blocked(history):
    repo, _, _, check, words, _ = history
    for path in (words.parent / "missing", repo / "words.txt", words):
        if path.name != "missing":
            path.write_text(CANARY)
            path.chmod(0o644 if path == words else 0o600)
        code, receipt = check(policy=path)
        assert code == 2 and receipt["status"] == "BLOCKED"
    words.chmod(0o600)
    words.write_text("# no entries\n")
    code, receipt = check()
    assert code == 2 and receipt["status"] == "BLOCKED"


    manifest = words.parent / "fixtures.json"
    words.write_text(CANARY + "\n")
    original = json.loads(manifest.read_text())
    for invalid in (None, [], "one.json", ["../escape.json"], ["dir\\case.json"], [7]):
        policy = dict(original)
        if invalid is None:
            policy.pop("forbidden_names")
        else:
            policy["forbidden_names"] = invalid
        manifest.write_text(json.dumps(policy))
        code, receipt = check()
        assert code == 2 and receipt["status"] == "BLOCKED"
