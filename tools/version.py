#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Derive a release tag from VERSION and check the single mainline release order."""

import argparse
from pathlib import Path
import re
import subprocess
import sys


def precedence(version: str) -> tuple:
    # Published versions carry build metadata separately in BUILD-INFO.
    core, dash, label = version.partition("-")
    fields = core.split(".")
    if len(fields) != 3 or not all(re.fullmatch(r"0|[1-9][0-9]*", part) for part in fields):
        raise ValueError(f"Invalid release version: {version!r}")
    identifiers = []
    if dash:
        for part in label.split("."):
            if not re.fullmatch(r"[A-Za-z0-9-]+", part) or (
                part.isdigit() and len(part) > 1 and part.startswith("0")
            ):
                raise ValueError(f"Invalid prerelease: {version!r}")
            identifiers.append((0, int(part)) if part.isdigit() else (1, part))
    return (*map(int, fields), not dash, identifiers)


def release_tag(contents: str) -> str:
    version = contents.removesuffix("\n")
    precedence(version)
    return "v" + version


def check_tag(tag: str, expected: str, existing: list[str]) -> None:
    if tag != expected:
        raise ValueError(f"Invalid release tag. Expected {expected}")
    current = precedence(tag[1:])
    for previous in existing:
        if previous == tag or not previous.startswith("v"):
            continue
        try:
            other = precedence(previous[1:])
        except ValueError:
            continue  # Ignore unrelated tags.
        if current <= other:
            raise ValueError(f"Release {tag} must follow {previous}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-tag")
    args = parser.parse_args()
    expected = release_tag(Path("VERSION").read_text(encoding="ascii"))
    if args.check_tag is not None:
        tags = subprocess.check_output(["git", "tag", "--list", "v*"], text=True).splitlines()
        check_tag(args.check_tag, expected, tags)
    print(expected)


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(str(error))
