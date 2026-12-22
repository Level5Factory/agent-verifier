"""What the keys, tokens and passwords look like that the usual services give out. Each has a sign of its own, so few other texts
look like it."""
import re

PASSWORD = 'an address with a password'
BETWEEN = r'\\[nr]|[\s"\'`+,;|>*#]'     # two lines of a key, also as a program or a quote has them
ALONE = '(?<![A-Za-z0-9])'              # before a key whose start can also be the end of a word, such as `task-`
OVER = '(?![_-]{0,3}[A-Za-z0-9])'       # behind one of a known length that can hold `-` and `_` itself
# what it is, the signs of which each one holds one, and its pattern, whose first group is the part that is secret. `\b` is the end of a
# key: a `_` or a letter of another script can follow. What comes before it does not count, as in an address that ends in `bot` there
ROWS = [(what, signs.split(), re.compile(pattern.replace(r'\b', '(?![A-Za-z0-9])'), re.A)) for what, signs, pattern in (
    ('a private key', 'PRIVATE', r'-{4,5} ?BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)? ?-{4,5}(?:%s)*(?:(?:Proc-Type|DEK-Info|Version|Comment|Subject|Hash|Charset|MessageID): '
                                 r'(?:(?!-----)[\s\S]){0,600}?(?:%s))?([A-Za-z0-9+/]{20,})' % (BETWEEN, BETWEEN.replace(',', ''))),        # a comma leads to no key
    ('a private key', 'Private-Lines:', r'Private-Lines: \d+(?:%s)*([A-Za-z0-9+/]{20,})' % BETWEEN),
    ('an age key', 'AGE-SECRET-KEY-1', r'AGE-SECRET-KEY-1([0-9A-Z]{58})\b'),
    ('an AWS key', 'AKIA ASIA', r'A[KS]IA[A-Z2-7]{16}\b'),
    ('an AWS secret', 'SECRET ecret', r'(?i:secret[_ -]?(?:access[_ -]?)?key)(?![A-Za-z0-9/+])[\\"\'\])]{0,4}\s{0,9}[=:,>?-]{0,3}\s{0,9}[\\"\'`]{0,2}([A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])'),
    ('an Azure key', 'AccountKey= SharedAccessKey=', r'AccessKey=([A-Za-z0-9+/]{43}=)|AccountKey=([A-Za-z0-9+/]{86}==)'),
    ('a Google key', 'AIza', r'AIza[\w-]{35}' + OVER),
    ('a Google secret', 'GOCSPX-', r'GOCSPX-[\w-]{28}' + OVER),
    ('a Google token', 'ya29.', r'ya29\.[\w-]{30,}'),
    ('a GitHub token', 'ghp_ gho_ ghu_ ghs_ ghr_', r'gh[pousr]_[A-Za-z0-9]{36,}\b'),
    ('a GitHub token', 'github_pat_', r'github_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59}\b'),
    ('a GitLab token', 'glpat- gldt- glrt- glcbt- glptt- glft- glsoat-', r'gl(?:pat|dt|rt|cbt|ptt|ft|soat)-[\w-]{20,}'),
    ('a Slack token', 'xoxa xoxb xoxe xoxo xoxp xoxr xoxs', r'xox[abeoprs](?:\.xox[bp])?-[\w-]{20,}'),
    ('a Slack token', 'xapp-', r'xapp-\d-[\w-]{20,}'),
    ('a Slack address to post to', 'hooks.slack.com', r'hooks\.slack\.com/(?:services|workflows|triggers)/[\w/]{40,}'),
    ('a Discord address to post to', 'discord', r'discord(?:app)?\.com/api/(?:v\d{1,2}/)?webhooks/\d{15,}/[\w-]{60,}'),
    ('a Telegram token', ':AA', r'(?<!\d)\d{8,10}:AA[\w-]{33}' + OVER),
    ('an Anthropic key', 'sk-ant-', ALONE + r'sk-ant-[\w-]{20,}'),
    ('an OpenAI key', 'T3BlbkFJ', r'sk-[\w-]{16,120}?T3BlbkFJ[\w-]{16,}'),
    ('an OpenAI key', 'sk-proj- sk-svcacct- sk-admin-', ALONE + r'sk-(?:proj|svcacct|admin)-[\w-]{40,}'),
    ('a Hugging Face token', 'hf_', r'hf_[A-Za-z0-9]{34}\b'),
    ('a Stripe key', 'k_live_', r'[rs]k_live_[A-Za-z0-9]{16,}'),
    ('a Stripe secret', 'whsec_', r'whsec_[A-Za-z0-9+/]{32,}'),
    ('a Shopify token', 'shpat_ shpca_ shppa_ shpss_', r'shp(?:at|ca|pa|ss)_[0-9a-fA-F]{32}\b'),
    ('an npm token', 'npm_', r'npm_[A-Za-z0-9]{36}\b'),
    ('a PyPI token', 'pypi-', r'pypi-[\w-]{80,}'),
    ('a RubyGems key', 'rubygems_', r'rubygems_[0-9a-f]{48}\b'),
    ('a Docker token', 'dckr_', r'dckr_[a-z]{3}_[\w-]{27,}'),
    ('a DigitalOcean token', 'dop_v1_ doo_v1_ dor_v1_', r'do[opr]_v1_[0-9a-f]{64}\b'),
    ('a SendGrid key', 'SG.', ALONE + r'SG\.[\w-]{16,32}\.[\w-]{16,64}(?![\w-])'),
    ('a Twilio key', 'SK', ALONE + r'SK[0-9a-f]{32}\b'),
    ('a Databricks token', 'dapi', r'dapi[0-9a-f]{32}\b'),
    ('a Vault token', 'hvs.', r'hvs\.[\w-]{24,}'),
    ('a Terraform token', '.atlasv1.', r'\.atlasv1\.[\w-]{60,}'),
    ('an Atlassian token', 'ATATT3', r'ATATT3[\w=-]{60,}'),
    ('a Grafana token', 'glsa_', r'glsa_[A-Za-z0-9]{32}_[0-9a-f]{8}\b'),
    ('a signed token', 'eyJ', r'eyJ(?<![A-Za-z0-9]eyJ)(?:(?<![\w-][_-]eyJ)|(?<=!--eyJ))[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{20,}'),
    (PASSWORD, '://', r'://[^\s/:@"\'<>]{0,200}:((?!\$)[^\s/:@"\'<>{}()\\]{8,128})@[\w\[\x80-\U0010ffff]'),
)]
END = re.compile('-{4,5}|Private-')      # of a private key, or the start of the next one
SAMPLE = re.compile('|'.join([*(form(x) for x in ('example', 'sample', 'dummy', 'your', 'changeme', 'passw', 'secret', 'token', 'xxxx') for form in (str, str.upper, str.title)),
                               '0{6}', '1234567', r'\.\.\.',
                               'Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1', 'eyJzdWIiOiIxMjM0NTY3ODkwI']))      # as an emulator and a well-known guide have it
# a password that says it is one, or what it is for. A real one has more than small letters. The longest word comes first, and each is
# taken for good: a long row of them could be divided in very many ways
WORDS = re.compile(r'(?i:(?:(?:%s)[_-]?)++[\d!.*]{0,6})' % '|'.join(sorted(
    'my your the some new db user admin root test super secret strong pass password passwd pw token key example sample dummy changeme change me here '
    'postgres postgresql mysql mongo redis rabbitmq guest foo bar baz x'.split(), key=len, reverse=True)))


def keys(read, samples=()):
    """(first line, last line, what it is) for each key in the readings of a text, but not for one that only shows what it looks like,
    or whose secret part is in one of the texts `samples`."""
    seen = set()
    for t in (t for t in read if not t.wide):
        text = t.text if t.data else t.one
        for what, signs, pattern in ROWS:
            if any(sign in text for sign in signs):
                for first, last, _ in t.places(text, (m for m in pattern.finditer(text) if _real(what, m, samples))):
                    if (what, first) not in seen:
                        seen.add((what, first))
                        yield first, last, what


def _bare(text):
    return re.sub(r'\\[nr]|[^A-Za-z0-9/=]', '', text)


def _real(what, m, samples):
    said = m.group(m.lastindex or 0)
    if what == 'a private key':
        if not samples:
            return True
        # those of one kind can begin with the same line, so all of it counts
        end = END.search(m.string, m.start(1), m.start(1) + 20_000)
        said = _bare(m.string[m.start(1):end.start() if end else m.start(1) + 20_000])
        return not any(said in _bare(x) for x in samples)
    if any(said in x for x in samples):
        return False
    if what == PASSWORD:
        return len(set(said)) > 5 and not WORDS.fullmatch(said) and sum(bool(re.search(x, said)) for x in ('[a-z]', '[A-Z]', '[0-9]', r'[^\w-]')) > 1
    return not SAMPLE.search(said) and len(set(said)) > 9
