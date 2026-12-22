"""Path patterns: `*` and `?` stay inside one folder, and `**` crosses folders."""
import re
from functools import lru_cache


@lru_cache(maxsize=512)
def pattern(glob):
    out, i = [], 0
    while i < len(glob):
        if glob.startswith('**/', i):
            out.append('(?:.*/)?')
            i += 3
        elif glob.startswith('**', i):
            out.append('.*')
            i += 2
        else:
            out.append({'*': '[^/]*', '?': '[^/]'}.get(glob[i]) or re.escape(glob[i]))
            i += 1
    return re.compile(''.join(out), re.S)


def matches(path, globs):
    return any(pattern(g).fullmatch(path) for g in globs)


def named(name, globs):
    """The same for a name that is no path, such as a tool's: there `*` crosses a slash too."""
    return matches(name.replace('/', '\0'), [g.replace('/', '\0') for g in globs])
