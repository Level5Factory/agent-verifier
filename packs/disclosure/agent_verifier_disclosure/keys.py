"""What the keys, tokens and passwords look like that the usual services give out. Each has a sign of its own, so few other texts
look like it."""
import re
from collections import defaultdict
from itertools import islice

PRIVATE, PASSWORD = 'a private key', 'an address with a password'
# two lines of a key, also as a program, a quote or a patch has them, and the names that some languages have for the end of a line
BETWEEN = r'\\{1,16}+(?:[nr]|(?=\s))|[\s"\'`+,;|>*#./&_-]|[bBuU](?=["\'])|(?:vb(?:CrLf|Lf|Cr|NewLine)|PHP_EOL|Environment\.NewLine|os\.EOL)(?![A-Za-z0-9+/])'
ALONE = '(?<![A-Za-z0-9])'              # before a key whose start can also be the end of a word, such as `task-`
FIRST = '(?<![A-Za-z0-9])(?<![A-Za-z0-9][_-])'     # before one that starts with a word, so not in `cache_key_`
OVER = '(?![_-]{0,3}[A-Za-z0-9])'       # behind one of a known length that can hold `-` and `_` itself
# what it is, the signs of which each one holds one, and its pattern, whose first group is the part that is secret. `\b` is the end of a
# key: a `_` or a letter of another script can follow. What comes before it does not count, as in an address that ends in `bot` there
ROWS = [(what, signs.split(), re.compile(pattern.replace(r'\b', '(?![A-Za-z0-9])'), re.A)) for what, signs, pattern in (
    (PRIVATE, 'PRIVATE', r'-{4,5} ?BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)? ?-{4,5}(?:%s)*(?:(?:Proc-Type|DEK-Info|Version|Comment|Subject|Hash|Charset|MessageID): '
                                 r'(?:(?!-----)[\s\S]){0,600}?(?:%s))?([A-Za-z0-9+/]{20,})' % (BETWEEN, BETWEEN.replace(',', ''))),        # a comma leads to no key
    (PRIVATE, 'Private-Lines:', r'Private-Lines: \d+(?:%s)*([A-Za-z0-9+/]{20,})' % BETWEEN),
    ('an age key', 'AGE-SECRET-KEY-', r'AGE-SECRET-KEY-(?:PQ-)?1([0-9A-Z]{58,})\b'),
    ('a JSON Web Key', '"kty \'kty', r'''["'][dk]\\?["']\s{0,9}:\s{0,9}\\?["']([\w-]{22,})\\?["']'''),
    ('an AWS key', 'AKIA ASIA ABIA ACCA', r'A(?:KI|SI|BI|CC)A[A-Z2-7]{16}\b'),
    ('an AWS key', 'ABSK', ALONE + r'ABSK[A-Za-z0-9+/]{100,}'),
    ('an AWS secret', 'SECRET ecret', r'(?i:secret[_ -]?(?:access[_ -]?)?key)(?![A-Za-z0-9/+])[\\"\'\])]{0,4}'
                                  r'(?:[\s,:{]{0,40}(?:\w{1,20}\s{0,9}[:=][^\n]{1,200}\n\s{0,40}){0,4}[\\"\']{0,2}(?i:value|default|string|str)[\\"\']{0,2})?\s{0,9}[=:,>?(|-]{0,3}\s{0,9}(?:[\w.]{1,40}\(\s{0,9}(?!["\']?[0-9a-f]{40}\b))?[\\"\'`]{0,2}([A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])'),
    ('an Azure key', 'AccountKey= SharedAccessKey=', r'AccessKey=([A-Za-z0-9+/]{43}=)|AccountKey=([A-Za-z0-9+/]{86}==)'),
    ('an Azure secret', 'Q~', r'[\w.~-]{3}\dQ~[\w.~-]{31,34}(?![_~-]{0,3}[A-Za-z0-9])'),
    ('a Google key', 'AIza', r'AIza[\w-]{35}' + OVER),
    ('a Google secret', 'GOCSPX-', r'GOCSPX-[\w-]{28}' + OVER),
    ('a Google token', 'ya29.', r'ya29\.(?:[\w-]+\.){0,3}[\w-]{30,}'),
    ('a GitHub token', 'ghp_ gho_ ghu_ ghs_ ghr_', r'gh[pousr]_[A-Za-z0-9]{36,}\b|ghs_[\w-]{20,400}\.[\w-]{20,4000}\.[\w-]{20,}'),
    ('a GitHub token', 'github_pat_', r'github_pat_\w{60,}'),
    ('a GitLab token', 'glpat- gldt- glrt- glcbt- glptt- glft- glsoat- gloas- glimt- glagent- glffct- glrtr- GR1348941',
     r'(?:gl(?:pat|dt|rt|cbt|ptt|ft|soat|oas|imt|agent|ffct|rtr)-|GR1348941)[\w-]{20,}'),
    ('a Slack token', 'xoxa xoxb xoxe xoxo xoxp xoxr xoxs', r'xox[abeoprs](?:\.xox[bp])?-[\w-]{20,}'),
    ('a Slack token', 'xapp-', r'xapp-\d-[\w-]{20,}'),
    ('a Slack address to post to', 'hooks.slack.com', r'hooks\.slack\.com/(?:services|workflows|triggers)/[\w/]{40,}'),
    ('a Discord address to post to', 'discord', r'discord(?:app)?\.com/api/(?:v\d{1,2}/)?webhooks/\d{15,}/[\w-]{60,}'),
    ('a Telegram token', ':AA', r'(?<!\d)\d{8,10}:AA[\w-]{33}' + OVER),
    ('an Anthropic key', 'sk-ant-', ALONE + r'sk-ant-[\w-]{20,}'),
    ('an OpenAI key', 'T3BlbkFJ', r'sk-[\w-]{16,120}?T3BlbkFJ[\w-]{16,}'),
    ('an OpenAI key', 'sk-proj- sk-svcacct- sk-admin-', ALONE + r'sk-(?:proj|svcacct|admin)-[\w-]{40,}'),
    ('an OpenAI key', 'sk-', ALONE + r'sk-[A-Za-z0-9]{40,}+' + OVER),
    ('an API key', 'sk-', ALONE + r'sk-(?:[0-9a-f]{32}|lf-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\b' + OVER),
    ('an OpenRouter key', 'sk-or-', ALONE + r'sk-or-v\d-[0-9a-f]{40,}'),
    ('an xAI key', 'xai-', r'xai-[A-Za-z0-9]{60,}'),
    ('a Groq key', 'gsk_', r'gsk_[A-Za-z0-9]{40,}'),
    ('a Perplexity key', 'pplx-', r'pplx-[A-Za-z0-9]{40,}'),
    ('a Cursor key', 'key_', FIRST + r'key_[0-9a-f]{64}\b'),
    ('a Replicate token', 'r8_', ALONE + r'r8_[A-Za-z0-9]{37}\b'),
    ('a LangSmith key', 'lsv2_', r'lsv2_(?:pt|sk)_[0-9a-f]{32}_[0-9a-f]{10}\b'),
    ('a Tavily key', 'tvly-', r'tvly-[\w-]{32,}'),
    ('a Hugging Face token', 'hf_', r'hf_(?:[A-Za-z0-9]{34}\b|oauth_[\w.-]{40,})'),
    ('a Stripe key', 'k_live_', r'[rs]k_live_[A-Za-z0-9]{16,}'),
    ('a Stripe secret', 'whsec_', r'whsec_[A-Za-z0-9+/]{32,}'),
    ('a Shopify token', 'shpat_ shpca_ shppa_ shpss_', r'shp(?:at|ca|pa|ss)_[0-9a-fA-F]{32}\b'),
    ('an npm token', 'npm_', r'npm_[A-Za-z0-9]{36}\b'),
    ('a PyPI token', 'pypi-', r'pypi-[\w-]{80,}'),
    ('a RubyGems key', 'rubygems_', r'rubygems_[0-9a-f]{48}\b'),
    ('a Docker token', 'dckr_', r'dckr_[a-z]{3}_[\w-]{27,}'),
    ('a DigitalOcean token', 'dop_v1_ doo_v1_ dor_v1_', r'do[opr]_v1_[0-9a-f]{64}\b'),
    ('a SendGrid key', 'SG.', ALONE + r'SG\.[\w-]{16,32}\.[\w-]{16,64}(?![\w-])'),
    ('a Mailgun key', 'key-', FIRST + r'key-[0-9a-f]{32}\b'),
    ('a Mailchimp key', '-us', ALONE + r'[0-9a-f]{32}-us\d{1,2}\b'),
    ('a Brevo key', 'xkeysib- xsmtpsib-', r'x(?:key|smtp)sib-[0-9a-f]{64}-\w{16}\b'),
    ('a Twilio key', 'SK', ALONE + r'SK[0-9a-f]{32}\b'),
    ('a Databricks token', 'dapi', r'dapi[0-9a-f]{32}\b'),
    ('a Vault token', 'hvs. hvb. hvr.', r'hv[sbr]\.[\w-]{24,}'),
    ('a Doppler token', 'dp.', ALONE + r'dp\.(?:pt|st|ct|sa|scim|audit)\.(?:[\w-]{1,60}\.)?[A-Za-z0-9]{40,}'),
    ('a 1Password token', 'ops_eyJ', r'ops_eyJ[\w+/=-]{100,}'),
    ('a Tailscale key', 'tskey-', r'tskey-[a-z]{2,20}-[\w-]{20,}'),
    ('a Pulumi token', 'pul-', r'pul-[0-9a-f]{40}\b'),
    ('a Supabase key', 'sbp_ sb_secret_', r'sbp_[0-9a-f]{40}\b|sb_secret_([\w-]{30,})'),
    ('a PlanetScale password', 'pscale_', r'pscale_(?:tkn|pw|oauth)_[\w=.-]{32,}'),
    ('an Airtable token', 'pat', r'pat[A-Za-z0-9]{14}\.[0-9a-f]{64}\b'),
    ('a Fly.io token', 'fm1 fm2_ fo1_', r'fo1_[\w-]{43}\b|fm(?:1[ar]|2)_[A-Za-z0-9+/]{100,}'),
    ('a crates.io token', 'cio', ALONE + r'cio[A-Za-z0-9]{32}\b'),
    ('a NuGet key', 'oy2', ALONE + r'oy2[a-z0-9]{43}\b'),
    ('a Terraform token', '.atlasv1.', r'\.atlasv1\.[\w-]{60,}'),
    ('an Atlassian token', 'ATATT3 ATCTT3', r'AT(?:ATT3|CTT3)[\w=-]{60,}'),
    ('an Atlassian token', 'ATBB', ALONE + r'ATBB[\w=-]{28,}'),
    ('a Grafana token', 'glsa_ glc_', r'glsa_[A-Za-z0-9]{32}_[0-9a-fA-F]{8}\b|glc_[A-Za-z0-9+/]{32,}'),
    ('a Sentry token', 'sntry', r'sntry[usai]_[\w+/=-]{40,}'),
    ('a New Relic key', 'NRAK-', r'NRAK-[A-Z0-9]{27}\b'),
    ('a Postman key', 'PMAK-', r'PMAK-[0-9a-f]{24}-[0-9a-f]{34}\b'),
    ('a Figma token', 'figd_', r'figd_[\w-]{38,}'),
    ('a Linear key', 'lin_', r'lin_(?:api|oauth)_[A-Za-z0-9]{32,}'),
    ('a Notion token', 'ntn_', r'ntn_[A-Za-z0-9]{40,}'),
    ('a signed token', 'eyJ', r'eyJ(?<![A-Za-z0-9]eyJ)(?:(?<![\w-][_-]eyJ)|(?<=!--eyJ))[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{20,}'),
    (PASSWORD, '://', r'://[^\s/:"\'<>]{0,200}:((?!\$|%\w+%@)(?:[^\s/:"\'<>{}()\\]|(?<=[^\W_])\'(?=[^\W_])){8,4000})@(?!sha\d{3}:)[\w\[/${<%"\'#\\\x80-\U0010ffff]'),
)]
END = re.compile('-{4,5}|Private-')      # of a private key, or the start of the next one
ROW = re.compile('[A-Za-z0-9+/]{16,}={0,2}')                # a line of it, and all of them where no end is written
ALL = re.compile(r'%s(?:(?:%s)*+%s)*+' % (ROW.pattern, BETWEEN, ROW.pattern))
MAIL = re.compile(r'[\w-]+(?:\.[\w-]+)+|.*[?&=].*', re.S)          # what follows the `@` of a host or of a mail address
HOST = r'(?:localhost|[\w-]+(?:\.[\w-]+)+|\[[\w:.%]+\])'               # one word alone could be a part of a password, too
PORT = re.compile(r'://%s:\d{2,5}[?#][\w-]+=.*' % HOST, re.S)           # and what is asked for there
ASKED = re.compile(r'(?:(%s)|[\w-]+)(?::\d+)?\?[\w-]+=.*' % HOST, re.S)       # and of a host, where an address asks for something with an `@` in it
SAMPLE = re.compile('|'.join([*(form(x) for x in ('example', 'sample', 'dummy', 'your', 'changeme', 'passw', 'secret', 'token', 'xxxx') for form in (str, str.upper, str.title)),
                               '0{6}', '1234567', r'\.\.\.',
                               'Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1', 'eyJzdWIiOiIxMjM0NTY3ODkwI']))      # as an emulator and a well-known guide have it
# a password that says it is one, or what it is for. A real one has more than small letters. The longest word comes first, and each is
# taken for good: a long row of them could be divided in very many ways
WORDS = re.compile(r'(?i:(?:(?:%s)[_-]?)++([\d!.*]{0,6}))' % '|'.join(sorted(
    'my your the some new db user admin root test super secret strong pass password passwd pw token key example sample dummy changeme change me here '
    'removed redacted masked hidden postgres postgresql mysql mongo redis rabbitmq guest foo bar baz x'.split(), key=len, reverse=True)))
SAYS = re.compile('(?i:pass|pw|secret|token|key|test|example|sample|dummy|change|your|foo|bar)')       # `Admin2024!` does not say that it is made up
# a server that is not on this computer or beside it. A password there is a real one, whatever its letters, unless it is a word in the place of one
SERVER = re.compile(r'@(?!(?:127\.|0\.0\.0\.0)[\d.]*+(?![a-z0-9-]))(?:(?:[\w-]+\.)+(?:[a-z][a-z0-9-]*|[^\W\d_a-z][\w-]*)'
                    r'(?<!\.localhost)(?<!\.localdomain)(?<!\.local)(?<!\.docker\.internal)(?<!\.example)(?<![.@]example\.(?:com|net|org))(?<!\.test)(?<!\.invalid)|'
                    r'\d{1,3}(?:\.\d{1,3}){3}|\[(?![0:]*1?\]|::ffff:(?:127\.|0\.0\.0\.0\]))[0-9a-f]*:[0-9a-f:.]*(?:%\w+)?\])(?![a-z0-9_-]|\.[a-z0-9_-])', re.I)          # the end of a sentence can follow, and a word in Japanese
INSTEAD = re.compile(r'(?i:(?:[a-z]+[_-])*+(?:(?:my|your|the|some|new|old|user|super|access|api|auth|private|personal|secret|key|db|pg)[_-]?)*'
                     r'(?:pat|pass|password|passwd|passwort|passphrase|pwd|pw|secret|token|key|credentials?|here|me|basic|anonymous)(?:[_-]?here)?\d{0,4})')
SHOWS = re.compile(r'(?i:example|sample|dummy|fake|your|change|redact|remov|mask|hidden|placeholder|xxx|\.{3}|\*{3})')
MORE = re.compile('(?i:[_-](?:token|secret|key))')      # what can follow a key in a name, such as `-token.txt`


def keys(read, samples=()):
    """(first line, last line, what it is, its secret part) for each key in the readings of a text, but not for one that only shows what it
    looks like, or whose secret part is in one of the texts `samples`. A place of several lines says nothing new where they have the
    key alone: in a paragraph of RTF, the next line can stand right behind it."""
    alone, wide = defaultdict(set), {}
    for t in (t for t in read if not t.wide):
        text = t.text if t.data else t.one
        for what, signs, pattern in ROWS:
            if any(sign in text for sign in signs):
                for first, last, m in t.places(text, (m for m in pattern.finditer(text) if _real(what, m)), _end if what == PRIVATE else re.Match.end):
                    start, end = _part(what, m)
                    secret = m.string[start:end]
                    if _sampled(what, m, samples):      # and the next line can stand right behind it too
                        alone[what, first].update([secret] * (what != PRIVATE))        # but many private keys begin with the same one
                    elif first < last:
                        wide.setdefault((last - first, what, first, last, secret), t.said(m.string, start, end))
                    elif secret not in alone[what, first]:
                        alone[what, first].add(secret)
                        yield first, last, what, t.said(m.string, start, end)
    found, inside = defaultdict(list), {}
    for (_, what, *at, secret), said in sorted(wide.items()):
        place = what, *at
        if place not in inside:
            lines = range(at[0], at[1] + 1)
            there = {x for n in lines for x in (*alone.get((what, n), ()), *(x for end, x in found.get((what, n), ()) if end <= at[1]))}
            inside[place] = there, {len(x) for x in there}
        there, sizes = inside[place]
        if not any(secret[:n] in there for n in sizes):
            found[what, at[0]].append((at[1], secret))
            yield *at, what, said


def _end(m):
    """Where a private key ends. Those of one kind can begin with the same line, so all of it counts. One in a guide may only begin."""
    start, end = m.start(1), END.search(m.string, m.start(1), m.start(1) + 20_000)
    # few letters are in no whole line of it, such as those of its last one
    if end and 5 * sum(map(len, ROW.findall(m.string, start, end.start()))) >= 4 * sum(map(str.isalnum, m.string[start:end.start()])):
        return end.start()
    return ALL.match(m.string, start).end()


def _bare(text):
    return re.sub(r'\\+[nr]?|[^A-Za-z0-9/=]', '', text)


def _sampled(what, m, samples):
    if what == PRIVATE:
        return any(_bare(m.string[m.start(1):_end(m)]) in _bare(x) for x in samples)
    return any(m.string[slice(*_part(what, m))] in x for x in samples)


def _part(what, m):
    """Where the secret part of a match stands. An address can ask for something with an `@` in it, and then its password ends before."""
    start, end = m.span(m.lastindex or 0)
    first, _, rest = m.string[start:end].partition('@') if what == PASSWORD else ('', '', '')
    asked = ASKED.fullmatch(rest)
    return start, start + len(first) if asked and (asked[1] or len(first) > 7) else end


def _real(what, m):
    start, end = _part(what, m)
    said = m.string[start:end]
    if what == PRIVATE:
        return True
    if what == PASSWORD:
        first, _, rest = said.partition('@')
        word = (first if MAIL.fullmatch(rest) else said).strip('[]%*_')
        some = WORDS.fullmatch(word)
        if len(said) < 8 or len(set(said)) < 6 or PORT.fullmatch(m.string, m.start(), end):
            return False
        if not (some and (re.fullmatch(r'\d{0,3}', some[1]) or SAYS.search(said))) and sum(bool(re.search(x, said)) for x in ('[a-z]', '[A-Z]', '[0-9]', r'[^\w-]')) > 1:
            return True
        return bool(SERVER.match(m.string, end)) and not (INSTEAD.fullmatch(word) or SHOWS.search(word))
    for more in islice(MORE.finditer(m.group()), 4):        # each try reads all before it
        if short := m.re.fullmatch(m.group()[:more.start()]):
            said = short.group(short.lastindex or 0)
            break
    return not SAMPLE.search(said) and len(set(said)) > 9
