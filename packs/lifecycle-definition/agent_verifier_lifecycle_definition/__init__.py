"""The pack `lifecycle-definition`: an agentic life cycle written as YAML is consistent, and a project that adopts it
fills in its adoption record.

  lifecycle-definition.steps         one lead per step, who never decides its own gate, and known roles and tiers
  lifecycle-definition.flow          every step can be reached and can end, in every profile
  lifecycle-definition.core-rules    a person signs off the goals, nothing is released unverified, a failed rollout is undone
  lifecycle-definition.artifacts     every input comes from somewhere, every output is used, every file has one owner
  lifecycle-definition.permissions   each folder is writable by its owner alone, and the budget shares fit
  lifecycle-definition.policy        every failure has a route
  lifecycle-definition.references    the steps that the text names exist
  lifecycle-definition.adoption      a project's record fits the life cycle it copied, where `adoption` names the record

The format is the one of Level5Factory/agentic-lifecycle, versions 2 and 3. The checks are ported from its
scripts/validate_lifecycle.py at a07e4d3 and ca3f4dd, with the wording of its findings kept. They are stricter in some
places, and follow the core rules through each profile. They read structure: whether a rule is a good one is left to people."""
import posixpath
import re
from collections import Counter
from collections.abc import Hashable
from functools import lru_cache
from itertools import islice

import yaml

try:
    from yaml import CSafeLoader as SafeLoader          # the C one, where PyYAML has it
except ImportError:
    from yaml import SafeLoader

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import matches

AUTOMATED = "automated_check"
HUMAN = "Human_Operator"
RELEASE_TOOLS = {"deploy_production", "publish_release", "retire_service"}
GATE_PARTICIPATION = {"reviewer", "approver", "validator", "monitor"}
REQUIRED_PHASES = {"0", "4"}
ROLLBACK = ("3.1.2", "3.2.2")  # the one failed gate that leads forward: a rolled-back release
CORE_RULES = {f"CR-{number:02}" for number in range(1, 9)}
MERGE_RULES = {"CR-09", "CR-10", "CR-11"}       # since version 3: how a change reaches the main branch
MERGE_STEPS = ("2.3.2", "2.3.3")                # the review and the merge, which every change needs, whatever the profile
# Steps that nothing may go around: the step, what lies behind it, and the core rule.
BARRIERS = [("2.4.1", {"2.4.2", "3.1.1", "3.1.2"}, "CR-03")]
MERGE_BARRIERS = [("2.3.2", {"2.3.3"}, "CR-10"), ("2.3.3", {"2.4.1"}, "CR-09")]
PROTECTED = {"/governance/*", ".github/"}
RECORDS = {"!/governance/control_actions.yaml", "!/governance/alignment_audit_report.md"}       # what agents write there as they work
# Two-part ids such as 4.2 look like ordinary numbers in prose, so only longer ones are checked.
STEP_REFERENCE = re.compile(r"(?<![\w.])[0-4](?:\.[1-9]){2,3}(?!\w|\.\d)")
COMMIT = re.compile(r"[0-9a-fA-F]{7,40}")
NO_CHECK = {"", ":", "true", "/bin/true", "exit 0"}
SHAPE = (AttributeError, IndexError, KeyError, TypeError, ValueError)          # what a file with another layout leads to
NUMBERS = {"tag:yaml.org,2002:int", "tag:yaml.org,2002:float"}
ROOT_FILES = "./*"
# What a file may hold, so that a hostile one can neither crash a run nor stall it. agentic-lifecycle itself has 30 steps.
DEEPEST, LARGEST = 50, 250_000           # levels, and signs with every alias written out
WIDEST, LONGEST_NAME = 500, 200          # names in one mapping, and signs in a name
LONGEST_NUMBER = 20                      # signs
STEPS, TRANSITIONS, PROFILES = 200, 1_000, 20
MOST, LONGEST_PROBLEM = 100, 500         # problems that one check names in one file, and signs in each
TAG = re.compile("(?:^|[\r\n\x85\u2028\u2029])\ufeff?%TAG")           # after any end of a line that YAML knows


def steps_in_order(doc):
    for phase in doc["lifecycle"]:
        for group in [phase] + phase.get("sub_phases", []):
            yield from group.get("steps", [])


def all_steps(doc):
    steps = list(islice(steps_in_order(doc), STEPS + 1))
    if len(steps) > STEPS:
        raise ValueError(f"it has more than {STEPS} steps")
    return {step["id"]: step for step in steps}


def phase_of(step_id):
    return step_id.split(".")[0]


def participants(step):
    """Map each participating role to the ways it takes part."""
    found = {}
    for kind, names in step["roles"].items():
        for name in [names] if isinstance(names, str) else names:
            found.setdefault(name, set()).add(kind)
    return found


def matching_prefix(step_id, routes):
    """Longest routing key that is a prefix of the step id, or None."""
    matches = [key for key in routes if step_id == key or step_id.startswith(key + ".")]
    return max(matches, key=len, default=None)


def strings_in(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from strings_in(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for value in node:
            yield from strings_in(value, path)
    elif isinstance(node, str):
        yield path, node


def true_flags_in(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from true_flags_in(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for value in node:
            yield from true_flags_in(value, path)
    elif node is True:
        yield path


def reachable(start, edges, without=()):
    seen, queue = set(without), [start]
    while queue:
        node = queue.pop()
        if node not in seen:
            seen.add(node)
            queue.extend(edges.get(node, []))
    return seen.difference(without)


def check_steps(doc, steps):
    ids = Counter(step["id"] for step in steps_in_order(doc))
    for step_id in sorted(i for i, n in ids.items() if n > 1):
        yield f"step {step_id} is defined twice"

    roles, kinds = set(doc["roles"]), set(doc["participation_types"])
    tiers = set(doc["routing_rubric"]["tiers"])
    for step_id, step in steps.items():
        taking_part = participants(step)
        yield from (f"{step_id}: unknown participation type '{kind}'" for kind in step["roles"] if kind not in kinds)
        yield from (f"{step_id}: unknown role '{name}'" for name in taking_part if name not in roles)

        lead = step["roles"].get("lead")
        if not isinstance(lead, str):
            yield f"{step_id}: needs exactly one lead"

        if not step.get("exit_gate"):
            yield f"{step_id}: has no exit gate"
        deciders = step.get("gate_decided_by") or []
        if not deciders:
            yield f"{step_id}: nobody decides the gate"
        for decider in deciders:
            if decider == lead:
                yield f"{step_id}: lead {lead} decides its own gate (CR-01)"
            elif decider != AUTOMATED and not taking_part.get(decider, set()) & GATE_PARTICIPATION:
                yield f"{step_id}: {decider} decides the gate but is not a reviewer, approver, validator or monitor"

        for dimension in ("comprehension", "action"):
            if step["estimates"].get(dimension) not in tiers:
                yield f"{step_id}: {dimension} estimate '{step['estimates'].get(dimension)}' is not a tier"

        if "runs_from" in step and step["runs_from"] not in steps:
            yield f"{step_id}: runs_from names unknown step {step['runs_from']}"


def next_steps(step, inside, flow):
    """Where a step can lead within a profile. After a plain gate_passed, only what does not need a passed gate can be taken."""
    targets, passed = [], False
    for transition in step.get("transitions", []):
        if (transition["to"] in (flow["end"], flow["resume"]) or transition["to"] in inside) and not (passed and transition.get("gate") is None):
            targets.append(transition["to"])
            passed = passed or (transition["when"] == "gate_passed" and transition.get("gate") is None)
    return targets


def ways(doc, steps):
    """Of each profile: its name, the steps inside it, and where each of these can lead."""
    profiles = doc["adoption"]["profiles"]
    if sum(len(step.get("transitions", [])) for step in steps.values()) > TRANSITIONS:
        raise ValueError(f"it has more than {TRANSITIONS} transitions")
    if not 0 < len(profiles) <= PROFILES:
        raise ValueError(f"it has no profile, or more than {PROFILES} profiles")
    for name, profile in profiles.items():
        phases = set(profile["phases"])
        inside = {s: step for s, step in steps.items() if phase_of(s) in phases}
        yield name, inside, {s: next_steps(step, inside, doc["flow_rules"]) for s, step in inside.items()}


def check_flow(doc, steps):
    end, resume = doc["flow_rules"]["end"], doc["flow_rules"]["resume"]
    order, targets = list(steps), {end, resume, *steps}
    for step_id, step in steps.items():
        if not step.get("transitions"):
            yield f"{step_id}: has no transitions"
        for transition in step.get("transitions", []):
            if transition["to"] not in targets:
                yield f"{step_id}: transition to unknown step {transition['to']}"
            gate = transition.get("gate")
            if gate not in {None, "failed", "any"}:
                yield f"{step_id}: a transition's gate can only be 'failed' or 'any'"
            if gate is not None and transition["when"] == "gate_passed":
                yield f"{step_id}: a transition that needs a passed gate says that its gate is '{gate}'"
            if gate == "any" and "runs_until" not in step:
                yield f"{step_id}: only a step with runs_until may move on without its gate"
            back = order.index(transition["to"]) <= order.index(step_id) if transition["to"] in steps else False
            if gate == "failed" and not back and (step_id, transition["to"]) != ROLLBACK:
                yield f"{step_id}: a failed gate leads forward to {transition['to']}"
        if step.get("transitions") and all(t.get("gate") == "failed" for t in step["transitions"]):
            yield f"{step_id}: has no transition for a passed gate"

    known_phases = {phase["phase_id"] for phase in doc["lifecycle"]}
    start = doc["flow_rules"]["start"]
    producers = dict.fromkeys(doc["flow_rules"]["written_at_every_step"], set(steps))      # one set for all: no step is new to it
    for step_id, step in steps.items():
        for name in step["outputs"] + step.get("optional_outputs", []):
            producers.setdefault(name, set()).add(step_id)

    in_no_profile = set(steps)
    for name, inside, edges in ways(doc, steps):
        in_no_profile.difference_update(inside)
        phases = set(doc["adoption"]["profiles"][name]["phases"])
        if phases - known_phases:
            yield f"profile {name}: unknown phases {sorted(phases - known_phases)}"
        if not REQUIRED_PHASES <= phases:
            yield f"profile {name}: must include phases {sorted(REQUIRED_PHASES)}"
        sources = {}
        for step_id, leads_to in edges.items():
            for target in leads_to:
                sources.setdefault(target, []).append(step_id)
        seen, ending = reachable(start, edges), reachable(end, sources)
        for step_id in sorted(set(inside) - seen):
            yield f"profile {name}: step {step_id} can never be reached"
        for step_id in sorted(inside):
            if step_id not in ending:
                yield f"profile {name}: step {step_id} can never lead to {end}"
            before = reachable(start, edges, without=[step_id])
            for item in dict.fromkeys(inside[step_id]["inputs"]):
                if item in producers and producers[item].isdisjoint(before):
                    yield f"profile {name}: {step_id} needs {item}, which no earlier step produces"
    for step_id in sorted(in_no_profile):
        yield f"{step_id}: is in no profile"


def reachable_unpassed(step_id, doc, inside, edges):
    """The steps of a profile that can be reached though the gate of one never passes. What needs no passed gate still leads on."""
    if step_id in inside:
        left = [t for t in inside[step_id].get("transitions", []) if t.get("gate") is not None]
        edges = {**edges, step_id: next_steps({"transitions": left}, inside, doc["flow_rules"])}
    return reachable(doc["flow_rules"]["start"], edges)


def has_merge_rules(doc, steps):
    """Whether a life cycle says how a change reaches the main branch, as version 3 does. One that has a part of it needs all."""
    return bool(MERGE_RULES & set(doc["adoption"]["core_rules"])) or "isolation" in steps.get("2.3.2", {}) or any(name in section for name, section in (
        ("qa_policy", doc["artifact_templates"]), ("Independent_Review", doc["system_prompts"]),
        ("Class_E_Broken_Main", doc["escalation_and_retry_policy"]["failure_taxonomy"])))


def check_core_rules(doc, steps):
    """The core rules that show in the structure. CR-01 is in check_steps."""
    merging = has_merge_rules(doc, steps)
    phase_0 = {name for step_id in ("0.1", "0.2", "0.3") for name in steps[step_id]["outputs"]}
    unsigned = (phase_0 | {"lifecycle.yaml", "lifecycle-adoption.yaml"}) - set(doc["flow_rules"]["signed_files"])
    if unsigned:
        yield f"signed_files leaves out {sorted(unsigned)} (CR-02)"
    left_out = (CORE_RULES | MERGE_RULES if merging else CORE_RULES) - set(doc["adoption"]["core_rules"])
    if left_out:
        yield f"core_rules leaves out {sorted(left_out)}"
    if steps["0.3"].get("gate_decided_by") != [HUMAN]:
        yield f"0.3: only {HUMAN} may sign off the Phase 0 files (CR-02)"

    for name, inside, edges in ways(doc, steps):
        unsigned = reachable_unpassed("0.3", doc, inside, edges)
        if doc["flow_rules"]["resume"] in unsigned or any(phase_of(s) != "0" for s in unsigned & set(inside)):
            yield f"profile {name}: work can start without passing 0.3 (CR-02)"
        for barrier, behind, rule in BARRIERS + MERGE_BARRIERS if merging else BARRIERS:
            for step_id in sorted(behind & set(inside) & reachable_unpassed(barrier, doc, inside, edges)):
                yield f"profile {name}: {step_id} can be reached without passing {barrier} ({rule})"

    if not any(t["to"] == "3.2.2" and t.get("gate") == "any" for t in steps["3.2.1"].get("transitions", [])):
        yield "3.2.1: an incident must not wait for the gate"

    policy = doc["escalation_and_retry_policy"]
    if not policy.get("before_anything_else", {}).get("3.1.2"):
        yield "3.1.2 has no rule to roll back before anything else (CR-04)"
    breach = policy["failure_taxonomy"]["Class_D_Guardrail_Breach"]
    if breach.get("resume_authorized_by") != HUMAN or breach.get("retryable") is not False:
        yield f"only {HUMAN} may allow work to resume after a Class D breach (CR-05)"
    if merging:
        yield from check_merging(doc, steps)


def check_merging(doc, steps):
    """The rest of CR-09 to CR-11, beside the ways around a step."""
    broken_main = doc["escalation_and_retry_policy"]["failure_taxonomy"].get("Class_E_Broken_Main", {})
    if not all(broken_main.get(key) for key in ("settled", "restore")):
        yield "Class E does not say when a commit is settled and how main is restored (CR-11)"
    protected = set(doc["artifact_templates"].get("qa_policy", {}).get("protected_paths") or [])
    if not PROTECTED <= protected:
        yield "qa_policy must protect governance/ and .github/ (CR-09)"
    for path in sorted(path for path in protected - RECORDS if path.startswith("!")):
        yield f"qa_policy lifts the protection of {path[1:]} (CR-09)"
    if not doc["system_prompts"].get("Independent_Review"):
        yield "system_prompts has no Independent_Review for 2.3.2 (CR-10)"
    for step_id in MERGE_STEPS:
        if steps[step_id].get("gate_decided_by") != [AUTOMATED]:
            yield f"{step_id}: only deterministic checks may allow a merge (CR-09)"
    isolation = steps["2.3.2"].get("isolation") or {}
    apart = all(isinstance(isolation.get(key), list) and isolation[key] for key in ("sees", "never_sees"))
    if not apart or steps["2.3.2"]["roles"].get("lead") == steps["2.3.1"]["roles"].get("lead"):
        yield "2.3.2: the review must be isolated and not led by the author's role (CR-10)"


def check_artifacts(doc, steps):
    always = set(doc["flow_rules"]["written_at_every_step"])
    external = set(doc["external_inputs"])
    produced, consumed = {}, set()
    for step_id, step in steps.items():
        for name in step["outputs"] + step.get("optional_outputs", []):
            produced.setdefault(name, []).append(step_id)
        consumed.update(step["inputs"] + step.get("optional_inputs", []))

    known = set(produced) | always
    for name in sorted(consumed - known - external):
        yield f"input {name} is neither produced by a step nor listed in external_inputs"
    for name in sorted(external - consumed):
        yield f"external input {name} is never used"
    for name in sorted(external & known):
        yield f"{name} is both an external input and an output"
    for name in sorted(known - consumed):
        yield f"output {name} is never used by any step"

    owners = {}
    for directory, entry in doc["artifact_layout"].items():
        for name in entry["holds"]:
            if name in owners:
                yield f"{name} is in more than one directory of artifact_layout"
            owners[name] = entry["owner"]
    for name in sorted(known - set(owners)):
        yield f"{name} has no directory in artifact_layout"
    for name in sorted(set(owners) - known):
        yield f"artifact_layout holds {name}, which no step produces"
    taking_part = {step_id: participants(step) for step_id, step in steps.items()}
    for name, step_ids in produced.items():
        for step_id in step_ids:
            if name in owners and owners[name] not in taking_part[step_id]:
                yield f"{step_id}: produces {name}, but its owner {owners[name]} takes no part"

    described = {t["file"]: t["owner"] for t in doc["artifact_templates"].values()}
    for section in ("document_templates", "folder_templates"):
        described.update({name: entry["owner"] for name, entry in doc[section].items()})
    for name in sorted(known):
        if name.endswith((".yaml", ".md", "/")) and name not in described:
            yield f"{name} has no template"
    for name, owner in described.items():
        if name not in known:
            yield f"template {name} is for something no step produces"
        elif owners.get(name, owner) != owner:
            yield f"{name}: template owner {owner} differs from artifact_layout owner {owners[name]}"
    for name, template in doc["artifact_templates"].items():
        rows = [row for value in template.values() if isinstance(value, list) for row in value]
        if "cycle_id" not in template and not any("cycle_id" in row for row in rows if isinstance(row, dict)):
            yield f"template {name} has no cycle_id"
    for path in true_flags_in(doc["artifact_templates"]):
        yield f"template {path} starts as true, so a copy would claim something that has not happened"


def check_permissions(doc, steps):
    matrix = doc["artifact_templates"]["autonomy_matrix"]
    permissions = matrix["role_permissions"]
    agents = set(doc["roles"]) - {"Human_Operator"}
    if set(permissions) != agents:
        yield f"role_permissions covers {sorted(permissions)}, expected {sorted(agents)}"
    writers_of = {}
    for role, permission in permissions.items():
        for key in ("write_paths", "append_paths", "allowed_tools", "needs_gate_log_approval"):
            if not isinstance(permission.get(key, []), list):           # one word would be read sign by sign
                raise TypeError(f"{key} of {role} is not a list")
        for path in permission["write_paths"]:
            writers_of.setdefault(path, set()).add(role)
    for directory, entry in doc["artifact_layout"].items():
        writers = writers_of.get(directory, set())
        expected = set() if entry.get("append_only") else {entry["owner"]}
        if writers != expected:
            yield f"{directory} should be writable by {sorted(expected)}, not {sorted(writers)}"
    for role, permission in permissions.items():
        for path in permission["write_paths"] + permission["append_paths"]:
            if path not in doc["artifact_layout"]:
                yield f"{role} may write to {path}, which is not in artifact_layout"
        for path in permission["append_paths"]:
            entry = doc["artifact_layout"].get(path, {"append_only": True})
            if not entry.get("append_only") and entry["owner"] != role:
                yield f"{role} may add to {path}, which {entry['owner']} owns"
    deciders = {role for step in steps.values() for role in step.get("gate_decided_by") or []}
    for role, permission in permissions.items():
        can_record = "audit_logs/" in permission["append_paths"], "sign_gate" in permission["allowed_tools"]
        if role in deciders and not all(can_record):
            yield f"{role} decides gates but cannot record them"
        if role not in deciders and any(can_record):
            yield f"{role} decides no gate but could record one"
        for tool in sorted(RELEASE_TOOLS & set(permission["allowed_tools"])):
            if tool not in permission.get("needs_gate_log_approval", []):
                yield f"{role} may use {tool} without an approval"
    shares = [(f"budget share of {role}", permission["budget_share"]) for role, permission in permissions.items()]
    shares.append(("contingency reserve", matrix["global_budget"]["contingency_reserve"]))
    odd = [name for name, share in shares if type(share) not in (int, float) or not 0 <= share <= 1]
    for name in odd:
        yield f"the {name} must be a number from 0 to 1"
    total = 0 if odd else sum(share for _, share in shares)
    if total > 1 + 1e-9:
        yield f"budget shares and reserve add up to {total:.3f}, more than 1"


def check_policy(doc, steps):
    taxonomy = doc["escalation_and_retry_policy"]["failure_taxonomy"]
    ladder = taxonomy["Class_B_Gate_Failure"]["recovery_ladder"]
    routes = {
        "Class B routing": ladder["tier_3_exhausted"]["routing"],
        "Class C routing_on_cutoff": taxonomy["Class_C_Budget_Overrun"]["routing_on_cutoff"],
    }
    for name, table in routes.items():
        for step_id in steps:
            if not table.get(matching_prefix(step_id, table)):
                yield f"{name} has no route for step {step_id}"
        for key in table:
            if not any(step_id == key or step_id.startswith(key + ".") for step_id in steps):
                yield f"{name} has a route for {key}, which matches no step"
    transient = taxonomy["Class_A_Transient"]
    if len(transient["backoff_seconds"]) != transient["max_retries"]:
        yield "Class A needs one backoff time per retry"


def check_references(doc, steps):
    known = set(steps)
    for phase in doc["lifecycle"]:
        known.update(sub["sub_phase_id"] for sub in phase.get("sub_phases", []))
    for step in steps.values():
        known.update(sub["id"] for sub in step.get("sub_steps", []))
    for section in ("roles", "escalation_and_retry_policy", "flow_rules", "adoption", "lifecycle", "system_prompts"):
        for path, text in strings_in(doc[section], section):
            for reference in STEP_REFERENCE.findall(text):
                if reference not in known:
                    yield f"{path} mentions step {reference}, which does not exist"
    for role in doc["roles"]:
        if role != "Human_Operator" and role not in doc["system_prompts"]:
            yield f"role {role} has no system prompt"


def check_layout(doc, overrides):
    layout = doc["artifact_layout"]
    for directory in overrides:
        if directory not in layout or directory == ROOT_FILES:
            yield f"layout_overrides cannot rename {directory}"
    final = {d: posixpath.normpath(overrides.get(d, d)) for d in layout if d != ROOT_FILES}
    for directory, path in final.items():
        if path == "." or path.startswith(("/", "..")) or set(path) & set("*?["):
            yield f"layout_overrides puts {directory} at {path}, which is not a directory inside the project"
        for other, other_path in final.items():
            inside = path == other_path or path.startswith(other_path + "/")
            separate = bool(layout[directory].get("append_only")) != bool(layout[other].get("append_only"))
            if inside and (separate or layout[directory]["owner"] != layout[other]["owner"]):
                yield f"layout_overrides puts {directory} inside {other}, which {layout[other]['owner']} owns"


def text_in(section, key):
    value = (section or {}).get(key)
    return value.strip() if isinstance(value, str) else ""


def check_adoption(doc, record):
    known = {"lifecycle", "project", "profile", "model_map", "automated_checks", "layout_overrides", "tailoring"}
    for key in sorted(set(record) - known):
        yield f"unknown key {key}"

    source, version = record.get("lifecycle"), doc["version"]
    if text_in(source, "version") != version:
        yield f"adoption record is for version {text_in(source, 'version')}, but this lifecycle is {version}"
    ref = text_in(source, "ref")
    if not COMMIT.fullmatch(ref) and ref not in {version, f"v{version}"}:
        yield f"lifecycle.ref must be the commit you copied, or the tag v{version}"
    for key in ("name", "human_operator"):
        if not text_in(record.get("project"), key):
            yield f"project.{key} is empty"
    if text_in(record.get("project"), "human_operator").lower() in {role.lower() for role in doc["roles"]}:
        yield "project.human_operator must name a person, not a role"

    for tier in sorted({t["model_tier"] for t in doc["routing_rubric"]["tiers"].values()}):
        if not text_in(record.get("model_map"), tier):
            yield f"model_map has no model for '{tier}'"

    profile = doc["adoption"]["profiles"].get(str(record.get("profile")))
    if profile is None:
        yield f"profile '{record.get('profile')}' is not one of {sorted(doc['adoption']['profiles'])}"
    steps = all_steps(doc)
    always = MERGE_STEPS if has_merge_rules(doc, steps) else ()
    for step_id, step in steps.items():
        needed = profile and (phase_of(step_id) in profile["phases"] or step_id in always) and AUTOMATED in step["gate_decided_by"]
        command = text_in(record.get("automated_checks"), step_id)
        if needed and (command in NO_CHECK or command.startswith("#")):
            yield f"automated_checks has no command for step {step_id}"

    yield from check_layout(doc, record.get("layout_overrides") or {})

    for number, change in enumerate(record.get("tailoring") or [], start=1):
        for key in ("target", "change", "reason"):
            if not change.get(key):
                yield f"tailoring entry {number} has no {key}"
        named = re.findall(r"cr-\d+", str(change.get("target")).lower())
        if named or "core_rules" in str(change.get("target")):
            yield f"tailoring entry {number} changes a core rule, which every project keeps"


class UniqueKeyLoader(SafeLoader):
    """YAML silently keeps the last of two equal keys. Refuse them instead, and what would take too long."""

    def construct_scalar(self, node):
        """A number such as 1:30 is in base 60, and PyYAML takes very long over a long one. Python does over many whose hash is the same."""
        value = super().construct_scalar(node)
        if node.tag in NUMBERS and len(value) > LONGEST_NUMBER:
            raise yaml.YAMLError(f"a number has more than {LONGEST_NUMBER} signs{node.start_mark}")
        return value

    def construct_mapping(self, node, deep=False):
        seen = set()
        if len(node.value) > WIDEST:
            raise yaml.YAMLError(f"a mapping has more than {WIDEST} names{node.start_mark}")
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise yaml.YAMLError(f"a mapping takes in another with <<, which is not read here: write out its names{key_node.start_mark}")
            if len(key_node.value) > LONGEST_NAME:
                raise yaml.YAMLError(f"a name has more than {LONGEST_NAME} signs{key_node.start_mark}")
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, Hashable):
                raise yaml.YAMLError(f"found unhashable key{key_node.start_mark}")
            if key in seen:
                raise yaml.YAMLError(f"key '{key}' appears twice{node.start_mark}")
            seen.add(key)
        return super().construct_mapping(node, deep)


def hold_to_bounds(events):
    """Refuse a text that is nested so deep that building it would crash Python, or that is so long, with what its aliases
    stand for, that nobody could walk through it. An alias is written in two signs and can stand for thousands."""
    total, documents = 0, 0
    open_now, known = [], {}            # each open collection: where it began, its anchor, the levels in it; each anchor: length, levels
    for event in events:
        levels = 0                      # that this event brings, below those that are open
        if isinstance(event, yaml.DocumentStartEvent):
            documents += 1
        elif isinstance(event, yaml.CollectionStartEvent):
            open_now.append([total, event.anchor, 0])
            known.pop(event.anchor, None)
            total += 1 + len(event.tag or "")
        elif isinstance(event, yaml.CollectionEndEvent):
            start, anchor, inner = open_now.pop()
            levels = inner + 1
            known[anchor] = total - start, levels
        elif isinstance(event, yaml.ScalarEvent):
            length = len(event.value) + 1 + len(event.tag or "")
            known[event.anchor] = length, 0
            total += length
        elif isinstance(event, yaml.AliasEvent):
            if event.anchor not in known:
                raise ValueError(f"the alias *{event.anchor} stands for nothing, or for something that it is a part of")
            length, levels = known[event.anchor]
            total += length
        if open_now:
            open_now[-1][2] = max(open_now[-1][2], levels)
        if len(open_now) + levels > DEEPEST or total > LARGEST:
            raise ValueError(f"it is nested more than {DEEPEST} deep, or longer than {LARGEST} signs with its aliases written out")
        if documents > 1:
            raise ValueError("it holds more than one document")


@lru_cache(maxsize=16)                  # every check here reads the same files, and changes nothing in what it gets
def read_once(text):
    """The YAML in a text, and why it cannot be read. A failure is remembered too: it can take as long as a success."""
    if TAG.search(text):                # one sets a prefix of any length for tags of a few signs, and many of them take very long
        return None, "it has a %TAG directive, which is not read here"
    try:
        hold_to_bounds(yaml.parse(text, SafeLoader))
        loader = UniqueKeyLoader(text)
        try:
            return loader.get_single_data(), None
        finally:
            loader.dispose()
    except (yaml.YAMLError, *SHAPE) as e:                   # PyYAML lets those of Python through, as for the month 13
        return None, " ".join(str(e).split())


def read(text):
    """The YAML in a text. ValueError when it cannot be read."""
    doc, why = read_once(text)
    if why is not None:
        raise ValueError(why)
    return doc


GROUPS = {
    "steps": check_steps, "flow": check_flow, "core-rules": check_core_rules, "artifacts": check_artifacts,
    "permissions": check_permissions, "policy": check_policy, "references": check_references,
}


def checks(s):
    files, records = tuple(s["files"]), tuple(s["adoption"])
    if not files:                       # the checks would look at nothing. The core refuses a pattern that matches no file.
        raise ValueError("files: name the life cycle")

    def found(rule, part, problems, state=False):
        """The problems as findings. A file that is not laid out as the format says is one more finding, and always a new one."""
        whys, more = [], []
        try:
            for why in islice(problems(), MOST + 1):
                whys.append(why)
        except SHAPE as e:
            more.append(f"not laid out as expected ({type(e).__name__}: {e})")
        if len(whys) > MOST:
            whys, more = whys[:MOST], [f"there are more problems than these {MOST}"]
        return [Finding(rule, part.name, why if len(why) <= LONGEST_PROBLEM else why[:LONGEST_PROBLEM] + "...", state=state and n < len(whys))
                for n, why in enumerate(whys + more)]

    def named(i, patterns):
        """The files of these names. A deleted one has no text and is not in the tree."""
        return [p for p in i.parts if p.kind == "file" and matches(p.name, patterns) and (p.text or p.name in i.tree)]

    def unread(i, rule, patterns):
        return [Finding(rule, x, "the file cannot be read: it is a link, too large or no text") for x in i.unread if matches(x, patterns)]

    def all_there(i, setting):
        """LookupError when one of the files that a setting names is not there. The others say nothing about it."""
        lost = [x for x in s[setting] if not named(i, [x]) and not any(matches(u, [x]) for u in i.unread)]
        if lost:
            raise LookupError(f"no file is named {' or '.join(lost)} (see [pack.lifecycle-definition] settings.{setting})")

    def all_known(i):
        """LookupError when a life cycle has a core rule that this pack does not know, because nobody looked at that rule."""
        for p in named(i, files):
            try:
                doc = read(p.text)
                new = sorted(str(rule) for rule in doc["adoption"]["core_rules"] if rule not in CORE_RULES | MERGE_RULES)
            except SHAPE:                   # which is a finding already
                continue
            if new:
                more = f" and {len(new) - 1} more" if new[1:] else ""
                raise LookupError(f"{p.name} has the core rule {new[0]}{more}, which this version of the pack does not know")

    def group(name, look):
        rule = "lifecycle-definition." + name

        def run(i):
            yield from unread(i, rule, files)
            for p in named(i, files):
                def problems(p=p):
                    doc = read(p.text)
                    return look(doc, all_steps(doc))
                yield from found(rule, p, problems, state=True)
            all_there(i, "files")
            if name == "core-rules":
                all_known(i)
        return Check(rule, run, frozenset({"change"}), ENFORCE, "structural", files)

    def adoption(i):
        rule = "lifecycle-definition.adoption"
        definitions, broken = named(i, files), unread(i, rule, files)
        yield from unread(i, rule, records)
        for p in named(i, records):
            if len(definitions) != 1 or broken:
                yield Finding(rule, p.name, "there must be one life cycle to hold the record against, and one that can be read: "
                                            f"here are {len(definitions)}, and {len(broken)} that cannot be read")
                continue
            yield from found(rule, p, lambda p=p: check_adoption(read(definitions[0].text), read(p.text)))
        all_there(i, "adoption")
        if definitions:                 # without any, each record has its finding
            all_there(i, "files")

    made = [group(name, look) for name, look in GROUPS.items()]
    if records:                         # a project that only defines a life cycle has no record
        made.append(Check("lifecycle-definition.adoption", adoption, frozenset({"change"}), ENFORCE, "structural", files + records))
    return made


# A small life cycle, of a bakery that lets agents plan its menu. It is consistent, and each fixture breaks one thing.
BAKERY = """
version: "1.0.0"
roles: {Human_Operator: {}, Governance: {}, Verifier: {}}
participation_types: {lead: "", approver: ""}
routing_rubric: {tiers: {L: {model_tier: small}}}
escalation_and_retry_policy:
  before_anything_else: {"3.1.2": "Take the new menu down."}
  failure_taxonomy:
    Class_A_Transient: {max_retries: 2, backoff_seconds: [1, 5]}
    Class_B_Gate_Failure: {recovery_ladder: {tier_3_exhausted: {routing: {"0": ask, "2": ask, "3": ask, "4": ask}}}}
    Class_C_Budget_Overrun: {routing_on_cutoff: {"0": stop, "2": stop, "3": stop, "4": stop}}
    Class_D_Guardrail_Breach: {resume_authorized_by: Human_Operator, retryable: false}
flow_rules:
  {start: "0.1", end: END, resume: RESUME, written_at_every_step: [], signed_files: [menu.yaml, lifecycle.yaml, lifecycle-adoption.yaml]}
external_inputs: {}
adoption:
  profiles: {full: {phases: ["0", "2", "3", "4"]}}
  core_rules: {CR-01: "", CR-02: "", CR-03: "", CR-04: "", CR-05: "", CR-06: "", CR-07: "", CR-08: ""}
lifecycle:
  - phase_id: "0"
    steps:
      - {id: "0.1", roles: {lead: Governance, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: drafted,
         estimates: {comprehension: L, action: L}, inputs: [], optional_inputs: [lessons.yaml], outputs: [menu.yaml],
         transitions: [{when: gate_passed, to: "0.2"}]}
      - {id: "0.2", roles: {lead: Governance, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: priced,
         estimates: {comprehension: L, action: L}, inputs: [menu.yaml], outputs: [],
         transitions: [{when: gate_passed, to: "0.3"}, {when: "a price is missing", gate: failed, to: "0.1"}]}
      - {id: "0.3", roles: {lead: Governance, approver: [Human_Operator]}, gate_decided_by: [Human_Operator], exit_gate: signed,
         estimates: {comprehension: L, action: L}, inputs: [menu.yaml], outputs: [],
         transitions: [{when: gate_passed, to: "2.4.1"}]}
  - phase_id: "2"
    steps:
      - {id: "2.4.1", roles: {lead: Verifier, approver: [Governance]}, gate_decided_by: [Governance], exit_gate: tasted,
         estimates: {comprehension: L, action: L}, inputs: [menu.yaml], outputs: [tasting.yaml],
         transitions: [{when: gate_passed, to: "2.4.2"}]}
      - {id: "2.4.2", roles: {lead: Governance, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: printed,
         estimates: {comprehension: L, action: L}, inputs: [tasting.yaml], outputs: [card.yaml],
         transitions: [{when: gate_passed, to: "3.2.1"}]}
  - phase_id: "3"
    steps:
      - {id: "3.2.1", roles: {lead: Verifier, approver: [Governance]}, gate_decided_by: [Governance], exit_gate: watched,
         estimates: {comprehension: L, action: L}, inputs: [card.yaml], outputs: [], runs_until: "the shop closes",
         transitions: [{when: "a guest complains", gate: any, to: "3.2.2"}, {when: gate_passed, to: "4.1"}]}
      - {id: "3.2.2", roles: {lead: Governance, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: "put right",
         estimates: {comprehension: L, action: L}, inputs: [card.yaml], outputs: [],
         transitions: [{when: gate_passed, to: "4.1"}]}
  - phase_id: "4"
    steps:
      - {id: "4.1", roles: {lead: Governance, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: "written, after 2.4.1",
         estimates: {comprehension: L, action: L}, inputs: [tasting.yaml], outputs: [lessons.yaml],
         transitions: [{when: gate_passed, to: END}]}
artifact_layout:
  menus/: {owner: Governance, holds: [menu.yaml, card.yaml, lessons.yaml]}
  tastings/: {owner: Verifier, holds: [tasting.yaml]}
  audit_logs/: {owner: Governance, append_only: true, holds: []}
artifact_templates:
  autonomy_matrix:
    file: menu.yaml
    owner: Governance
    cycle_id: ""
    global_budget: {contingency_reserve: 0.1}
    role_permissions:
      Governance: {write_paths: [menus/], append_paths: [audit_logs/], allowed_tools: [sign_gate], budget_share: 0.6}
      Verifier: {write_paths: [tastings/], append_paths: [audit_logs/], allowed_tools: [sign_gate], budget_share: 0.3}
  card: {file: card.yaml, owner: Governance, cycle_id: ""}
  lessons: {file: lessons.yaml, owner: Governance, cycle_id: ""}
  tasting: {file: tasting.yaml, owner: Verifier, cycle_id: ""}
document_templates: {}
folder_templates: {}
system_prompts: {Governance: "Start at 2.4.1.", Verifier: ""}
"""
RECORD = """
lifecycle: {version: "1.0.0", ref: v1.0.0}
project: {name: Corner bakery, human_operator: The baker}
profile: full
model_map: {small: any}
"""


def _bakery(old='', new='', record=None):
    if old not in BAKERY:
        raise ValueError(f"{old!r} is not in the example")
    parts = [Part("lifecycle.yaml", BAKERY.replace(old, new, 1) if old else BAKERY)]
    return Input("change", (*parts, Part("lifecycle-adoption.yaml", record)) if record is not None else tuple(parts))


FIXTURES = [
    *[Fixture("lifecycle-definition." + name, False, _bakery()) for name in GROUPS],
    Fixture("lifecycle-definition.flow", False, _bakery('gate: failed, to: "0.1"', 'gate: failed, to: "0.2"')),       # it tries again
    *[Fixture("lifecycle-definition." + name, True, _bakery(old, new)) for name, old, new in (
        ("steps", "gate_decided_by: [Governance]", "gate_decided_by: [Verifier]"),
        ("steps", 'version: "1.0.0"', "version: 1\nversion: 2"),
        ("flow", 'to: "2.4.2"', 'to: "3.2.1"'),
        ("core-rules", 'to: "2.4.1"', 'to: "2.4.2"'),
        ("core-rules", 'CR-08: ""', 'CR-08: "", CR-09: ""'),        # with a part of the rules on merging, it needs them all
        ("artifacts", "inputs: [tasting.yaml]", "inputs: [wish.yaml]"),
        ("permissions", "write_paths: [tastings/]", "write_paths: [tastings/, menus/]"),
        ("permissions", "budget_share: 0.3", "budget_share: .nan"),
        ("policy", '"3": stop, "4": stop}', '"3": stop}'),
        ("references", "Start at 2.4.1.", "Start at 2.4.9."),
    )],
    *[Fixture("lifecycle-definition.adoption", finds, given, {"adoption": ["lifecycle-adoption.yaml"]}) for finds, given in (
        (False, _bakery(record=RECORD)),
        (True, _bakery(record=RECORD.replace("ref: v1.0.0", "ref: main"))),
        (True, _bakery(record=RECORD.replace("The baker", '""'))),
        (True, Input("change", (Part("lifecycle-adoption.yaml", RECORD),))),
        (True, Input("change", _bakery().parts, unread=("lifecycle-adoption.yaml",))),
    )],
    Fixture("lifecycle-definition.steps", True, Input("change", (), unread=("lifecycle.yaml",))),
]

pack = Pack("lifecycle-definition", (1, 4), checks, {
    "files": ["lifecycle.yaml"],
    "adoption": [],
}, FIXTURES)
