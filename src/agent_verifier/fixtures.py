"""Run the fixtures that a pack carries. A check that no fixture makes fail proves nothing."""
from agent_verifier.compose import compile_plan
from agent_verifier.ext import checks_of


def problems(pack):
    """What is wrong with a pack's fixtures, as lines."""
    out = []
    can_fail = {f.check for f in pack.fixtures if f.finds}
    out += ['%s has no fixture that it must find something in, so nothing shows that it can fail' % c.name
            for c in checks_of(pack) if c.name not in can_fail]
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
