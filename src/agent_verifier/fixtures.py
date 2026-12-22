"""Run the fixtures that a pack carries. Each check needs both kinds: one that it finds something in, which shows that it
can fail, and one that it leaves alone, which shows that it does not fail at everything."""
from agent_verifier.compose import compile_plan
from agent_verifier.ext import checks_of


def problems(pack, settings=None):
    """What is wrong with a pack's fixtures, as lines. A setting can bring a check with it, so what counts is every check
    that the pack makes with its defaults, with `settings`, or with those of a fixture."""
    out = []
    have = {(f.check, f.finds) for f in pack.fixtures}
    names = {c.name for s in ({}, settings, *(f.settings for f in pack.fixtures)) for c in checks_of(pack, s)}
    if not names:
        out.append('%s makes no check' % pack.name)
    for name in sorted(names):
        if (name, True) not in have:
            out.append('%s has no fixture that it must find something in, so nothing shows that it can fail' % name)
        if (name, False) not in have:
            out.append('%s has no fixture that it must leave alone, so nothing shows that it can pass' % name)
    for n, f in enumerate(pack.fixtures):
        where = '%s: fixture %d' % (f.check, n)
        check = next((c for c in checks_of(pack, f.settings) if c.name == f.check), None)
        if check is None:
            out.append('%s names no check of the pack' % where)
            continue
        report = compile_plan(check)(f.input)
        out += ['%s: %s' % (where, e) for _, e in report.errors]
        if report.errors:
            continue
        if not report.ran:
            out.append('%s is on the surface %s, which the check does not read' % (where, f.input.surface))
        elif f.finds and not report.findings:
            out.append('%s gives no finding' % where)
        elif not f.finds and report.findings:
            out.append('%s gives a finding: %s' % (where, report.findings[0].why))
    return out
