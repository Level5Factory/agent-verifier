"""What version 4 of the format adds: how agents choose their work, review, clean up and improve, how each of them is told
where it stands, and what has to happen before anything becomes public. `__init__.py` runs these checks."""
import difflib
import re
from collections import Counter

NEW_RULE = "CR-12"
CLOSE_REASONS = {"done", "duplicate", "obsolete", "not_wanted"}
BACKLOG_RULES = {"new_work", "next_piece", "claim", "keep_going", "urgent", "scope", "triage", "levels", "closing", "keep_open",
                 "tickets", "reopen", "measure"}
ISSUE_STEPS = {"1.1.1", "2.1.1", "2.4.2", "3.2.1", "3.2.2", "4.2"}
BRANCH_RULES = {"delete", "keep", "others", "how", "who"}
REVIEW_RULES = {"conduct", "areas", "severity", "reviewer", "follow_up", "evaluation", "changes"}
REVIEW_AREAS = {"correctness", "corner_cases", "tests", "quality", "performance", "security", "secrecy", "governance", "improvements"}
REVIEW_GATES = [("2.3.2", "every area of review_standard"), ("4.1", "review_standard.evaluation"),
                ("4.2", "review_standard.follow_up"), ("4.2", "review_standard.changes")]
IMPROVEMENT_RULES = {
    "statements": ("FACT", "INFERENCE", "ASSUMPTION", "OPINION", "at_a_gate"), "alternatives": (), "shared_work": (),
    "verification_methods": ("everything_else", "counts_only_if"), "progress": ("before", "stalled", "then"),
    "measures": ("effectiveness", "output", "efficiency", "process", "tools", "use"),
    "retrospective": ("look_back", "look_outside", "look_further", "changes"),
}
IMPROVEMENT_GATES = {
    "1.1.1": ["progress.before"], "1.2.3": ["progress"], "2.1.3": ["verification_methods"],
    "2.2.3": ["alternatives", "shared_work", "statements", "verification_methods"], "2.3.5": ["progress"],
    "2.4.1": ["verification_methods"], "4.1": ["measures"], "4.2": ["retrospective"],
}
CONTEXTS = ("stage", "role", "task", "situation")
CONTEXT_RULES = {"below", "giving_them", "prompt_lines", "changes"}
SECTIONS = ("backlog_policy", "branch_cleanup", "review_standard", "improvement", "contexts")
LEAK_RULES = {"covers", "passed", "private", "programs", "already_out"}
BROKEN_MAIN_RULES = {"triggers", "settled", "order", "confirm", "restore", "request_to_restore", "leaked_secret", "rework",
                     "commit_without_merge_receipt", "requested_revert", "circuit_breaker"}
AGENT_FILES = {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "CLAUDE.local.md", "GEMINI.md", ".agents/", ".agent/", ".claude/", ".codex/",
               ".gemini/", ".opencode/", "opencode.json", "opencode.jsonc", ".cursor/", ".cursorrules", ".mcp.json"}        # of several labs
QA_KEYS = {
    "checks": {"build_and_types", "tests", "lint_and_format", "secrets", "security", "diff_coverage", "test_audit"},
    "test_audit": {"max_mutants", "min_killed"},
    "change_size": {"max_changed_lines", "max_test_lines"},
    "circuit_breaker": {"max_reverts_per_ticket", "max_reverts_per_hour"},
}
QA_VALUES = {"min_diff_coverage", "code_paths", "test_paths", "lockfile_paths", "record_paths", "append_only_paths", "merge_bot_public_key",
             "human_approvers", "bypass_grace_minutes"}
NEEDS_A_PERSON = {"protected_paths", "change_size", "removed_tests"}
SPECIFICATION = {"functional_reqs.yaml": "2.1.2", "tech_spec.yaml": "2.1.3", "architecture_blueprint.md": "2.2.3"}
LOOP_ENDS = {"person", "wait", "cap", "list", "service"}
COUNTED = re.compile(r"(^|\band )attempts remain$")
LEVEL_NAME = re.compile(r"[A-Za-z0-9_-]+")
# A name such as flow_rules.reaching_main, but not a file such as qa_policy.yaml.
DOTTED_NAME = re.compile(r"(?<![\w./{])[A-Za-z]\w*(?:\.[a-z]\w*)+(?![\w/])")
FILE_TYPES = {"yaml", "yml", "md", "json"}
COMPARED = 2_000_000                    # how much of the names of sections may be compared for misspelled ones: signs of the one times signs of the other


def has_practices(doc):
    """Whether a life cycle has rules of version 4. One that has a part of them needs them all."""
    return any(name in doc for name in SECTIONS) or "going_public" in doc["flow_rules"] or NEW_RULE in doc["adoption"]["core_rules"]


def gate_of(steps, step_id):
    return steps.get(step_id, {}).get("exit_gate", "")


def empty_in(section, names):
    """Those of the names under which a section holds nothing."""
    return sorted(name for name in names if not (section or {}).get(name))


def check_levels(doc, steps):
    """How the levels of the rubric become models."""
    tiers, rules = doc["routing_rubric"]["tiers"], doc["routing_rubric"]["model_selection"]
    levels = {"deciders_at_least": rules["deciders_at_least"], **{f"leak_check.{part}": rules["leak_check"].get(part) for part in ("comprehension", "action")}}
    for name, level in levels.items():
        if level not in tiers:
            yield f"{name} names the level {level}, which is not a tier"
    raised = rules["raised_by_task"]
    if set(raised) != {"by_comprehension", "by_either_level"} or not all(raised.values()):
        yield "raised_by_task needs steps under by_comprehension and by_either_level, and nothing else"
    for step_id in sorted({step_id for named in raised.values() for step_id in named} - set(steps)):
        yield f"raised_by_task names unknown step {step_id}"


def endless(transition, back):
    """Whether a way back names nothing that ends it. The attempts at a gate are counted, and only where it failed."""
    counted = transition.get("gate") == "failed" and COUNTED.search(transition["when"])
    return back and not counted and str(transition.get("ends_by")) not in LOOP_ENDS


def check_policy_in_full(doc, steps):
    """What CR-03, CR-09, CR-11 and CR-12 ask for since version 4, beside what version 3 did."""
    policy, taxonomy = doc["escalation_and_retry_policy"], doc["escalation_and_retry_policy"]["failure_taxonomy"]
    qa_policy = doc["artifact_templates"].get("qa_policy") or {}
    unprotected = sorted(AGENT_FILES - set(qa_policy.get("protected_paths") or []))
    if unprotected:
        yield f"qa_policy must protect the files that instruct agents (CR-09): it leaves out {unprotected}"
    for name, keys in QA_KEYS.items():
        if not keys <= {key for key, value in (qa_policy.get(name) or {}).items() if str(value or "").strip()}:
            yield f"qa_policy.{name} must have {sorted(keys)} (CR-09)"
    for name in empty_in(qa_policy, QA_VALUES):
        yield f"qa_policy.{name} is empty (CR-09)"
    if set(qa_policy.get("needs_human_operator") or []) != NEEDS_A_PERSON or qa_policy.get("switched_off") != {}:
        yield f"qa_policy must start with needs_human_operator {sorted(NEEDS_A_PERSON)} and nothing in switched_off (CR-09)"

    def ways_back(step_id):
        return {t["to"] for t in steps[step_id].get("transitions", []) if t.get("gate") == "failed"}
    if not {*SPECIFICATION.values(), "2.3.1"} <= ways_back("2.4.1"):
        yield "2.4.1: needs a way back for each kind of fault (CR-03)"
    if not {*SPECIFICATION, "gate_log.yaml"} <= set(steps["2.4.1"]["inputs"]):
        yield "2.4.1: needs gate_log.yaml and what the release is measured against (CR-03)"
    for step_id in ("2.3.3", "2.4.1"):
        if "content_hashes" not in gate_of(steps, step_id):
            yield f"{step_id}: the gate does not compare content_hashes (CR-03)"
    if "2.1.3" not in ways_back("2.3.1"):
        yield "2.3.1: has no way back to a wrong specification"

    broken_main = taxonomy.get("Class_E_Broken_Main") or {}
    for name in empty_in(broken_main, BROKEN_MAIN_RULES):
        yield f"Class_E_Broken_Main has no {name} (CR-11)"
    leaks = doc["flow_rules"].get("going_public") or {}
    checks = leaks.get("checks")
    three = isinstance(checks, list) and len(checks) == 3 == len({str(check).strip() for check in checks} - {""})
    if not three or empty_in(leaks, LEAK_RULES):
        yield f"going_public needs three different checks and {sorted(LEAK_RULES)} (CR-12)"
    for name, text in (("shared_runtime_header", doc["system_prompts"].get("shared_runtime_header")),
                       ("human_in_the_loop_triggers", policy.get("human_in_the_loop_triggers")), ("leaked_secret", broken_main.get("leaked_secret"))):
        if "flow_rules.going_public" not in str(text):
            yield f"{name} does not point to flow_rules.going_public (CR-12)"
    for role, prompt in doc["system_prompts"].items():
        if role != "shared_runtime_header" and "{{shared_runtime_header}}" not in prompt["template"]:
            yield f"system_prompts.{role} leaves out the rules for every agent"


def check_backlog(doc, steps):
    policy = doc["backlog_policy"]
    if set(policy.get("close") or {}) != CLOSE_REASONS:
        yield f"backlog_policy.close must have exactly {sorted(CLOSE_REASONS)}"
    for name in empty_in(policy, BACKLOG_RULES):
        yield f"backlog_policy has no {name}"
    for name in empty_in(policy.get("close"), policy.get("close") or {}):
        yield f"backlog_policy.close.{name} is empty"
    if doc["external_inputs"].get("open_issues", {}).get("trusted") is not False:
        yield "open_issues must not be trusted, because anybody can write one (CR-08)"
    for step_id in sorted(s for s in ISSUE_STEPS & set(steps) if "open_issues" not in steps[s].get("optional_inputs", [])):
        yield f"{step_id}: backlog_policy needs open_issues here"
    if "backlog_policy.triage" not in gate_of(steps, "4.2"):
        yield "4.2: the gate does not ask for backlog_policy.triage"
    permissions = doc["artifact_templates"]["autonomy_matrix"]["role_permissions"]
    if {role for role, may in permissions.items() if "update_issues" in may["allowed_tools"]} != {"Planner"}:
        yield "only the Planner closes and opens issues, so only it has update_issues"


def check_branch_cleanup(doc, steps):
    for name in empty_in(doc["branch_cleanup"], BRANCH_RULES):
        yield f"branch_cleanup has no {name}"
    if "branch_cleanup.others" not in gate_of(steps, "4.2"):
        yield "4.2: the gate does not ask for branch_cleanup.others"


def check_review_standard(doc, steps):
    standard = doc["review_standard"]
    for name in empty_in(standard, REVIEW_RULES):
        yield f"review_standard has no {name}"
    for name in empty_in(standard.get("areas"), REVIEW_AREAS):
        yield f"review_standard.areas has no {name}"
    finding = doc["artifact_templates"]["review_report"]["findings"][0]
    if set(finding["severity"].split(" | ")) != set(standard.get("severity") or {}):
        yield "review_report and review_standard.severity name different severities"
    for step_id, rule in REVIEW_GATES:
        if rule not in gate_of(steps, step_id):
            yield f"{step_id}: the gate does not ask for {rule}"
    if not {"guardrail_policy.yaml", "qa_policy.yaml"} <= set(steps["2.3.2"]["inputs"]):
        yield "2.3.2: the reviewer is not given guardrail_policy.yaml and qa_policy.yaml"
    prompt = doc["system_prompts"].get("Independent_Review", {}).get("template", "")
    for name in ("conduct", "areas", "severity"):
        if f"{{{{review_standard.{name}}}}}" not in prompt:
            yield f"system_prompts.Independent_Review is not given review_standard.{name}"


def check_improvement(doc, steps):
    rules = doc["improvement"]
    for name, parts in IMPROVEMENT_RULES.items():
        if not rules.get(name):
            yield f"improvement has no {name}"
        else:
            yield from (f"improvement.{name} has no {part}" for part in parts if not rules[name].get(part))
    for step_id, names in IMPROVEMENT_GATES.items():
        yield from (f"{step_id}: the gate does not ask for improvement.{name}" for name in names if f"improvement.{name}" not in gate_of(steps, step_id))
    contracts = doc["artifact_templates"]["tech_spec"]["contracts"] or [{}]
    method = contracts[0].get("verification_method") or ""
    if set(method.split(" | ")) != set(rules.get("verification_methods") or {}) - {"counts_only_if"}:
        yield "tech_spec and improvement.verification_methods name different methods"


def check_practices(doc, steps):
    if has_practices(doc):
        for name, look in (("backlog_policy", check_backlog), ("branch_cleanup", check_branch_cleanup),
                           ("review_standard", check_review_standard), ("improvement", check_improvement)):
            if name in doc:
                yield from look(doc, steps)
            else:                       # one that is missing hides nothing in the others
                yield f"there is no {name}, which goes with the other rules since version 4"


def bracketed(opening, closing, text):
    """What stands in brackets in a text. After the last closing one there is nothing to look for, however many open there."""
    end = re.escape(closing)
    return re.findall(f"{re.escape(opening)}([^{end}]*){end}", text[:text.rfind(closing) + 1])


def misleads(line, steps):
    """Whether a tool that gives an agent only the lines for its step could misread this line of a protocol."""
    opening, colon, _ = line.partition(": ")
    named = {step for text in bracketed("(", ")", opening) if re.search(r"\d\.\d", text) for step in text.split(", ")}
    return (line[:1].strip() and not colon and not line.endswith(":")) or not named <= steps.keys()


def check_prompts(doc, steps):
    if not has_practices(doc):
        return
    contexts, prompts = doc.get("contexts") or {}, doc["system_prompts"]
    header = prompts["shared_runtime_header"]
    for name in empty_in(contexts, CONTEXT_RULES):
        yield f"contexts has no {name}"
    for name in CONTEXTS:
        if not contexts.get(name, {}).get("values"):
            yield f"contexts.{name} does not say which values there are"
    if [line.partition(": ")[0] for line in header.splitlines()[:len(CONTEXTS)]] != [contexts.get(name, {}).get("line") for name in CONTEXTS]:
        yield f"the runtime's header must begin with the lines of contexts, in this order: {', '.join(CONTEXTS)}"
    if set(bracketed("role_permissions[", "]", header)) != {"role.role_id"}:
        yield "the runtime's header must look up permissions by role.role_id, because Independent_Review has those of the Verifier"
    for role in sorted(set(prompts) - {"shared_runtime_header", "Independent_Review"}):
        protocol = prompts[role]["template"].partition("EXECUTION PROTOCOL:\n")[2].partition("\nREQUIRED OUTPUTS")[0].strip()
        if not protocol:
            yield f"system_prompts.{role} has no EXECUTION PROTOCOL"
        for line in filter(str.strip, protocol.splitlines()):
            if misleads(line, steps):
                yield f"system_prompts.{role} must say where this applies, with a colon after it and ids of steps in brackets: {line[:60]}"


def named_sections(doc, steps):
    """What the first part of a dotted name can stand for."""
    classes = doc["escalation_and_retry_policy"]["failure_taxonomy"]
    failure = classes["Class_B_Gate_Failure"]
    sections = {**classes, "Class_B_Gate_Failure": {**failure, **failure["recovery_ladder"]}, **doc["artifact_templates"], **doc,
                "isolation": steps["2.3.2"].get("isolation")}
    return {name: section for name, section in sections.items() if isinstance(section, dict)}


def leads_to(place, names):
    """Whether these names lead somewhere from a place, one after the other. In a list, its first entry shows what the others hold."""
    for name in names:
        place = place[0] if isinstance(place, list) and place else place
        place = place.get(name) if isinstance(place, dict) else None
    return place is not None


def missing_names(sections, texts):
    """Dotted names in texts, given as pairs of a path and a text, that lead nowhere, also when only their first part is misspelled."""
    having = {}                         # each name in a section, with the sections that have it
    for name, section in sections.items():
        for key in section:
            having.setdefault(key, []).append(name)
    seen, compared = {}, 0              # whether a first part that is no section stands for a misspelled one with this name in it
    for path, text in texts:
        for name in DOTTED_NAME.findall(text):
            first, *rest = name.split(".")
            if rest[-1] in FILE_TYPES:
                continue
            if first in sections:
                place = sections[first]
                for part in rest:       # no further into a list: a text that means an entry of one says so in words
                    place = place.get(part) if isinstance(place, dict) else None
                lost = place is None
            else:
                asked = first, rest[0]
                if asked not in seen:
                    alike = having.get(rest[0], [])
                    compared += len(first) * sum(map(len, alike))
                    if compared > COMPARED:
                        raise ValueError("it has too many names like flow_rules.start that begin with no section")
                    seen[asked] = bool(difflib.get_close_matches(first, alike, 1, 0.8))
                lost = seen[asked]
            if lost:
                yield f"{path} mentions {name}, which does not exist"


def missing_keys(doc):
    """What flow_rules says of keys in templates that the templates do not have."""
    templates = {template["file"]: template for template in doc["artifact_templates"].values()}
    for table in ("optional_keys", "open_maps", "may_be_null"):
        for file, keys in doc["flow_rules"][table].items():
            for key in keys:
                if not leads_to(templates.get(file), key.split(".")):
                    yield f"flow_rules.{table} names {key}, which {file} does not have"


def check_model_map(levels, models, text_in):
    """A model for each level, and what a project says of the levels that it adds."""
    models = models if isinstance(models, dict) else {}
    if levels[-1] not in models:
        yield f"model_map needs a model for level {levels[-1]}"
    alike = Counter(str(name).upper() for name in {*levels, *models})
    for level, chosen in models.items():
        effort = chosen.get("effort", "none") if isinstance(chosen, dict) else None
        if type(effort) not in (str, int, float) or not str(effort).strip() or not text_in(chosen, "model"):
            yield f"model_map has no model for level {level}, or an effort that is not a word or a number"
            continue
        if not (isinstance(level, str) and LEVEL_NAME.fullmatch(level)) or alike[level.upper()] > 1:
            yield (f"model_map has a level '{level}' that is not one word of A-Z, a-z, 0-9, _ and - in quotes, "
                   "or that differs from another only in upper and lower case")
        if "vendor" in chosen and not text_in(chosen, "vendor"):
            yield f"model_map has a vendor without a name in level {level}"
        for key in sorted(set(chosen) - {"model", "effort", "vendor", "above", "use_for"}):
            yield f"model_map has an unknown key {key} in level {level}"
        if level not in levels and (text_in(chosen, "above") not in levels[:-1] or not text_in(chosen, "use_for")):
            yield f"model_map has '{level}', which is not one of {', '.join(levels)}, without use_for or the one below {levels[-1]} that it is above"
    places = Counter(text_in(chosen, "above") for level, chosen in models.items() if level not in levels and isinstance(chosen, dict))
    if any(place and times > 1 for place, times in places.items()):
        yield "model_map has two levels of its own above the same one"
