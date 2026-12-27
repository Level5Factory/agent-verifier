"""The command `verify`.

    verify run EVENT [--base REF [--branch NAME] | --all | --push [REMOTE ADDRESS] | --history | --message FILE...]
                     [--quiet | --full | --format json]
                          check a change, the whole repository, a push, every commit that this clone has, or texts about to be sent
    verify decide         read one event of an agent's work as JSON (a message, a tool call before or after it runs, the end
                          of a turn) from standard input, and answer allow, warn, ask or deny (docs/PROTOCOL.md)
    verify serve          stay running, and answer events like that, one on each line, without the time that a start takes
    verify test [PACK...] run the fixtures of the packs, those that suites name when none is given
                          (--damaged: try them damaged as well, to find a check that passes although it could not look)
    verify packs          the packs installed, and the packs configured

Exit codes: 0 pass; 1 a finding at the level enforce (or at --fail-on); 2 wrong use, or a configuration that cannot be
used; 3 a check or the verifier itself could not finish, or no check looked at the input; 4 nothing was checked,
because nothing is configured or the input is empty. A pre-push hook in which git names nothing to push ends with 0 if the
command of the push shows that all is there already, as git takes any other code for a failure. Whoever holds something back
until a pass must accept 0 alone.
For `decide`, 0 means that there is a decision, which may be deny, and with 2, 3 and 4 there is none."""
import argparse
import contextlib
import os
import sys
import traceback

from agent_verifier import compose, config, ext, fixtures, output, protocol, serve
from agent_verifier.check import told
from agent_verifier.edge import repository
from agent_verifier.model import LEVELS, level_number


def _given(text):
    """A value that is not empty. An unset variable in a script leaves an empty one, and must not pass for a choice."""
    if not text.strip():
        raise argparse.ArgumentTypeError('the value is empty')
    return text


def _parser():
    p = argparse.ArgumentParser(prog='verify', description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--root', type=_given, default='.', help='the repository to check')
    p.add_argument('--config', type=_given, metavar='FOLDER', help='the folder that holds verifier.toml, and that the paths in it start '
                   'from (default: the repository to check)')
    sub = p.add_subparsers(dest='command', required=True)
    run = sub.add_parser('run', help='run the suite of an event', usage='verify run EVENT [--base REF [--branch NAME] | --all | --push '
                         '[REMOTE ADDRESS] | --history | --message FILE...] [--quiet | --full | --format FORM] [--fail-on LEVEL]')
    run.add_argument('event')
    what = run.add_mutually_exclusive_group()
    what.add_argument('--base', type=_given, default='main', help='check what the branch adds to this one (default: main)')
    what.add_argument('--all', action='store_true', help='check every file of the repository')
    what.add_argument('--push', nargs='*', metavar='REMOTE ADDRESS', help='check a push, read as git gives it to a pre-push hook, whose '
                      'two arguments a check of the commits needs')
    what.add_argument('--history', action='store_true', help='check every commit of the branches and tags that this clone has')
    what.add_argument('--message', nargs='+', metavar='FILE', help='check texts about to be sent (- is standard input)')
    run.add_argument('--branch', type=_given, help='the name of the branch, where git does not know it because HEAD is detached')
    shape = run.add_mutually_exclusive_group()
    shape.add_argument('--quiet', action='store_true', help='print nothing when all is well, for hooks and scripts')
    shape.add_argument('--full', action='store_true', help='print every finding above the level shadow, every error and every name')
    shape.add_argument('--format', choices=('text', 'json'), default='text', help='json holds everything, for programs')
    run.add_argument('--fail-on', choices=LEVELS[1:], default='enforce', help='the lowest level that fails the run')
    sub.add_parser('decide', help='answer one event of an agent, given as JSON on standard input')
    stay = sub.add_parser('serve', help='stay running, and answer each line of standard input like decide')
    stay.add_argument('--limit', type=serve.seconds, default=serve.LIMIT, metavar='SECONDS',
                      help='the time for one event, after which there is no decision (default: %g, at most %d)' % (serve.LIMIT, serve.MOST))
    test = sub.add_parser('test', help='run the fixtures of packs')
    test.add_argument('pack', nargs='*')
    test.add_argument('--damaged', action='store_true', help='try the fixtures damaged as well: a file that cannot be read, a setting that '
                      'names no file, and texts that are made to be slow')
    test.add_argument('--seconds', type=serve.seconds, default=20, help='with --damaged: the time for the slow texts of each pack (default: %%(default)g, at most %d)' % serve.MOST)
    sub.add_parser('packs', help='list packs')
    return p


def _encoding():
    return getattr(sys.stdout, 'encoding', None) or 'utf-8'


def _say(text):
    """Print a text, with what the output cannot hold written out."""
    print(text.encode(_encoding(), 'backslashreplace').decode(_encoding()))


def _nothing(why, form='text'):
    _say(output.nothing_as_json(why) if form == 'json' else 'nothing was checked: %s' % output.plain(why))
    return output.NOTHING


def _pushed(args, suite, theirs):
    """The inputs of a push. What it sends is read only where a check asks for it."""
    lines, reads = repository.given(sys.stdin), {surface for c in compose.checks_in(suite) for surface in c.reads}
    to = args.push[1] if len(args.push) == 2 else ''
    if not ''.join(lines).strip() and to.strip() and repository.up_to_date(args.root, to, args.push[0]):
        raise repository.NoPush('git named no ref to push, and the destination has all that the command of the push names')
    if 'commits' not in reads or 'push' in reads:
        yield repository.push(args.root, lines, args.event)
    if 'commits' in reads:
        if not to.strip():
            raise repository.RepositoryError('a check of the commits needs to know where they go: verify run %s --push "$@"' % args.event)
        yield from repository.commits(args.root, lines, to, args.event, args.push[0], theirs)


def _run(args, conf):
    suite = config.suite(conf, args.event)
    if suite is None:
        return _nothing('%s has no [suite.%s]' % (config.NAME, args.event), args.format)
    notes = sorted({n for c in compose.checks_in(suite) for n in c.notes})
    theirs = []                                         # the branches where a push goes whose commits this clone lacks
    if args.message:
        inputs = [repository.message(args.message, args.event, sys.stdin)]
    elif args.push is not None:
        inputs = _pushed(args, suite, theirs)
    elif args.history:
        inputs = repository.history(args.root, args.event, notes)
    elif args.all:
        inputs = [repository.repository(args.root, args.event)]
    else:
        needs = sorted({n for c in compose.checks_in(suite) for n in c.needs})
        inputs = [repository.change(args.root, args.base, args.event, needs, args.branch, compose.looks_back(suite))]
    if notes:
        inputs = repository.noted(args.root, inputs, notes)
    unread, level = {}, level_number(args.fail_on)

    def noting():
        for i in inputs:                                # one at a time, as a push can be more than fits at once
            unread.update(dict.fromkeys(i.unread + i.still_unread))
            yield i
    report = compose.over(suite, noting())
    report, unread = output.without_hidden(report, unread)
    if args.format == 'json':
        _say(output.as_json(report, unread, level))
    elif not (args.quiet and output.all_well(report, unread)):
        _say(output.as_text(report, unread, level, args.full, _encoding()))
    if report.findings and theirs:
        print('verify: the destination has commits that this clone lacks, so some of these may be there already. After git fetch, only '
              'yours count', file=sys.stderr)
    return output.exit_code(report, level)


def _decide(home, named):
    """Answer one event. Whatever goes wrong, the answer is still JSON, and says that there is no decision."""
    with os.fdopen(os.dup(1), 'w', encoding='ascii') as out:
        serve.quiet()                                   # until the process ends, the answer has the output for itself
        try:
            data = sys.stdin.buffer.read()
        except (AttributeError, OSError, ValueError) as e:
            line, code, why = serve.failed(protocol.EventError('standard input cannot be read: ' + told(e)))
        except BaseException as e:                      # such as too little memory for the event
            line, code, why = serve.failed(e)
        else:
            line, code, why = serve.Judge(home, named).answer(data)
        print(line, file=out)
    with contextlib.suppress(OSError, ValueError):      # the answer is out, and its code must stand
        sys.stdout.flush()                              # so that what a check printed comes before the reason
    if code:
        with contextlib.suppress(OSError, ValueError):
            print('verify: no decision: %s' % output.plain(why), file=sys.stderr)
    return code


def _serve(home, named, limit):
    """Answer events until there are no more, or nobody listens."""
    with contextlib.suppress(BrokenPipeError, KeyboardInterrupt), os.fdopen(os.dup(1), 'wb') as out:
        serve.quiet()                                   # without a standard error, Python prints to the output instead
        serve.serve(serve.Server(home, named, limit), sys.stdin.buffer, out)
    return output.PASSED


def _test(args, conf):
    names = args.pack
    if not names:
        for event in conf.suites:
            config.suite(conf, event)
        names = sorted(conf.loaded)
    if not names:
        return _nothing('no suite names a pack')
    count = bad = 0
    for name in names:
        pack = config.pack(conf, name)
        count += len(pack.fixtures)
        for line in fixtures.problems(pack, conf.packs.get(name, {}).get('settings')):
            bad += 1
            _say(line)
    _say('fixtures: %d pack(s), %d fixture(s), %d problem(s)' % (len(names), count, bad))
    code = _damaged(conf, names, args.seconds) if args.damaged else output.PASSED
    return output.FAILED if bad else code


def _damaged(conf, names, seconds):
    """Try the fixtures of these packs damaged, and give the exit code. A pack that was asked nothing has not passed."""
    from agent_verifier import damage                   # nobody else pays for the start of it
    tried = bad = hints = 0
    whole = True
    for name in names:
        out = damage.damaged(config.pack(conf, name), seconds)
        for line in out.problems:
            _say(line)
        for line in out.hints:
            _say('to look at: %s' % line)
        for line in out.skipped:
            _say('not tried, as no fixture leads there or the pack makes no such check then: %s' % line)
        if out.cut:
            _say('%s: not every check was asked about slow texts, because %s' % (name, out.cut))
        if out.left:
            _say('%s: %d of %d slow texts were not tried: a check stops at its first problem, and all of them after %g seconds' % (name, out.left, out.texts, seconds))
        tried, bad, hints, whole = tried + out.tried, bad + len(out.problems), hints + len(out.hints), whole and out.tried > 0 and not out.cut
    _say('damaged: %d case(s), %d problem(s), %d to look at' % (tried, bad, hints))
    return output.FAILED if bad else output.PASSED if whole else output.UNCHECKED


def _packs(conf):
    have = ext.installed()
    named = sorted(conf.packs) if conf else []
    _say('installed: %s' % (', '.join(have) or 'none'))
    _say('configured in %s: %s' % (config.NAME, ', '.join(named) or 'none'))
    return output.PASSED


def main(argv=None):
    args = _parser().parse_args(argv)
    home = args.root if args.config is None else args.config
    if args.command == 'decide':
        return _decide(home, args.config is not None)
    if args.command == 'serve':
        return _serve(home, args.config is not None, args.limit)
    try:
        conf = config.load(home)
        if args.command == 'packs':
            return _packs(conf)
        if conf is None:
            return _nothing('there is no %s in %s' % (config.NAME, home), getattr(args, 'format', 'text'))
        return _run(args, conf) if args.command == 'run' else _test(args, conf)
    except repository.Empty as e:
        _nothing(str(e), args.format)                   # also with --quiet, as nobody looked
        return output.PASSED if isinstance(e, repository.NoPush) else output.NOTHING        # git takes any other code for a refusal
    except (config.ConfigError, ext.PackError, repository.RepositoryError, OSError, UnicodeDecodeError) as e:
        print('verify: %s' % output.plain(str(e)), file=sys.stderr)
        return output.MISUSED
    except Exception:                                   # a fault of the verifier's own: nobody knows what it would find
        traceback.print_exc()
        return output.UNCHECKED


if __name__ == '__main__':
    sys.exit(main())
