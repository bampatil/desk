"""Skills as folders (Ch 10, D-141): skills/<name>/SKILL.md (+ optional scripts/).

Only each skill's one-line description is in the model's context (inside the load_skill tool description);
the body loads when the model asks for it. Delete a folder → the skill is gone, no code change.
"""
import json
import re

from desk.tools import ROOT

SKILLS_DIR = ROOT / "skills"


def _parse(path):
    """Front matter (name, description) + body."""
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\s*\n(.*?)\n---\s*\n(.*)", text, re.S)
    meta = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line) if m else {}
    return {k.strip(): v.strip() for k, v in meta.items()}, (m.group(2) if m else text)


class SkillBook:
    def __init__(self):
        self.skills = {}
        for path in sorted(SKILLS_DIR.glob("*/SKILL.md")):          # ⭐ whatever folders exist right now
            meta, body = _parse(path)
            self.skills[meta.get("name", path.parent.name)] = {"description": meta.get("description", ""),
                                                               "body": body}

    def schema(self):
        listing = "; ".join(f"{n}: {s['description']}" for n, s in self.skills.items()) or "none installed"
        return {"type": "function", "function": {
            "name": "load_skill",
            "description": f"Load step-by-step instructions for a known kind of task. Skills: {listing}",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"],
                           "additionalProperties": False}}}

    def load(self, arguments):
        name = json.loads(arguments or "{}").get("name", "")
        if name not in self.skills:
            return {"error": f"No skill '{name}'. Installed: {', '.join(self.skills) or 'none'}."}
        return {"skill": name, "instructions": self.skills[name]["body"]}
