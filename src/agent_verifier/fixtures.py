"""Run the fixtures that a pack carries. Each check needs both kinds: one that it finds something in, which shows that it
can fail, and one that it leaves alone, which shows that it does not fail at everything."""
from agent_verifier.compose import compile_plan
from agent_verifier.ext import checks_of


def problems(pack):
    """What is wrong with a pack's fixtures, as lines."""
    out = []
    have = {(f.check, f.finds) for f in pack.fixtures}
    checks = checks_of(pack)
    if not checks:
        out.append('%s makes no check with its default settings' % pack.name)
    for c in checks:
        if (c.name, True) not in have:
            out.append('%s has no fixture that it must find something in, so nothing shows that it can fail' % c.name)
        if (c.name, False) not in have:
            out.append('%s has no fixture that it must leave alone, so nothing shows that it can pass' % c.name)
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
