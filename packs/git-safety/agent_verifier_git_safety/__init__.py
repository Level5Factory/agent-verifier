"""The pack `git-safety`: a push leaves the protected branches as they should be.

  git-safety.branches   a protected branch is not deleted, not rewritten and, unless `direct` allows it, not pushed to;
                        it exists only where `protected` or `protected_tags` names one
  git-safety.history    what is pushed grows from the repository's own first commit; it exists only where `roots` names that

It reads a push as git describes it to a pre-push hook: `verify run pre-push --push`."""
from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import idle, matches

HEADS, TAGS = 'refs/heads/', 'refs/tags/'
REWRITES = {'deleted': 'would be deleted', 'forced': 'would lose commits it has now',
            'unknown': 'has commits that this clone lacks, so the push would drop them'}


def checks(s):
    given = [*s['protected'], *s['protected_tags']]
    wrong = [x for x in given if x in idle(given) or x.startswith('refs/')]
    if wrong:                           # it would protect nothing, and pass
        raise ValueError('%s names no branch or tag (write main, or release/**)' % ', '.join(wrong))

    def branches(i):
        for p in i.parts:
            if p.kind != 'ref':
                continue
            kind, name = ('branch', p.name.removeprefix(HEADS)) if p.name.startswith(HEADS) else \
                ('tag', p.name.removeprefix(TAGS))
            if not matches(name, s['protected'] if kind == 'branch' else s['protected_tags']):
                continue
            if p.text in REWRITES:
                yield Finding('git-safety.branches', p.name, 'the protected %s %s %s' % (kind, name, REWRITES[p.text]),
                              'leave it in place' if p.text == 'deleted' else 'make a new tag' if kind == 'tag' else
                              'fetch, and add your commits on top')
            elif kind == 'tag' and p.text == 'updated':
                yield Finding('git-safety.branches', p.name, 'the protected tag %s would move' % name, 'make a new tag')
            elif kind == 'branch' and p.text == 'updated' and not s['direct']:
                yield Finding('git-safety.branches', p.name, 'the protected branch %s takes no direct push' % name,
                              'push another branch, and open a change request')

    def history(i):
        for p in i.parts:
            if p.kind == 'root' and p.text not in s['roots']:
                yield Finding('git-safety.history', 'commit %s' % p.text[:9], 'the push carries another history: this '
                              'first commit is not the repository\'s', 'clone the repository again, and move your work there')

    reads = frozenset({'push'})
    made = [(given, Check('git-safety.branches', branches, reads, ENFORCE, 'structural')),
            (s['roots'], Check('git-safety.history', history, reads, ENFORCE, 'structural'))]
    return [check for told, check in made if told]      # one that is told nothing to look for would always pass


def _push(state, ref='refs/heads/main', kind='ref'):
    return Input('push', (Part(ref, state, kind),))


FIXTURES = [
    *[Fixture('git-safety.branches', True, _push(x)) for x in ('deleted', 'forced', 'unknown', 'updated')],
    Fixture('git-safety.branches', True, _push('forced'), {'direct': True}),
    Fixture('git-safety.branches', True, _push('updated', 'refs/tags/v1.0'), {'protected_tags': ['v*']}),
    Fixture('git-safety.branches', False, _push('updated'), {'direct': True}),
    Fixture('git-safety.branches', False, _push('created')),
    Fixture('git-safety.branches', False, _push('forced', 'refs/heads/soup')),
    Fixture('git-safety.history', True, _push('a1' * 20, 'root', 'root'), {'roots': ['b2' * 20]}),
    Fixture('git-safety.branches', False, _push('created', 'refs/tags/v1.0'), {'protected_tags': ['v*']}),
    Fixture('git-safety.history', False, _push('updated'), {'roots': ['b2' * 20]}),
    Fixture('git-safety.history', False, _push('b2' * 20, 'root', 'root'), {'roots': ['b2' * 20]}),
]

pack = Pack('git-safety', (1, 0), checks, {
    'protected': ['main', 'master'],    # branches, as path patterns: release/**
    'protected_tags': [],
    'direct': False,                    # whether a protected branch may be pushed to, as long as nothing is lost
    'roots': [],                        # the full ids of the repository's first commits; none given, none checked
}, FIXTURES)
