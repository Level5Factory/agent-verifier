"""The pack `readings`: what goes out has been read before, by every reader that `by` names, in exactly this version.

  readings.done    each commit, tag and message has a note of each reader that says so and nothing more, and in a push the
                   note on what a branch or tag leads to also names that branch or tag

A reader leaves the note with git itself: `git notes --ref=leaks/reader add -m "nothing found, claude/soup too" COMMIT`. Git ties it
to the id of the commit, so whatever changes the commit leaves the new one without a note. It does not push notes by itself.
A text that is no commit, such as that of a change request, goes by the id that `git hash-object FILE` gives.

Each line of a note is "nothing found", alone or with names as above ("nothing found, claude/soup, v1 too"). Any other word may
tell of a fault, so the note no longer counts.

The check tells that a note is there, not who wrote it. Name it after whatever finds something wrong at no cost, as in
`gate = ["disclosure", "readings"]`: nobody then reads what has to change anyway."""
import re

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part


def cleared(text, says):
    """The names that a note clears beside its commit. None if it says anything else, as when somebody adds what they found later."""
    names: set[str] = set()
    lines = [' '.join(x.split()) for x in text.splitlines() if x.strip()]
    for line in lines:
        m = re.fullmatch(r'(?i:%s)(?:, (\S+(?:, \S+)*) too)?\.?' % re.escape(says), line)
        if not m:
            return None
        names.update((m[1] or '').split(', '))
    return names if lines else None


def checks(s):
    by, says = tuple(s['by']), ' '.join(s['says'].split())
    if not says:                        # any note would do, also one that names a fault
        raise ValueError('says must not be empty')
    if not all(map(str.strip, by)):
        raise ValueError('by must not hold an empty name')
    fix = 'have it read, then: git notes --ref=NAME add -f -m "%s, BRANCH too" ID' % says

    def done(i):
        if not by:                      # and not a suite without a check: a gate would go on, and nobody has read anything
            raise LookupError('nobody is named who reads what goes out: set by, as in by = ["leaks/reader"]')
        read, where = {}, {}            # (id, reader) -> the names that their note clears, and id -> how to name it
        for p in i.parts:
            where.setdefault(p.commit, 'commit %s' % p.commit[:9] if i.surface == 'commits' else p.name)
        for at in where:
            if not at:
                raise LookupError('nobody looked for notes on this kind of input')
            notes = dict(i.notes.get(at, ()))
            for name in by:
                names = cleared(notes.get(name, ''), says)
                if names is None:
                    yield Finding('readings.done', where[at], 'the note of %s%s %s' % (
                        name, '' if i.surface == 'commits' else ' on ' + at, 'says something other than "%s"' % says if name in notes else 'is missing'), fix)
                else:
                    read[at, name] = names
        for p in (p for p in i.parts if p.kind == 'branch' and i.to):       # without a destination, nobody chose the names
            for name in by:
                if p.text not in read.get((p.commit, name), {p.text}):
                    yield Finding('readings.done', '%s %s' % (p.name, p.text), 'the note of %s on commit %s does not name it' % (name, p.commit[:9]), fix)

    return [Check('readings.done', done, frozenset({'commits', 'message'}), ENFORCE, 'structural', notes=by, alone=True)]


AT, BY = '1a2b3c4d5e' * 4, {'by': ['leaks/author', 'leaks/reader']}
READ = (('leaks/author', 'Nothing found, claude/soup too.\n'), ('leaks/reader', 'nothing found\n\nnothing  found, claude/soup, v1 too\n'))


def _pushed(*notes, branch='claude/soup', to='https://git.example/kitchen/menus'):
    parts = (Part('branch', branch, 'branch', commit=AT), Part('commit 1a2b3c4d5', 'Add soup', 'commit', commit=AT), Part('menu.md', 'Soup', commit=AT))
    return Input('commits', parts, to=to, notes={AT: notes} if notes else {})


def _message(**notes):
    return Input('message', (Part('reply.md', 'Soup.', 'message', commit=AT),), **notes)


FIXTURES = [
    Fixture('readings.done', False, _pushed(*READ), BY),
    Fixture('readings.done', False, _pushed(*READ, branch='v1'), {'by': ['leaks/reader']}),
    Fixture('readings.done', True, _pushed(), BY),
    Fixture('readings.done', True, _pushed(READ[0]), BY),
    *[Fixture('readings.done', True, _message(notes={AT: (READ[0], ('leaks/reader', x))}), BY) for x in (
        'line 3: a name. Else nothing found', 'nothing found\n\nline 3: a name', 'nothing foundation', 'nothing found, but the name in line 3 too',
        'nothing found, v1 too, but line 3 holds a name', 'nothing found in line 1', ' \n')],
    Fixture('readings.done', False, _pushed(('leaks/reader', 'No  leak, claude/soup too')), {'by': ['leaks/reader'], 'says': ' no leak'}),
    *[Fixture('readings.done', True, _pushed(*READ, branch=x), BY) for x in ('soup', 'claude/soup-2', 'claude', 'v2', 'found', 'too')],
    Fixture('readings.done', False, _pushed(*READ, branch='v2', to=''), BY),
    Fixture('readings.done', False, _message(notes={AT: READ}), BY),
    Fixture('readings.done', True, _message(notes={'ab' * 20: READ}), BY),
]

pack = Pack('readings', (1, 2), checks, {
    'by': [],                           # the names of the readers' notes, such as leaks/reader for refs/notes/leaks/reader; without one, no run passes
    'says': 'nothing found',            # what a note says that finds nothing, in capitals or not
}, FIXTURES)
