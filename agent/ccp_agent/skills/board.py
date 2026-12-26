"""The agent's side of the whiteboard (section 7.2). Shapes and layout are made in the bot page."""

from __future__ import annotations

from .showcase import NeedsYes


class Board:
    def __init__(self, command, emit, *, can_create: bool):
        self.command, self.emit, self.can_create = command, emit, can_create
        self.items: list[dict] = []
        self.is_open = False
        self.changed = False

    async def open(self) -> None:
        if self.is_open:
            return
        result = await self.command("whiteboard_open", timeout=30, create=self.can_create)
        if not result.get("open"):
            raise RuntimeError("the whiteboard is not open yet; ask the host to open it once from the Jitsi menu")
        self.is_open = True

    def update(self, items: list[dict]) -> None:
        """The page reports the board's items whenever anyone changes it."""
        self.items, self.changed = items, True

    def listing(self) -> list[dict]:
        """Short enough for the talk lane: id, kind, text and who made it."""
        return [{"id": i["id"], "kind": i["kind"], "text": i.get("text", "")[:60], "by": i["by"]} for i in self.items]

    async def op(self, op: str, **args) -> dict:
        await self.open()
        return await self.command("board_op", timeout=30, op=op, **args)

    async def draw_diagram(self, mermaid: str, title: str) -> dict:
        result = await self.op("diagram", mermaid=mermaid[:8000], title=title[:120])
        return {"id": result.get("id", "")}

    async def add_sticky(self, text: str, author: str, group: str = "") -> dict:
        result = await self.op("sticky", text=text[:240], author=author[:60], group=group[:60])
        return {"id": result.get("id", "")}

    async def heading(self, text: str) -> dict:
        return await self.op("heading", text=text[:160])

    async def group_stickies(self, groups: list) -> dict:
        clean = [
            {"name": str(g.get("name", ""))[:60], "ids": [str(i) for i in g.get("ids") or []]}
            for g in groups
            if isinstance(g, dict) and g.get("ids")
        ]
        if not clean:
            raise ValueError("no groups were given")
        await self.op("group", groups=clean)
        return {"groups": [g["name"] for g in clean]}

    def _people_items(self, ids: list[str]) -> list[dict]:
        wanted = set(ids)
        return [i for i in self.items if i["id"] in wanted and i["by"] != "ccp"]

    async def edit_board(self, ids: list, change: dict | None = None) -> dict:
        allowed = {k: v for k, v in (change or {}).items() if k in ("text", "color", "dx", "dy")}
        return await self._careful("edit", [str(i) for i in ids], "change", change=allowed)

    async def remove_from_board(self, ids: list) -> dict:
        return await self._careful("remove", [str(i) for i in ids], "remove")

    async def _careful(self, op: str, ids: list[str], verb: str, **args) -> dict:
        """People's items need the host's yes. The page refuses them too without `confirmed`."""
        theirs = self._people_items(ids)

        async def do():
            result = await self.op(op, ids=ids, confirmed=bool(theirs), **args)
            return {"changed": result.get("changed", 0)}

        if theirs:
            names = "، ".join((i.get("text") or i["kind"])[:30] for i in theirs[:3])
            raise NeedsYes(f"{verb} {len(theirs)} item(s) made by people: {names}", do)
        return await do()

    async def tidy(self) -> dict:
        return await self.op("tidy")

    async def save(self) -> None:
        if not self.is_open or not self.changed:
            return
        self.changed = False
        result = await self.command("board_op", timeout=30, op="export")
        if result.get("scene"):
            self.emit("board.saved", scene=result["scene"], image=result.get("image", ""))
