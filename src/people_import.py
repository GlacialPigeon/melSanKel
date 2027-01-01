"""A table of people from Excel or another program, as CSV (`mlsk people import FILE`): what is in it, what is new and what is wrong.

It changes nothing. Whoever asks gets the new list and saves it with people.save, or shows `as_data`."""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from pathlib import Path

import people

COLUMNS = ('name', 'email', 'roles', 'groups', 'manages')
NEEDED = ('name', 'email')
ALSO = {'e-mail': 'email', 'role': 'roles', 'group': 'groups'}  # other usual ways to write a column
MOST = 5_000_000  # bytes; a list of people is never this long


def _text(raw: bytes) -> str:
    """Excel writes UTF-8, UTF-16 or the code page of Windows, depending on what was chosen there."""
    if raw.startswith(b'PK'):
        raise people.Problems('This is an Excel file. In Excel choose Save as and the type CSV UTF-8')
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        encodings = ('utf-16',)
    else:
        encodings = ('utf-8-sig', 'cp1250')
    for encoding in encodings:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise people.Problems('The file cannot be read. Save it as CSV UTF-8')


def _rows(text: str) -> list:
    """(line, cells) of every line that is not empty. The separator is the one of the first line."""
    lines, skipped = text.splitlines(keepends=True), 0
    if lines and re.fullmatch(r'sep=.\s*', lines[0], re.IGNORECASE):  # Excel writes and hides this line
        lines, skipped = lines[1:], 1
    first = next((line for line in lines if line.strip()), '')
    separator = max(';,\t', key=first.count)
    reader, found = csv.reader(io.StringIO(''.join(lines), newline=''), delimiter=separator), []
    try:
        for cells in reader:
            cells = [' '.join(cell.split()) for cell in cells]
            if any(cells):
                found.append((reader.line_num + skipped, cells))
    except csv.Error:
        raise people.Problems(f'Line {reader.line_num + skipped} is not written correctly') from None
    return found


def _head(cells: list) -> list:
    names = [ALSO.get(cell.casefold(), cell.casefold()) for cell in cells]
    while names and not names[-1]:
        names.pop()
    if not set(NEEDED) <= set(names):
        raise people.Problems('The first line must name the columns: ' + ', '.join(COLUMNS) + '. Only name and email are needed')
    found = [f'The column {cells[number] or number + 1} is not known here. Delete it, or use ' + ', '.join(COLUMNS)
             for number, name in enumerate(names) if name not in COLUMNS]
    found += [f'The column {name} is there twice' for name, times in Counter(names).items() if times > 1 and name in COLUMNS]
    if found:
        raise people.Problems(*found)
    return names


def _several(cell: str) -> list:
    """More names in one cell. Not with spaces between them, because a group can be called Project North."""
    return [' '.join(part.split()) for part in re.split(r'[,;|]', cell) if part.strip()]


class Import:
    """`new`, `known`: people; `groups`: {new group: rights}; `data`: the whole list afterwards;
    `wrong`: [(line or None, reason)], and then nothing may be saved."""

    def __init__(self, data: dict, raw: bytes):
        self.new, self.known, self.groups, self.wrong, self.data = [], [], {}, [], data
        try:
            rows = _rows(_text(raw))
            head = _head(rows[0][1]) if rows else []
        except people.Problems as problems:
            self.wrong = [(None, found) for found in problems.found]
            return
        if len(rows) < 2:
            self.wrong = [(None, 'There are no people in the file')]
            return
        listed = {person['email'].casefold(): person for person in data['people']}
        spelled, lines = {name.casefold(): name for name in data['groups']}, {}
        for line, cells in rows[1:]:
            person, problems = self._person(head, cells, spelled)
            key = person['email'].casefold()
            if key and key in lines:
                problems.append(f'{person["email"]} is also in line {lines[key]}')
            lines.setdefault(key, line)
            self.wrong += [(line, problem) for problem in problems]
            if problems:
                continue
            if key in listed:
                self.known.append(listed[key])
                continue
            self.groups.update({name: {} for name in person['groups'] if name not in data['groups']})
            self.new.append(person)
        if self.wrong:
            return
        try:
            self.data = people.checked({**data, 'groups': {**data['groups'], **self.groups}, 'people': [*data['people'], *self.new]})
        except people.Problems as problems:
            self.wrong = [(None, found + ('. Write owner in the column roles of one person' if found == 'The list needs an owner' else ''))
                          for found in problems.found]
            return
        self.new = self.data['people'][len(data['people']):]  # in the full form, with the names of the services as the list has them

    @staticmethod
    def _person(head, cells, spelled):
        """(person, what is wrong with the line). The rules are the ones of the list itself."""
        cell = dict.fromkeys(COLUMNS, '') | dict(zip(head, cells))
        email = cell['email']
        who = cell['name'] or email or 'This person'
        groups = [spelled.setdefault(name.casefold(), name) for name in _several(cell['groups'])]
        person = {'id': people.new_id(), 'name': cell['name'], 'email': email, 'roles': [role.casefold() for role in re.split(r'[\s,;|]+', cell['roles']) if role] or ['user'],
                  'groups': list(dict.fromkeys(groups))}
        if cell['manages']:
            person['manages'] = _several(cell['manages'])
        if any(cells[len(head):]):
            return person, [f'{who}: there is more in this line than columns in the first line']
        if any(not letter.isprintable() for text in cells for letter in text):
            return {**person, 'email': ''}, ['There is a letter in this line that cannot be shown. Write the line again']
        wrong = [f'{who}: {email} is not an email address'] if email and people.email_problem(email) else []
        try:
            people.checked({'groups': {name: {} for name in groups}, 'people': [{**person, 'email': 'ana@example.com' if wrong else email}, {
                'name': 'Owner', 'email': 'owner@example.invalid', 'roles': ['owner']}]})
        except people.Problems as problems:
            wrong += problems.found
        return person, wrong

    def __len__(self):
        return len(self.new) + len(self.known)

    def members(self) -> dict:
        """{group: how many of the new people}, the largest first."""
        return dict(Counter(group for person in self.new for group in person['groups']).most_common())

    def with_rights(self) -> list:
        """The new people who get more than the services."""
        return [person for role in ('owner', 'it') for person in self.new if role in person['roles'] and (role == 'owner' or 'owner' not in person['roles'])]

    def as_data(self) -> dict:
        """The same for another program, without anything secret."""
        return {'version': 1, 'new': [dict(person) for person in self.new], 'known': [{'id': person['id'], 'name': person['name'], 'email': person['email']} for person in self.known],
                'new_groups': list(self.groups), 'problems': [{'line': line, 'text': text} for line, text in self.wrong]}


def read(data: dict, file) -> Import:
    """Raises OSError when the file cannot be opened."""
    with open(Path(file), 'rb') as stream:
        raw = stream.read(MOST + 1)
    if len(raw) > MOST:
        raise OSError('the file is too long for a list of people')
    return Import(data, raw)
