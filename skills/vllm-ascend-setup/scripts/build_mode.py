#!/usr/bin/env python3
"""Read-only, conservative kernel rebuild decision for an already prepared checkout."""
import argparse
import json
from pathlib import Path
import re
import subprocess


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)
    return result.stdout


def ordinary_python(path):
    parts = Path(path).parts
    # Keep build/packaging/generation code out of the runtime-only candidate set.
    return (path.startswith("vllm_ascend/") and path.endswith(".py")
            and not any(p.lower() in {"csrc", "build", "cmake", "scripts", "codegen", "generators"} for p in parts)
            and Path(path).name not in {"setup.py", "_build_info.py", "_version.py"})


def decide(repo, baseline=None, artifacts_confirmed=False, abi_confirmed=False):
    repo = Path(repo).resolve()
    head = git(repo, "rev-parse", "HEAD").decode().strip()
    result = {"mode": "full", "head": head, "baseline": baseline,
              "changed_paths": [], "reasons": [],
              "note": "Confirmation flags are supplied evidence, not proof; review Python generators and native API changes."}
    reasons = result["reasons"]
    if not baseline or not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", baseline):
        reasons.append("Missing full artifact-source commit SHA")
        return result
    try:
        baseline_sha = git(repo, "rev-parse", "--verify", baseline + "^{commit}").decode().strip()
    except subprocess.CalledProcessError:
        reasons.append("Artifact-source commit unavailable; cannot establish complete diff")
        return result
    result["baseline"] = baseline_sha
    if not artifacts_confirmed:
        reasons.append("Existing native artifacts, provenance and location not confirmed")
    if not abi_confirmed:
        reasons.append("Unchanged ABI, CANN and device environment not confirmed")
    if git(repo, "ls-files", "--unmerged"):
        result["mode"] = "blocked"
        reasons.append("Unresolved Git conflicts; do not install")
        return result
    # Compare baseline directly to the final working tree, including staged and unstaged patches.
    tracked = git(repo, "diff", "--no-ext-diff", "--ignore-submodules=none", "--name-only", "--no-renames", "-z", baseline_sha, "--")
    untracked = git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    paths = sorted(set(p.decode("utf-8", errors="surrogateescape") for p in (tracked + untracked).split(b"\0") if p))
    result["changed_paths"] = paths
    # Submodule contents can be dirty even when a top-level gitlink SHA did not change.
    submodules = git(repo, "submodule", "status", "--recursive").decode(errors="replace")
    if any(line.startswith(("-", "+", "U")) for line in submodules.splitlines()):
        reasons.append("Submodule state differs or is uninitialized")
    risky = [p for p in paths if not ordinary_python(p)]
    if risky:
        reasons.append("Changes outside ordinary runtime Python: " + ", ".join(risky))
    # A symlink named .py must not qualify as ordinary Python source.
    if any((repo / p).is_symlink() for p in paths):
        reasons.append("Changed path includes a symlink")
    if not reasons:
        result["mode"] = "skip-kernels"
        reasons.append("Only runtime Python changes (or no changes), with artifact and ABI confirmations")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--baseline")
    parser.add_argument("--artifacts-confirmed", action="store_true")
    parser.add_argument("--abi-confirmed", action="store_true")
    args = parser.parse_args()
    try:
        result = decide(args.repo, args.baseline, args.artifacts_confirmed, args.abi_confirmed)
    except (OSError, subprocess.CalledProcessError) as exc:
        parser.error(f"Cannot inspect checkout: {type(exc).__name__}; do not install from unverified state")
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
