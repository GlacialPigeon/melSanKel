"""What changed in the saved settings, for the history (src/history.py). Called where each file is saved, so every way of changing it counts."""
from __future__ import annotations

import history

BOT = {'enabled': 'telegram.bot', 'actions': 'telegram.actions', 'danger': 'telegram.danger'}


def backups(root, before, after) -> None:
    """`before`: the settings until now, or None."""
    import backup_settings as rules
    before = before or rules.new_settings()
    old, new = rules.selected(before), rules.selected(after)
    for name in old:
        if name not in new:
            history.add('backup.destination_removed', root=root, id=name, destination=rules.LABELS[name])
    for name in new:
        label = rules.LABELS[name]
        if name not in old:
            history.add('backup.destination_added', root=root, id=name, destination=label)
        elif name == 'local' and before['local']['path'] != after['local']['path']:
            history.add('backup.destination_changed', root=root, id=name, destination=label)
        copies, limit = after['retain'].get(name), after['limits'].get(name, 0)
        if name in old and (copies, limit) != (before['retain'].get(name), before['limits'].get(name, 0)):
            history.add('backup.copies', root=root, id=name, destination=label, copies=copies, limit=rules.limit_text(limit))
    if new and before['schedule'] != after['schedule']:
        history.add('backup.schedule', root=root, schedule=rules.when(after['schedule']))


def checks(root, before, after) -> None:
    for name in after:
        if after[name] != before.get(name):
            history.add('setting.changed', root=root, id=name, name=name, to=after[name], before=before.get(name))


def bot(root, before, after) -> None:
    for name, event in BOT.items():
        if bool(before.get(name)) != bool(after.get(name)):
            history.add(event, root=root, on=bool(after.get(name)))
