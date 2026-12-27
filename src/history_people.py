"""What changed in the list of people, line by line. Called where the list is saved (people.py), so no way of changing it is forgotten."""
from __future__ import annotations

import history


def _pairs(before, after):
    """(person before or None, person now or None). The same person is known by the id, then by the address."""
    old = {person['id']: person for person in before['people']}
    by_address = {person['email'].casefold(): person['id'] for person in before['people']}
    now = {person['id'] for person in after['people']}
    for person in after['people']:
        same = person['id'] if person['id'] in old else by_address.get(person['email'].casefold())
        yield (old.pop(same) if same in old and (same == person['id'] or same not in now) else None), person
    for person in old.values():
        yield person, None


def record(root, before, after) -> None:
    for name in [name for name in before['groups'] if name not in after['groups']]:
        history.add('group.removed', root=root, name=name)
    for name, rights in after['groups'].items():
        if name not in before['groups']:
            history.add('group.added', root=root, name=name, rights=rights)
        elif before['groups'][name] != rights:
            history.add('group.rights', root=root, name=name, rights=rights)
    for old, person in _pairs(before, after):
        who = {'root': root, 'id': (person or old)['id'], 'name': (person or old)['name']}
        if not old:
            history.add('person.added', **who, roles=person['roles'], groups=person['groups'])
        elif not person:
            history.add('person.removed', **who)
        else:
            if old['name'] != person['name']:
                history.add('person.name', **who, before=old['name'])
            if old['email'] != person['email']:
                history.add('person.email', **who)
            for what in ('roles', 'groups'):
                if old[what] != person[what]:
                    history.add('person.' + what, **who, **{what: person[what]})
