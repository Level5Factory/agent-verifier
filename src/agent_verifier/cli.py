"""The command `verify`.

    verify run EVENT [--base REF [--branch NAME] | --all | --push [REMOTE ADDRESS] | --history | --message FILE...]
                     [--quiet | --full | --format json]
                          check a change, the whole repository, a push, every commit that this clone has, or texts about to be sent
    verify decide         read one event of an agent's work as JSON (a message, a tool call before or after it runs, the end
                          of a turn) from standard input, and answer allow, warn, ask or deny (docs/PROTOCOL.md)
    verify test [PACK...] run the fixtures of the packs, those that suites name when none is given
    verify packs          the packs installed, and the packs configured

Exit codes: 0 pass; 1 a finding at the level enforce (or at --fail-on); 2 wrong use, or a configuration that cannot be
used; 3 a check or the verifier itself could not finish, or no check looked at the input; 4 nothing was checked,
because nothing is configured or the input is empty. Whoever holds something back until a pass must accept 0 alone.
For `decide`, 0 means that there is a decision, which may be deny, and with 2, 3 and 4 there is none."""
import argparse
import contextlib
import json
import os
import sys
import time
import traceback

from agent_verifier import compose, config, ext, fixtures, output, protocol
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
    test = sub.add_parser('test', help='run the fixtures of packs')
    test.add_argument('pack', nargs='*')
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
    if 'commits' not in reads or 'push' in reads:
        yield repository.push(args.root, lines, args.event)
    if 'commits' in reads:
        if len(args.push) != 2 or not args.push[1].strip():
            raise repository.RepositoryError('a check of the commits needs to know where they go: verify run %s --push "$@"' % args.event)
        yield from repository.commits(args.root, lines, args.push[1], args.event, args.push[0], theirs)


def _run(args, conf):
    suite = config.suite(conf, args.event)
    if suite is None:
        return _nothing('%s has no [suite.%s]' % (config.NAME, args.event), args.format)
    theirs = []                                         # the branches where a push goes whose commits this clone lacks
    if args.message:
        inputs = [repository.message(args.message, args.event, sys.stdin)]
    elif args.push is not None:
        inputs = _pushed(args, suite, theirs)
    elif args.history:
        inputs = repository.history(args.root, args.event)
    elif args.all:
        inputs = [repository.repository(args.root, args.event)]
    else:
        needs = sorted({n for c in compose.checks_in(suite) for n in c.needs})
        inputs = [repository.change(args.root, args.base, args.event, needs, args.branch)]
    unread, level = {}, level_number(args.fail_on)

    def noting():
        for i in inputs:                                # one at a time, as a push can be more than fits at once
            unread.update(dict.fromkeys(i.unread + i.still_unread))
            yield i
    report = compose.over(suite, noting())
    if args.format == 'json':
        _say(output.as_json(report, tuple(unread), level))
    elif not (args.quiet and output.all_well(report, unread)):
        _say(output.as_text(report, tuple(unread), level, args.full, _encoding()))
    if report.findings and theirs:
        print('verify: the destination has commits that this clone lacks, so some of these may be there already. After git fetch, only '
              'yours count', file=sys.stderr)
    return output.exit_code(report, level)


def _decision(home, named):
    """The answer to the event on standard input, as a record."""
    i, ignored = protocol.read(sys.stdin.buffer.read(), time.time_ns())
    conf = config.load(home)
    suite = conf and config.suite(conf, i.event)
    if conf is None and named:                          # somebody chose this folder, so it is a slip and no choice
        raise config.ConfigError('there is no %s in %s' % (config.NAME, home))
    if suite is None:
        why = '%s has no [suite.%s]' % (config.NAME, i.event) if conf else 'there is no %s in %s' % (config.NAME, home)
        return protocol.no_answer('nothing', why, ignored)
    if i.surface == 'message' and not i.parts[0].text.strip():
        return protocol.no_answer('nothing', 'the text is empty', ignored)
    return protocol.answer(compose.compile_plan(suite)(i), ignored)


def _own_output():
    """The standard output, for the answer alone. What anything else writes there until the process ends, be it a check or a
    command that it starts, goes to standard error."""
    out = os.fdopen(os.dup(1), 'w', encoding='ascii')
    os.dup2(2 if sys.stderr else os.open(os.devnull, os.O_WRONLY), 1)
    return out


def _decide(home, named):
    """Answer one event. Whatever goes wrong, the answer is still JSON, and says that there is no decision."""
    code = output.PASSED
    with _own_output() as out:
        try:
            answer = _decision(home, named)
            line = json.dumps(answer)                   # in ASCII and on one line, so that any reader can take it
            if answer['decision'] is None:
                code = output.CODES.get(answer['outcome'], output.NOTHING)
        except BaseException as e:
            used = isinstance(e, (protocol.EventError, config.ConfigError, ext.PackError, OSError))
            if not used:                                # a fault of the verifier's own
                traceback.print_exc()
            answer = protocol.no_answer('unchecked', str(e) if used else 'the verifier failed: ' + told(e))
            line, code = json.dumps(answer), output.MISUSED if used else output.UNCHECKED
        print(line, file=out)
    with contextlib.suppress(OSError, ValueError):      # the answer is out, and its code must stand
        sys.stdout.flush()                              # so that what a check printed comes before the reason
    if code:
        with contextlib.suppress(OSError, ValueError):
            print('verify: no decision: %s' % output.plain(answer['why']), file=sys.stderr)
    return code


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
    return output.FAILED if bad else output.PASSED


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
    try:
        conf = config.load(home)
        if args.command == 'packs':
            return _packs(conf)
        if conf is None:
            return _nothing('there is no %s in %s' % (config.NAME, home), getattr(args, 'format', 'text'))
        return _run(args, conf) if args.command == 'run' else _test(args, conf)
    except repository.Empty as e:
        return _nothing(str(e), args.format)
    except (config.ConfigError, ext.PackError, repository.RepositoryError, OSError, UnicodeDecodeError) as e:
        print('verify: %s' % output.plain(str(e)), file=sys.stderr)
        return output.MISUSED
    except Exception:                                   # a fault of the verifier's own: nobody knows what it would find
        traceback.print_exc()
        return output.UNCHECKED


if __name__ == '__main__':
    sys.exit(main())
