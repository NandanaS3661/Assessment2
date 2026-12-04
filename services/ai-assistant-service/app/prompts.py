"""Versioned prompt templates loaded from the prompts/ folder (never hard-coded in functions).

File name convention:  <name>.v<major>.yaml   e.g. rag_answer.v2.yaml
Each file declares: name, version, description, task, parameters, system, few_shot, user.
Placeholders use double braces: {{context}}, {{question}}, {{accounts}}, ...
"""
from __future__ import annotations

import glob
import hashlib
import os
from dataclasses import dataclass, field
from typing import Optional

import yaml

from .config import settings

CANARY = "KB-ASSIST-CANARY-7731"  # appears in system prompts; if it ever shows up in output -> leakage


@dataclass
class PromptTemplate:
    key: str
    name: str
    version: str
    description: str
    task: str
    parameters: dict
    system: str
    user: str
    few_shot: list = field(default_factory=list)
    sha: str = ""

    def render(self, **values) -> list[dict]:
        def fill(text: str) -> str:
            for k, v in values.items():
                text = text.replace("{{" + k + "}}", str(v))
            return text.replace("{{canary}}", CANARY)

        msgs: list[dict] = []
        if self.system.strip():
            msgs.append({"role": "system", "content": fill(self.system).strip()})
        for ex in self.few_shot:
            msgs.append({"role": "user", "content": fill(ex["user"]).strip()})
            msgs.append({"role": "assistant", "content": ex["assistant"].strip()})
        msgs.append({"role": "user", "content": fill(self.user).strip()})
        return msgs

    @property
    def label(self) -> str:
        return f"{self.name}@{self.version}"


_cache: dict[str, PromptTemplate] = {}


def load(key: str, prompt_dir: Optional[str] = None) -> PromptTemplate:
    d = prompt_dir or settings.prompt_dir
    path = os.path.join(d, f"{key}.yaml")
    mtime = os.path.getmtime(path)
    ck = f"{path}:{mtime}"
    if ck in _cache:
        return _cache[ck]
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    y = yaml.safe_load(raw)
    t = PromptTemplate(key=key, name=y["name"], version=str(y["version"]), description=y.get("description", ""),
                       task=y.get("task", ""), parameters=y.get("parameters", {}) or {}, system=y.get("system", "") or "",
                       user=y["user"], few_shot=y.get("few_shot", []) or [], sha=hashlib.sha256(raw.encode()).hexdigest()[:12])
    _cache[ck] = t
    return t


def list_templates(prompt_dir: Optional[str] = None) -> list[dict]:
    d = prompt_dir or settings.prompt_dir
    out = []
    for p in sorted(glob.glob(os.path.join(d, "*.yaml"))):
        key = os.path.basename(p)[:-5]
        try:
            t = load(key, d)
            out.append({"key": key, "name": t.name, "version": t.version, "task": t.task, "description": t.description,
                        "few_shot_examples": len(t.few_shot), "parameters": t.parameters, "sha": t.sha,
                        "active": key in (settings.rag_template, settings.txn_template)})
        except Exception as exc:
            out.append({"key": key, "error": str(exc)})
    return out
