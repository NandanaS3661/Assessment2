#!/usr/bin/env python3
"""Fail (exit 1) if anything that looks like a secret is present in tracked project files.

    python scripts/check_secrets.py
Checks: Azure storage account keys / connection strings, Azure OpenAI keys (32-hex), OpenAI-style sk- keys,
JWTs, private keys, and a committed .env file.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PATTERNS = {
    "Azure storage AccountKey": re.compile(r"AccountKey=[A-Za-z0-9+/]{60,}={0,2}"),
    "Azure OpenAI style key (32 hex)": re.compile(r"(?i)(api[_-]?key|AZURE_OPENAI_API_KEY)\s*[=:]\s*['\"]?[0-9a-f]{32}\b"),
    "Azure AI key (84 chars)": re.compile(r"(?i)(api[_-]?key|AZURE_OPENAI_API_KEY)\s*[=:]\s*['\"]?[A-Za-z0-9]{80,90}\b"),
    "OpenAI sk- key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "JWT": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "Private key": re.compile(r"-----BEGIN (RSA |EC )?PRIVATE KEY-----"),
}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".pytest_cache", "vendor", "venv", ".venv"}
SKIP_EXT = {".pdf", ".docx", ".png", ".jpg", ".zip"}


def files():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        if out:
            return [os.path.join(ROOT, f) for f in out]
    except Exception:
        pass
    for d, dirs, fs in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in fs:
            yield os.path.join(d, f)


problems = []
for path in files():
    rel = os.path.relpath(path, ROOT)
    if os.path.basename(path) == ".env":
        problems.append((rel, 0, ".env file present in the repository tree (must be git-ignored, never committed)"))
        continue
    if os.path.splitext(path)[1].lower() in SKIP_EXT or any(p in rel.split(os.sep) for p in SKIP_DIRS):
        continue
    try:
        text = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        continue
    for i, line in enumerate(text.splitlines(), 1):
        for name, rx in PATTERNS.items():
            if rx.search(line):
                problems.append((rel, i, name))

tracked_env = subprocess.run(["git", "ls-files", ".env"], cwd=ROOT, capture_output=True, text=True).stdout.strip() if os.path.isdir(os.path.join(ROOT, ".git")) else ""
if problems:
    for rel, i, name in problems:
        if name.startswith(".env file") and not tracked_env:
            print(f"note  {rel}: local .env exists (OK if git-ignored - it is: {'.env' in open(os.path.join(ROOT, '.gitignore')).read()})")
        else:
            print(f"FAIL  {rel}:{i}  {name}")
    real = [p for p in problems if not (p[2].startswith(".env file") and not tracked_env)]
    if real:
        sys.exit(1)
print("OK - no secrets found in project files")
