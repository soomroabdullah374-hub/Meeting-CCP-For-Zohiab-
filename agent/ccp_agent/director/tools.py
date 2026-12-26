"""The director's tools (section 6.7). A tool exists only for an ability the host switched on."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable


def _tool(ability, name, description, required=(), /, **properties):
    return ability, {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required)},
        },
    }


def _s(description="", **extra):
    return {"type": "string", "description": description, **extra}


def _list(item, description=""):
    return {"type": "array", "items": item, "description": description}


NOTE_TYPES = ["decision", "task", "question", "point"]
SPECS = [
    _tool("notes", "add_note", "Save a decision, task, question or point. Give owner and due only if someone said them.",
          ("type", "text"), type=_s(enum=NOTE_TYPES), text=_s(), owner=_s(), due=_s("YYYY-MM-DD")),
    _tool("notes", "get_notes", "Read the notes back", type=_s(enum=NOTE_TYPES)),
    _tool("whiteboard", "draw_diagram", "Draw a diagram in a free area of the board",
          ("mermaid", "title"), mermaid=_s("Mermaid source, best as a flowchart"), title=_s()),
    _tool("whiteboard", "add_sticky", "Add one sticky note", ("text", "author"), text=_s(), author=_s(), group=_s()),
    _tool("whiteboard", "group_stickies", "Arrange stickies under headings", ("groups",),
          groups=_list({"type": "object", "properties": {"name": _s(), "ids": _list(_s())}, "required": ["name", "ids"]})),
    _tool("whiteboard", "edit_board", "Move, recolour or relabel items", ("ids", "change"), ids=_list(_s()),
          change={"type": "object", "properties": {"text": _s(), "color": _s(enum=["yellow", "blue", "green", "pink"]),
                  "dx": {"type": "number"}, "dy": {"type": "number"}}}),
    _tool("whiteboard", "remove_from_board", "Remove items. Items made by people need the host's yes.", ("ids",), ids=_list(_s())),
    _tool("whiteboard", "start_brainstorm", "Start a brainstorm on one clear question", ("question",), question=_s()),
    _tool("browser", "open_showcase", "Open an allowed website and share it", ("url",), url=_s()),
    _tool("browser", "browse", "Use the shared website", ("action",),
          action=_s(enum=["click", "type", "scroll", "read", "back"]), target=_s("Visible text of the button, link or field"), text=_s()),
    _tool("browser", "run_demo", "Play a saved demo by name", ("name",), name=_s()),
    _tool("browser", "stop_showcase", "Stop sharing the website"),
]  # fmt: skip
ABILITY = {spec["function"]["name"]: ability for ability, spec in SPECS}


def for_abilities(abilities) -> list[dict]:
    return [spec for ability, spec in SPECS if ability in abilities]


class ToolBox:
    """Runs tools. The permission is checked again here, whatever the LLM was shown."""

    def __init__(self, abilities, handlers: dict[str, Callable[..., Awaitable]]):
        self.abilities = frozenset(abilities)
        self.handlers = handlers
        unknown = set(handlers) - set(ABILITY)
        assert not unknown, unknown

    @property
    def specs(self) -> list[dict]:
        return [s for s in for_abilities(self.abilities) if s["function"]["name"] in self.handlers]

    async def run(self, name: str, arguments: str) -> dict:
        if ABILITY.get(name) not in self.abilities or name not in self.handlers:
            return {"ok": False, "error": "This ability is off for this meeting."}
        spec = next(s for _, s in SPECS if s["function"]["name"] == name)["function"]["parameters"]
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return {"ok": False, "error": "The arguments were not valid JSON."}
        if not isinstance(args, dict) or any(not args.get(r) for r in spec["required"]):
            return {"ok": False, "error": f"Needed: {', '.join(spec['required'])}."}
        args = {k: v for k, v in args.items() if k in spec["properties"] and v not in (None, "")}
        try:
            result = await self.handlers[name](**args)
        except Exception as exc:  # a failed tool is reported in speech, never a crash
            return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        return {"ok": True, **(result or {})}
