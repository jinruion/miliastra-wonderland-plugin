"""Exercise the exact Windows candidate in DSH latest, or verify a receipt from its successful CI
run. With --tag next, try the coming DSH too, so a break shows before it reaches latest."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

import release


ROOT = Path(__file__).resolve().parents[1]
DSH = "@deepseek-ai/dsh"
REGISTRY = "--registry=https://registry.npmjs.org/"
PNPM = "pnpm@11.25.0"


def identity(folder, version, commit, run, host):
    archive = folder / f"{release.PACKAGE}-{version}.tgz"
    return {
        "commit": commit, "run": run, "plugin": version, "dsh": host, "pnpm": PNPM,
        "python": platform.python_version(), "node": subprocess.check_output(
            ["node", "--version"], text=True).strip(),
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
    }


def resolve(npm, tag):
    host = json.loads(subprocess.check_output(
        [npm, "view", f"{DSH}@{tag}", "version", "--json", "--prefer-online", REGISTRY], text=True))
    if not isinstance(host, str) or not host:
        raise ValueError(f"Cannot resolve DSH {tag}")
    return host


def exercise(npm, archive, host):
    with tempfile.TemporaryDirectory(prefix="dsh-") as tmp:
        flags = [REGISTRY, "--ignore-scripts", "--no-audit", "--no-fund", "--no-package-lock",
                 "--prefer-online", "--prefix", tmp]
        subprocess.run([npm, "install", *flags, PNPM, f"{DSH}@{host}"], check=True)
        modules = Path(tmp) / "node_modules"
        dsh = modules / "@deepseek-ai/dsh"
        if json.loads((dsh / "package.json").read_bytes())["version"] != host:
            raise ValueError(f"Installed DSH is not {host}")
        env = dict(os.environ, PATH=str(modules / ".bin") + os.pathsep + os.environ["PATH"])
        subprocess.run([sys.executable, "-B", str(ROOT / "scripts/test_dsh_host.py"),
                        "--archive", str(archive), "--dsh", str(dsh / "lib/bin.js")],
                       env=env, check=True)


def summarize(message):
    print(message)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print(message, file=summary)


def windows_npm():
    npm = shutil.which("npm.cmd")
    if not npm or sys.platform != "win32":
        raise RuntimeError("Windows with npm is required")
    return npm


def precedence(version):
    """SemVer precedence for npm tags. Build metadata does not affect ordering."""
    number = r"(0|[1-9][0-9]*)"
    ids = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
    match = re.fullmatch(rf"{number}\.{number}\.{number}(?:-({ids}))?(?:\+{ids})?", version)
    if not match:
        raise ValueError(f"Invalid DSH version: {version}")
    major, minor, patch, suffix = match.groups()
    parts = []
    if suffix:
        for part in suffix.split("."):
            if part.isdigit() and len(part) > 1 and part.startswith("0"):
                raise ValueError(f"Invalid DSH version: {version}")
            parts.append((0, int(part)) if part.isdigit() else (1, part))
    return int(major), int(minor), int(patch), suffix is None, parts


def preview(folder, version, commit):
    """Try DSH next when it is ahead of latest. The result informs; it does not gate."""
    release.verify(folder, version, commit)
    npm = windows_npm()
    host, latest = resolve(npm, "next"), resolve(npm, "latest")
    if precedence(host) <= precedence(latest):
        return summarize(f"Skipping DSH next {host} because it is not newer than latest {latest}.")
    exercise(npm, folder / f"{release.PACKAGE}-{version}.tgz", host)
    summarize(f"DSH next = {host} · plugin {version} · {commit} · host smoke passed")


def accept(folder, version, commit, run, *, record):
    release.verify(folder, version, commit)
    npm = windows_npm()
    host = resolve(npm, "latest")
    current = identity(folder, version, commit, run, host)
    receipt = folder / "dsh-acceptance.json"
    reused = not record and receipt.is_file() and json.loads(receipt.read_bytes()) == current
    if not reused:
        exercise(npm, folder / f"{release.PACKAGE}-{version}.tgz", host)
        release.verify(folder, version, commit)
        if record:
            receipt.write_text(json.dumps(current, indent=2), encoding="utf-8")
    summarize(f"DSH latest = {host} · plugin {version} · {commit} · CI {run} · " + (
        "matching acceptance verified" if reused else "host smoke passed"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--tag", choices=("latest", "next"), default="latest")
    args = parser.parse_args()
    version = json.loads((ROOT / "plugin.json").read_bytes())["version"]
    if args.tag == "next":
        preview(args.folder.resolve(), version, os.environ["SOURCE_COMMIT"])
    else:
        accept(args.folder.resolve(), version, os.environ["SOURCE_COMMIT"], os.environ["CANDIDATE_RUN"],
               record=args.record)
