"""The command `verify`.

    verify run EVENT [--base REF [--branch NAME] | --all | --push | --message FILE...]
                          check a change, the whole repository, a push, or texts about to be sent
    verify test [PACK...] run the fixtures of the packs, those that suites name when none is given
    verify packs          the packs installed, and the packs configured

Exit codes: 0 pass; 1 a finding at the level enforce (or at --fail-on); 2 wrong use, or a configuration that cannot be
used; 3 a check or the verifier itself could not finish, or no check looked at the input; 4 nothing was checked,
because nothing is configured or the input is empty. Whoever holds something back until a pass must accept 0 alone."""
import argparse
import sys
import traceback

from agent_verifier import compose, config, ext, fixtures, output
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
    run = sub.add_parser('run', help='run the suite of an event')
    run.add_argument('event')
    what = run.add_mutually_exclusive_group()
    what.add_argument('--base', type=_given, default='main', help='check what the branch adds to this one (default: main)')
    what.add_argument('--all', action='store_true', help='check every file of the repository')
    what.add_argument('--push', action='store_true', help='check a push, read as git gives it to a pre-push hook')
    what.add_argument('--message', nargs='+', metavar='FILE', help='check texts about to be sent (- is standard input)')
    run.add_argument('--branch', type=_given, help='the name of the branch, where git does not know it because HEAD is detached')
    run.add_argument('--format', choices=('text', 'json'), default='text')
    run.add_argument('--fail-on', choices=LEVELS[1:], default='enforce', help='the lowest level that fails the run')
    test = sub.add_parser('test', help='run the fixtures of packs')
    test.add_argument('pack', nargs='*')
    sub.add_parser('packs', help='list packs')
    return p


def _say(text):
    """Print a text, with what the output cannot hold written out."""
    encoding = getattr(sys.stdout, 'encoding', None) or 'utf-8'
    print(text.encode(encoding, 'backslashreplace').decode(encoding))


def _nothing(why, form='text'):
    _say(output.nothing_as_json(why) if form == 'json' else 'nothing was checked: %s' % why)
    return output.NOTHING


def _run(args, conf):
    suite = config.suite(conf, args.event)
    if suite is None:
        return _nothing('%s has no [suite.%s]' % (config.NAME, args.event), args.format)
    if args.message:
        i = repository.message(args.message, args.event, sys.stdin)
    elif args.push:
        i = repository.push(args.root, sys.stdin, args.event)
    elif args.all:
        i = repository.repository(args.root, args.event)
    else:
        needs = sorted({n for c in compose.checks_in(suite) for n in c.needs})
        i = repository.change(args.root, args.base, args.event, needs, args.branch)
    if not i.parts and not (args.all and i.unread):     # what was to write the input may have failed
        return _nothing('git named no ref to push, as when all is up to date' if args.push else 'the input is empty', args.format)
    report, level = compose.compile_plan(suite)(i), level_number(args.fail_on)
    show = output.as_json if args.format == 'json' else output.as_text
    _say(show(report, i.unread, level))
    return output.exit_code(report, level)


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
    try:
        conf = config.load(home)
        if args.command == 'packs':
            return _packs(conf)
        if conf is None:
            return _nothing('there is no %s in %s' % (config.NAME, home), getattr(args, 'format', 'text'))
        return _run(args, conf) if args.command == 'run' else _test(args, conf)
    except (config.ConfigError, ext.PackError, repository.RepositoryError, OSError, UnicodeDecodeError) as e:
        print('verify: %s' % e, file=sys.stderr)
        return output.MISUSED
    except Exception:                                   # a fault of the verifier's own: nobody knows what it would find
        traceback.print_exc()
        return output.UNCHECKED


if __name__ == '__main__':
    sys.exit(main())
