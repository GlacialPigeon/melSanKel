"""The notification channels that a person can choose: one file each in src/notifiers/, and one word for all of them.

The rest of the program asks here and never compares the saved word itself."""
import plugins

ALL = 'both'  # the saved word for every channel


def every() -> list[str]:
    return [notifier.ID for notifier in plugins.load('notifiers')]


def known(setting) -> bool:
    """True for a word that the configuration may hold."""
    return setting == ALL or setting in every()


def uses(setting, name: str) -> bool:
    """True when the saved word (one channel, or all) includes this channel."""
    return setting == name or setting == ALL


def chosen(setting) -> list:
    """The notifiers behind the saved word, in their order."""
    return [notifier for notifier in plugins.load('notifiers') if uses(setting, notifier.ID)]


def with_added(setting, name: str) -> str:
    """The word to save after one more channel was connected."""
    return setting if uses(setting, name) else ALL
