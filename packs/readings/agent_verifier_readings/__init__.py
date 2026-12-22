"""The pack `readings`: what goes out has been read before, by every reader that `by` names, in exactly this version.

  readings.done    each commit, tag and message has a note of each reader that says so, and in a push the note on the last
                   commit also names the branch or tag

A reader leaves the note with git itself: `git notes --ref=leaks/reader add -m "nothing found, claude/soup too" COMMIT`. Git ties it
to the id of the commit, so whatever changes the commit leaves the new one without a note. It does not push notes by itself.
A text that is no commit, such as that of a change request, goes by the id that `git hash-object FILE` gives.

The check tells that a note is there, not who wrote it. Name it after whatever finds something wrong at no cost, as in
`gate = ["disclosure", "readings"]`: nobody then reads what has to change anyway."""
import re

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part

FIX = 'have it read, then: git notes --ref=NAME add -m "nothing found, BRANCH too" ID'


def checks(s):
    by, says = tuple(s['by']), s['says'].lower()
    if not says.strip():                # any note would do, also one that names a fault
        raise ValueError('says must not be empty')

    def done(i):
        read, where = {}, {}            # (id, reader) -> what the notes say that find nothing, and id -> how to name it
        for p in i.parts:
            where.setdefault(p.commit, 'commit %s' % p.commit[:9] if i.surface == 'commits' else p.name)
        for at in where:
            if not at:
                raise LookupError('nobody looked for notes on this kind of input')
            for name in by:
                notes = [text for whose, text in i.notes.get(at, ()) if whose == name]
                read[at, name] = [text for text in notes if text.strip().lower().startswith(says)]
                if not read[at, name]:
                    yield Finding('readings.done', where[at], 'the note of %s%s %s' % (
                        name, '' if i.surface == 'commits' else ' on ' + at, 'does not say "%s"' % s['says'] if notes else 'is missing'), FIX)
        for p in (p for p in i.parts if p.kind == 'branch' and i.to):       # without a destination, nobody chose the names
            word = re.compile(r'(?<![\w./-])%s(?![\w/-]|\.\w)' % re.escape(p.text))
            for name in by:
                if read[p.commit, name] and not any(word.search(text) for text in read[p.commit, name]):
                    yield Finding('readings.done', '%s %s' % (p.name, p.text), 'the note of %s on commit %s does not name it' % (name, p.commit[:9]), FIX)

    return [Check('readings.done', done, frozenset({'commits', 'message'}), ENFORCE, 'structural', notes=by, alone=True)] if by else []


AT, BY = '1a2b3c4d5e' * 4, {'by': ['leaks/author', 'leaks/reader']}
READ = (('leaks/author', 'Nothing found, claude/soup too.\n'), ('leaks/reader', 'nothing found\n\nclaude/soup, v1'))


def _pushed(*notes, branch='claude/soup', to='https://git.example/kitchen/menus'):
    parts = (Part('branch', branch, 'branch', commit=AT), Part('commit 1a2b3c4d5', 'Add soup', 'commit', commit=AT), Part('menu.md', 'Soup', commit=AT))
    return Input('commits', parts, to=to, notes={AT: notes} if notes else {})


def _message(**notes):
    return Input('message', (Part('reply.md', 'Soup.', 'message', commit=AT),), **notes)


FIXTURES = [
    Fixture('readings.done', False, _pushed(*READ), BY),
    Fixture('readings.done', False, _pushed(*READ, branch='v1'), {'by': ['leaks/reader']}),
    Fixture('readings.done', False, _pushed(('leaks/reader', 'line 3: a name'), *READ), BY),
    Fixture('readings.done', True, _pushed(), BY),
    Fixture('readings.done', True, _pushed(READ[0]), BY),
    Fixture('readings.done', True, _pushed(READ[0], ('leaks/reader', 'line 3: a name in claude/soup. Else nothing found')), BY),
    *[Fixture('readings.done', True, _pushed(*READ, branch=x), BY) for x in ('soup', 'claude/soup-2', 'claude', 'v2')],
    Fixture('readings.done', False, _pushed(*READ, branch='v2', to=''), BY),
    Fixture('readings.done', False, _message(notes={AT: READ}), BY),
    Fixture('readings.done', True, _message(notes={'ab' * 20: READ}), BY),
]

pack = Pack('readings', (1, 2), checks, {
    'by': [],                           # the names of the readers' notes, such as leaks/reader for refs/notes/leaks/reader
    'says': 'nothing found',            # how a note starts that finds nothing, in capitals or not
}, FIXTURES)
