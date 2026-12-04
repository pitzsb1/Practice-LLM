"""Rebase a copied macOS venv after moving this checkout on the same machine."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess


def installed_versions(python):
    return subprocess.check_output(
        [python, "-m", "pip", "--disable-pip-version-check", "freeze", "--all"]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous_root", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    venv = root / ".venv"
    previous_venv = args.previous_root.expanduser().absolute() / ".venv"
    backup = root / ".venv-before-move"
    staging = root / ".venv-relocating"
    if previous_venv == venv:
        parser.error("Move the checkout first and pass its former absolute path.")
    if any(path.exists() or path.is_symlink() for path in (backup, staging)):
        parser.error("An earlier migration's backup or staging directory already exists.")
    config = venv / "pyvenv.cfg"
    if str(previous_venv) not in config.read_text():
        parser.error("The venv configuration does not contain the former path.")

    versions = installed_versions(venv / "bin/python")
    shutil.copytree(venv, staging, symlinks=True)
    files = [staging / "pyvenv.cfg"]
    files.extend(
        path for path in (staging / "bin").iterdir()
        if path.is_file() and not path.is_symlink()
    )
    files.extend((staging / "share/jupyter/kernels").glob("*/kernel.json"))
    old, new = str(previous_venv).encode(), str(venv).encode()
    for path in files:
        content = path.read_bytes()
        if b"\0" not in content and old in content:
            path.write_bytes(content.replace(old, new))

    kernels = staging / "share/jupyter/kernels"
    for name in ("project-llm-py311", "python3"):
        spec_path = kernels / name / "kernel.json"
        spec = json.loads(spec_path.read_text())
        spec["argv"][0] = str(venv / "bin/python")
        if name == "project-llm-py311":
            spec["display_name"] = "neutral-news-agent (Python 3.11)"
        spec_path.write_text(json.dumps(spec, indent=1) + "\n")

    venv.rename(backup)
    try:
        staging.rename(venv)
        if installed_versions(venv / "bin/python") != versions:
            raise RuntimeError("Installed package versions differ from the original.")
        subprocess.run([venv / "bin/jupyter", "kernelspec", "list"], check=True)
    except BaseException:
        if venv.exists():
            venv.rename(staging)
        backup.rename(venv)
        raise
    print(f"Package versions match. Original environment preserved at {backup}.")


if __name__ == "__main__":
    main()
