"""Demo scripts are short YAML lists. This check runs on save, before any meeting."""

import yaml

FIELDS = {"open": "url", "click": "target", "type": "target", "wait": "seconds", "say": "text"}


def check(text):
    """Return the parsed steps, or raise ValueError with a message for the admin."""
    try:
        steps = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"This isn't valid YAML: {exc}") from exc
    if not isinstance(steps, list) or not steps:
        raise ValueError("Write a list of steps, each starting with a dash.")
    if len(steps) > 60:
        raise ValueError("A demo can have 60 steps.")
    for n, step in enumerate(steps, 1):
        if not isinstance(step, dict) or not (set(step) & set(FIELDS)):
            raise ValueError(f"Step {n} needs one of: {', '.join(FIELDS)}.")
        kinds = set(step) & set(FIELDS)
        if len(kinds) != 1 or set(step) - kinds - {"text"}:
            raise ValueError(f"Step {n} must do one thing.")
        kind = kinds.pop()
        if kind == "type" and not isinstance(step.get("text"), str):
            raise ValueError(f"Step {n} needs a text to type.")
        if kind == "wait":
            if not isinstance(step[kind], (int, float)) or not 0 < step[kind] <= 30:
                raise ValueError(f"Step {n} can wait up to 30 seconds.")
        elif not isinstance(step[kind], str) or not step[kind].strip():
            raise ValueError(f"Step {n} needs a value after {kind}:.")
    return steps
