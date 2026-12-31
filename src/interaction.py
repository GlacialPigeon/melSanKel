"""Shared prompts: one look for every question; a pause never completes a step.

- `ask`     a value:   `<What> [default: ...]: `; only `(optional)` and `(hidden)` are marked, everything else is needed
- `choice`  a number:  `Choice: `, options one per line above it; there is no
             default, Enter only shows the prompt again (49)
- `confirm` a manual step: `1`/`y`/`yes` continue, `2`/`n`/`no` pause
"""
import getpass
import os
import sys
from terminal_format import after_input, blank_line, command_block, count_rows
from terminal_format import output as print
from terminal_format import status


class Paused(Exception):
    pass


def paused(configured=True):
    blank_line()
    print('  Installation paused. Resume with:')
    command_block('bash install.sh continue' if configured else 'bash install.sh')


def reject(what, reason):
    """Say what was checked, never only "Invalid"."""
    status('  ', f'{what.strip()}: {reason}', 'error')


def _read(prompt, secret=False):
    """One answer. Ctrl+C and Ctrl+D leave the cursor behind the question, so the line is ended before anything else is said."""
    while True:
        count_rows(prompt)
        try:
            value = getpass.getpass(prompt) if secret else input(prompt)
            break
        except (KeyboardInterrupt, EOFError):
            sys.stdout.write('\n')
            after_input()
            raise
        except UnicodeDecodeError:  # Backspace in some terminals takes only half of a letter such as č
            after_input()
            status('  ', 'That was not readable. Type it again.', 'error')
    after_input()
    return value


def ask(what, *, default=None, secret=False, optional=False, check=None, strip=True, key=None, called=None):
    """Ask for one value in the shared form and return it.

    `check(value)` returns None when the value is acceptable, otherwise a short
    statement of what was checked. Secrets are read hidden and never echoed.
    `called`: what a wrong answer is called, when the question is longer than that.
    End of input raises EOFError, which callers treat as a pause.

    `key` names the question for prepared answers (answers.py): a value given there is used without
    asking, and it must pass `check`. A typed non-secret answer is recorded for --save-answers.
    """
    what = what.strip()
    what = what[:1].upper() + what[1:]
    if key:
        import answers
        prepared = answers.lookup(key, secret=secret)
        if prepared is not None:
            value = str(prepared).strip() if strip else str(prepared)
            reason = check(value) if (check and value) else None
            if reason:
                raise answers.AnswerError(f'{key}: {reason}')
            print(f'  {what}: ' + ('(hidden, from the prepared secrets)' if secret else f'{value} (from the prepared answers)'))
            if not secret:
                answers.record(key, value)
            return value
    qualifiers = []
    if optional and default in (None, '') and '(Enter ' not in what and 'empty' not in what:
        qualifiers.append('optional')  # unless the question itself says what an empty answer does
    if secret:
        qualifiers.append('hidden')
    shown = f' [default: {default}]' if default not in (None, '') else ''
    prompt = f'  {what}{shown}{" (" + ", ".join(qualifiers) + ")" if qualifiers else ""}: '
    while True:
        raw = _read(prompt, secret)
        value = raw.strip() if strip else raw
        if not value and default not in (None, ''):
            value = str(default)
        if not value and not optional:
            reject(called or what, 'a value is required.')
            continue
        reason = check(value) if (check and value) else None
        if reason:
            reject(called or what, reason)
            continue
        if key and not secret:
            import answers
            answers.record(key, value)
        return value


def ask_back(what):
    """A secret typed once more to confirm it: exactly one line, and an empty answer is only a wrong one."""
    return _read(f'  {what} (hidden): ', True).strip()


def choice(valid=None, *, label='Choice', yes_no=False):
    """Ask for one of the listed numbers. There is no default (49).

    Enter alone selects nothing and says nothing: the prompt is shown again.
    With `yes_no` (a two-option confirmation) `y`/`yes` mean the first option
    and `n`/`no` the second. End of input raises EOFError, a pause for callers.
    """
    allowed = [str(item) for item in (valid if valid is not None else ('1', '2'))]
    while True:
        value = _read(f'  {label}: ').strip().lower()
        if not value:
            continue
        if yes_no and len(allowed) == 2:
            value = {'y': allowed[0], 'yes': allowed[0], 'n': allowed[1], 'no': allowed[1]}.get(value, value)
        if value in allowed:
            return value
        if len(allowed) == 2:
            print(f'  Choose {allowed[0]} or {allowed[1]}.')
        else:
            print('  Choose a listed number.')


def choices(valid, *, optional=False, alone=()):
    """Ask for one or more of the listed numbers, with spaces or commas between them. The answer is in the order of the list.

    `alone`: numbers that cannot be combined, such as a pause. With `optional` Enter alone means none of them.
    """
    while True:
        typed = set(_read('  Choice: ').replace(',', ' ').split())
        if not typed and optional:
            return []
        if typed and typed <= set(valid) and (len(typed) == 1 or not typed & set(alone)):
            return [item for item in valid if item in typed]
        if typed:
            print('  Choose listed numbers, for example 1 2.')


def leave() -> str:
    """The last answer: there is an installation to pause, or a command that is only stopped (`mlsk access`)."""
    return 'Stop' if os.environ.get('MLSK_ACCESS') else 'Pause installation'


def confirm(question, answer='Settings are ready, continue'):
    """A manual step: `1`, `y` and `yes` continue; `2`, `n` and `no` pause.

    Enter does nothing, so a stray Enter never marks the step done or paused.
    Ctrl+C and end of input pause, as before.
    """
    blank_line()
    print('  ' + question + '\n')
    print('  [1] ' + answer)
    print(f'  [2] {leave()}\n')
    try:
        value = choice(('1', '2'), yes_no=True)
    except EOFError:
        raise Paused() from None
    if value == '1':
        return
    raise Paused()


if __name__ == '__main__':
    try:
        confirm(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'Settings are ready, continue')
    except (Paused, KeyboardInterrupt):
        paused()
        sys.exit(3)
