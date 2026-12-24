"""What the senders' command lines (tg, slack) have in common."""

HELP_FLAGS = {"--help", "-h"}


def asks_for_help(args):
    """Whether a command is only asked how it's used; after a "--", a help flag is text like any other."""
    options = args[:args.index("--")] if "--" in args else args
    return not HELP_FLAGS.isdisjoint(options)
