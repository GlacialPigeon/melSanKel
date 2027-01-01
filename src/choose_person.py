"""One person out of the list: with a few people a menu, with many a part of the name (finding 113)."""
import unicodedata

import interaction
from terminal_format import blank_line, output as print, status

FEW = 15  # with more people than this nobody is listed unasked


def _plain(text: str) -> str:
    return unicodedata.normalize('NFKD', text.translate(str.maketrans('đĐ', 'dD'))).encode('ascii', 'ignore').decode().casefold()


def matching(entries, typed: str) -> list:
    """Those whose name or address has it; `zig` finds `Žiga` too."""
    wanted = _plain(typed)
    return [entry for entry in entries if wanted in _plain(entry['name']) or wanted in _plain(entry['email'])]


def _menu(entries):
    """The chosen one, or None for `Go back`."""
    blank_line()
    for number, entry in enumerate(entries, 1):
        print(f"  [{number}] {entry['name']}, {entry['email']}")
    print(f'  [{len(entries) + 1}] Go back')
    blank_line()
    picked = int(interaction.choice(tuple(str(number) for number in range(1, len(entries) + 2))))
    return entries[picked - 1] if picked <= len(entries) else None


def choose(entries, question: str):
    if len(entries) <= FEW:
        print('  ' + question)
        return _menu(entries)
    while True:
        typed = interaction.ask(question + ' Type a part of the name (Enter goes back)', optional=True)
        if not typed:
            return None
        found = matching(entries, typed)
        if not found:
            status('', f'Nobody on the list has "{typed}" in the name or the address', 'error')
        elif len(found) > FEW:
            print(f'  {len(found)} people have that. Type more of the name.')
        else:
            return _menu(found)


def counted(people, groups) -> str:
    """`50 people: Sales 20, Warehouse 15`."""
    sizes = {name: sum(name in person['groups'] for person in people) for name in groups}
    shown = ', '.join(f'{name} {size}' for name, size in sorted(sizes.items(), key=lambda item: -item[1]) if size)
    return f'{len(people)} people' + (f': {shown}' if shown else '')
