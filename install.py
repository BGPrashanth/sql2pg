#!/usr/bin/env python3
"""Install sql2pg-cc skills to ~/.claude/skills/sql2pg/ (same namespace as sql2pg — replaces them)."""

import shutil
from pathlib import Path


def install_skills() -> None:
    src = Path(__file__).parent / "skills"
    dst = Path.home() / ".claude" / "skills" / "sql2pg"
    dst.mkdir(parents=True, exist_ok=True)
    count = 0
    for skill in sorted(src.glob("*.md")):
        shutil.copy2(skill, dst / skill.name)
        print(f"  ✓  {skill.name} → {dst / skill.name}")
        count += 1
    print(f"\nInstalled {count} skills to {dst}")
    print("Note: these replace any existing sql2pg skills of the same name.")
    print("Restart Claude Code to pick up the updated skills.")
    print("\nSlash commands available:")
    for skill in sorted(src.glob("*.md")):
        cmd = skill.stem
        print(f"  /sql2pg-{cmd}")


if __name__ == "__main__":
    install_skills()
