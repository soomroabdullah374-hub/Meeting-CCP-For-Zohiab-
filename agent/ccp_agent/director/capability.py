"""What the bot page may be asked to do (section 6.1). It has no code for anything else."""

ALLOWED = frozenset(
    {
        "join",
        "leave",
        "publish_audio",
        "publish_video",
        "unpublish_video",
        "whiteboard_open",
        "board_op",
        "send_chat",
        "get_state",
    }
)
BOARD_OPS = frozenset(
    {"diagram", "sticky", "heading", "group", "edit", "remove", "tidy", "list", "export"}
)


class NotAllowed(PermissionError):
    pass


def check(command: str, args: dict) -> None:
    if command not in ALLOWED:
        raise NotAllowed(f"the bot page has no command {command!r}")
    if command == "board_op" and args.get("op") not in BOARD_OPS:
        raise NotAllowed(f"unknown board operation {args.get('op')!r}")
