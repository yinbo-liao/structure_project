#!/usr/bin/env python3
"""Build the qa-engineering-suite DSH skill bundle and portable zip.

The bundle source lives in ./dsh-plugins/qa-engineering-suite. This script:
  1. validates the skill bundle (SKILL.md frontmatter, required files),
  2. makes scripts/*.sh executable,
  3. writes ./qa-engineering-suite.zip with entries under qa-engineering-suite/,
  4. optionally installs the skill into <workspace>/.dsh/skills/.

Default output paths match the earlier snippet:
  OUT_DIR  = <repo>/dsh-plugins/qa-engineering-suite
  ZIP_PATH = <repo>/qa-engineering-suite.zip
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "dsh-plugins" / "qa-engineering-suite"
ZIP_PATH = HERE / "qa-engineering-suite.zip"
ZIP_SHA_PATH = HERE / "qa-engineering-suite.zip.sha256"
PLUGIN_DIR = HERE / "dsh-plugins" / "dsh-qa-engineering-suite"

REQUIRED = [
    "SKILL.md",
    "plugin.manifest.json",
    "README.md",
    "references/backend-fastapi.md",
    "references/postgresql.md",
    "references/frontend-react.md",
    "references/security-reliability.md",
    "references/rag-memory-evaluation.md",
    "references/ux-performance-budget.md",
    "references/api-test-standard.md",
    "references/ui-e2e-standard.md",
    "references/security-evidence.md",
    "references/project-profile.md",
    "references/task-verification.md",
    "scripts/qa_gate.py",
    "scripts/qa_profile.py",
    "scripts/qa_evidence.py",
    "scripts/assemble_evidence.py",
    "scripts/qa_task_verify.py",
    "scripts/check_stack.py",
    "scripts/scan_secrets.py",
    "schemas/qa-suite-profile.schema.json",
    "schemas/qa-evidence.schema.json",
    "schemas/qa-task-evidence.schema.json",
    "scripts/rag_eval_readiness.py",
    "scripts/generate_test_matrix.py",
    "scripts/seed_postgres_rules.py",
    "scripts/render_report.py",
    "scripts/qa_gate.sh",
    "scripts/qa_gate.ps1",
]
KEBAB = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def validate(out_dir: Path) -> list[str]:
    errors: list[str] = []
    for rel in REQUIRED:
        if not (out_dir / rel).is_file():
            errors.append(f"missing required file: {rel}")
    skill = out_dir / "SKILL.md"
    if skill.is_file():
        text = skill.read_text(encoding="utf-8")
        m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
        if not m:
            errors.append("SKILL.md is missing YAML frontmatter")
        else:
            front = m.group(1)
            name = re.search(r"^name:\s*[\"']?([^\"'\n]+)", front, re.M)
            desc = re.search(r"^description:\s*[\"']?([^\"'\n]+)", front, re.M)
            if not name or not KEBAB.match(name.group(1).strip()):
                errors.append("SKILL.md frontmatter name must be kebab-case")
            if not desc or len(desc.group(1).strip()) < 8:
                errors.append("SKILL.md frontmatter description is required")
    return errors


def build(out_dir: Path = OUT_DIR, zip_path: Path = ZIP_PATH) -> int:
    errors = validate(out_dir)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1

    # Make shell scripts executable (honours the original snippet requirement).
    scripts_dir = out_dir / "scripts"
    if scripts_dir.is_dir():
        for sh in scripts_dir.glob("*.sh"):
            sh.chmod(sh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # Build zip deterministically: arcname is relative to OUT_DIR.parent, so entries are
    # qa-engineering-suite/... and the archive unpacks into a single directory.
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(out_dir):
            # Keep the archive independent of local Python test caches.
            dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", ".pytest_cache"))
            for file in sorted(files):
                if file.endswith((".pyc", ".pyo")):
                    continue
                fp = Path(root) / file
                arcname = fp.relative_to(out_dir.parent)
                info = zipfile.ZipInfo.from_file(fp, str(arcname))
                # Deterministic archive metadata so the zip + sha256 are reproducible.
                info.date_time = (2026, 1, 1, 0, 0, 0)
                info.create_system = 3
                # Preserve a POSIX executable bit for shell scripts even when built on Windows.
                mode = 0o100755 if fp.suffix.lower() == ".sh" else 0o100644
                info.external_attr = mode << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(fp, "rb") as src:
                    zf.writestr(info, src.read())

    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    ZIP_SHA_PATH.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8", newline="\n")
    print(f"Built plugin at: {out_dir}")
    print(f"Packaged zip: {zip_path}")
    print(f"Zip sha256: {digest}")
    sync_plugin(out_dir, PLUGIN_DIR)
    return 0


def sync_plugin(out_dir: Path, plugin_dir: Path = PLUGIN_DIR) -> None:
    """Copy the skill bundle into the Cordis plugin package and refresh checksums."""
    if not plugin_dir.is_dir():
        return
    target = plugin_dir / "skill"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(
        out_dir,
        target,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", ".DS_Store"),
    )
    print(f"Synced skill bundle into Cordis plugin: {target}")
    write_plugin_checksums(plugin_dir)


def write_plugin_checksums(plugin_dir: Path = PLUGIN_DIR) -> None:
    """Write deterministic sha256 checksums for the installable plugin payload."""
    if not plugin_dir.is_dir():
        return
    version = "unknown"
    package_file = plugin_dir / "package.json"
    if package_file.is_file():
        try:
            version = json.loads(package_file.read_text(encoding="utf-8")).get("version", version)
        except Exception:
            pass
    files: dict[str, str] = {}
    include_roots = ["lib", "skill", "schemas", "docs", "templates"]
    for root_name in include_roots:
        base = plugin_dir / root_name
        if not base.is_dir():
            continue
        for fp in sorted(base.rglob("*")):
            if not fp.is_file():
                continue
            if "__pycache__" in fp.parts or fp.suffix in (".pyc", ".pyo"):
                continue
            rel = fp.relative_to(plugin_dir).as_posix()
            files[rel] = hashlib.sha256(fp.read_bytes()).hexdigest()
    for name in ("package.json", "cordis.patch.yml", "README.md", "LICENSE"):
        fp = plugin_dir / name
        if fp.is_file():
            files[name] = hashlib.sha256(fp.read_bytes()).hexdigest()
    payload = {
        "schemaVersion": "plugin-checksums-v1",
        "name": "dsh-qa-engineering-suite",
        "version": version,
        "algorithm": "sha256",
        "files": dict(sorted(files.items())),
    }
    (plugin_dir / "checksums.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n",
    )
    print(f"Wrote plugin checksums: {plugin_dir / 'checksums.json'} ({len(files)} files)")


def install(workspace: Path, out_dir: Path = OUT_DIR) -> int:
    workspace = workspace.resolve()
    target = workspace / ".dsh" / "skills" / out_dir.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(out_dir, target)
    print(f"Installed DSH skill at: {target}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build qa-engineering-suite DSH skill bundle")
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="bundle directory")
    parser.add_argument("--zip", type=Path, default=ZIP_PATH, help="output zip path")
    parser.add_argument("--install", type=Path, help="install into <workspace>/.dsh/skills/")
    parser.add_argument("--check-only", action="store_true", help="validate only")
    parser.add_argument(
        "--sync-only", action="store_true",
        help="only sync the skill into the Cordis plugin + refresh plugin checksums",
    )
    args = parser.parse_args(argv)

    errors = validate(args.out)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if args.check_only:
        print(f"Validated: {args.out}")
        return 0
    if args.sync_only:
        sync_plugin(args.out)
        return 0
    rc = build(args.out, args.zip)
    if rc == 0 and args.install:
        rc = install(args.install, args.out)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
