"""What changed in the list of people, line by line. Called where the list is saved (people.py), so no way of changing it is forgotten."""
from __future__ import annotations

import history
import people
import plugins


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
    old_names = {people.group_key(before['groups'], name): name for name in before['groups']}
    renamed = {old_names[key]: name for name in after['groups'] for key in [people.group_key(after['groups'], name)] if old_names.get(key, name) != name}

    def levels(groups, name):
        return {area: level for area, level in groups[name].items() if area in people.AREAS}
    for name in [name for name in before['groups'] if name not in after['groups'] and name not in renamed]:
        history.add('group.removed', root=root, name=name)
    for old, name in renamed.items():
        history.add('group.renamed', root=root, name=name, before=old)
    for name in after['groups']:
        old, rights = next((one for one, now in renamed.items() if now == name), name), levels(after['groups'], name)
        if old not in before['groups']:
            history.add('group.added', root=root, name=name, rights=rights)
        elif levels(before['groups'], old) != rights:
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
            if old.get('manages', []) != person.get('manages', []):
                history.add('person.manages', **who, services=[plugins.get('services', slug).LABEL for slug in person.get('manages', [])])
            for what in ('roles', 'groups'):
                if sorted(renamed.get(one, one) for one in old[what]) != sorted(person[what]):
                    history.add('person.' + what, **who, **{what: person[what]})
