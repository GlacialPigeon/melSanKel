"""The languages that Paperless can read: from what a person types, a name or a code, to the codes of Tesseract.

`ocr_languages.json` is only for this check: `languages` has a package in the system of the image, `missing` is on the official list and has none."""
import difflib
import json
import re
from pathlib import Path

PAGE = 'https://tesseract-ocr.github.io/tessdoc/Data-Files-in-different-versions.html'


def _plain(text):
    return ' '.join(re.sub(r'[^\w]+', ' ', text.casefold().replace('_', ' ')).split())


def _names(code, name):
    """How a person can call it: the code, the whole name, and every name of the official row on its own."""
    short = re.sub(r'\(.*?\)', '', name)
    return {_plain(item) for item in (code, name, short, short.replace(', Modern', ''), *short.split(';')) if _plain(item)}


def _load():
    data = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
    return tuple({alias: code for code, name in data[part].items() for alias in _names(code, name)} for part in ('languages', 'missing')), data


def spoken(codes):
    """`slv,eng` in a sentence: Slovenian and English."""
    languages = _load()[1]['languages']
    names = [re.split(r' *[;(]|, Modern', languages.get(code, code))[0] for code in codes.split(',')]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def read(text):
    """(codes with commas between them, what is wrong or None)"""
    (known, missing), data = _load()
    typed, codes = [item.strip() for item in text.split(',') if item.strip()], []
    for item in typed:
        code = known.get(_plain(item))
        if not code:
            if _plain(item) in missing:
                return '', f'{item} cannot be used in Paperless.'
            near = [alias for alias in known if len(_plain(item)) > 3 and alias.startswith(_plain(item) + ' ')] or difflib.get_close_matches(_plain(item), [alias for alias in known if len(alias) > 3], n=1, cutoff=0.75)
            name = re.split(r' *[;(]|, Modern', data['languages'][known[near[0]]])[0] if near else ''
            return '', f'{item} is not known. Did you mean {name}?' if near else f'{item} is not on the list.'
        if code not in codes:
            codes.append(code)
    return ','.join(codes), None if codes else 'at least one language is needed.'
