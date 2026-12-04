#!/usr/bin/env python3
"""Current local HTTP surface smoke. The old v19 script required retired root routes."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile


def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="aidumei-route-smoke-") as tmp:
        env = dict(os.environ, HOME=tmp, AIDUMEM_HOME=tmp, AIDUMEM_DATA_DIR=tmp,
                   AIDUMEM_LOG_DIR=tmp, AIDUMEI_ENGINE_MODE="local", HF_HUB_OFFLINE="1")
        return subprocess.call([
            sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
            "tests/test_f04_route_census.py::test_complete_independent_route_inventory",
            "tests/test_f07_client_routes_registered.py",
            "tests/test_p0_upgrades.py::test_reflect_run_no_llm_returns_empty",
            "tests/test_p0_upgrades.py::test_search_facts_after_filter",
            "tests/test_p0_upgrades.py::test_time_bound_month",
            "tests/test_p0_upgrades.py::test_search_request_preserves_time_window",
            "tests/test_native_outage_recovery.py::test_http_and_cc",
        ], cwd=root, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
