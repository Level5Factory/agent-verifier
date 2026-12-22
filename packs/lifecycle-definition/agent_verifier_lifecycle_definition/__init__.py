"""The pack `lifecycle-definition`: an agentic life cycle written as YAML is consistent, and a project that adopts it
fills in its adoption record.

  lifecycle-definition.steps         one lead per step, who never decides its own gate, and known roles and tiers
  lifecycle-definition.flow          every step can be reached and can end, in every profile
  lifecycle-definition.core-rules    a person signs off the goals, nothing is released unverified, a failed rollout is undone
  lifecycle-definition.artifacts     every input comes from somewhere, every output is used, every file has one owner
  lifecycle-definition.permissions   each folder is writable by its owner alone, and the budget shares fit
  lifecycle-definition.policy        every failure has a route
  lifecycle-definition.references    the steps that the text names exist
  lifecycle-definition.adoption      a project's record fits the life cycle it copied

The format is the one of Level5Factory/agentic-lifecycle, version 2. The checks are ported from its
scripts/validate_lifecycle.py at 54e1283, with the wording of its findings kept. They read structure: whether a rule is
a good one is left to people."""
import posixpath
import re

import yaml

try:
    from yaml import CSafeLoader as SafeLoader          # the C one, where PyYAML has it
except ImportError:
    from yaml import SafeLoader

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import matches

AUTOMATED = "automated_check"
HUMAN = "Human_Operator"
GATE_PARTICIPATION = {"reviewer", "approver", "validator", "monitor"}
REQUIRED_PHASES = {"0", "4"}
CORE_RULES = {f"CR-{number:02}" for number in range(1, 9)}
# Two-part ids such as 4.2 look like ordinary numbers in prose, so only longer ones are checked.
STEP_REFERENCE = re.compile(r"(?<![\w.])[0-4](?:\.\d+){2,3}(?![\w]|\.\d)")
FIXED_REF = re.compile(r"[0-9a-f]{7,40}|v?\d+\.\d+\.\d+")


def steps_in_order(doc):
    for phase in doc["lifecycle"]:
        for group in [phase] + phase.get("sub_phases", []):
            yield from group.get("steps", [])


def all_steps(doc):
    return {step["id"]: step for step in steps_in_order(doc)}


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


def reachable(start, edges):
    seen, queue = set(), [start]
    while queue:
        node = queue.pop()
        if node not in seen:
            seen.add(node)
            queue.extend(edges.get(node, []))
    return seen


def check_steps(doc, steps):
    ids = [step["id"] for step in steps_in_order(doc)]
    for step_id in sorted({i for i in ids if ids.count(i) > 1}):
        yield f"step {step_id} is defined twice"

    roles, kinds = set(doc["roles"]), set(doc["participation_types"])
    tiers = set(doc["routing_rubric"]["tiers"])
    for step_id, step in steps.items():
        taking_part = participants(step)
        for kind in set(step["roles"]) - kinds:
            yield f"{step_id}: unknown participation type '{kind}'"
        for name in set(taking_part) - roles:
            yield f"{step_id}: unknown role '{name}'"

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


def next_steps(step, inside, end):
    """Where a step can lead within a profile. Nothing after a plain gate_passed can be taken."""
    targets = []
    for transition in step.get("transitions", []):
        if transition["to"] == end or transition["to"] in inside:
            targets.append(transition["to"])
            if transition["when"] == "gate_passed" and "gate" not in transition:
                break
    return targets


def check_flow(doc, steps):
    end, resume = doc["flow_rules"]["end"], doc["flow_rules"]["resume"]
    for step_id, step in steps.items():
        if not step.get("transitions"):
            yield f"{step_id}: has no transitions"
        for transition in step.get("transitions", []):
            if transition["to"] not in {end, resume, *steps}:
                yield f"{step_id}: transition to unknown step {transition['to']}"
            if transition.get("gate", "failed") != "failed":
                yield f"{step_id}: a transition's gate can only be 'failed'"

    known_phases = {phase["phase_id"] for phase in doc["lifecycle"]}
    produced_in = {name: set(known_phases) for name in doc["flow_rules"]["written_at_every_step"]}
    for step_id, step in steps.items():
        for name in step["outputs"] + step.get("optional_outputs", []):
            produced_in.setdefault(name, set()).add(phase_of(step_id))

    for name, profile in doc["adoption"]["profiles"].items():
        phases = set(profile["phases"])
        if phases - known_phases:
            yield f"profile {name}: unknown phases {sorted(phases - known_phases)}"
        if not REQUIRED_PHASES <= phases:
            yield f"profile {name}: must include phases {sorted(REQUIRED_PHASES)}"
        inside = {s: step for s, step in steps.items() if phase_of(s) in phases}
        edges = {s: next_steps(step, inside, end) for s, step in inside.items()}
        seen = reachable(doc["flow_rules"]["start"], edges)
        for step_id in sorted(set(inside) - seen):
            yield f"profile {name}: step {step_id} can never be reached"
        for step_id in sorted(inside):
            if end not in reachable(step_id, edges):
                yield f"profile {name}: step {step_id} can never lead to {end}"
            for item in inside[step_id]["inputs"]:
                if item in produced_in and not produced_in[item] & phases:
                    yield f"profile {name}: {step_id} needs {item}, which no included phase produces"


def check_core_rules(doc, steps):
    """The core rules that show in the structure. CR-01 is in check_steps."""
    if set(doc["adoption"]["core_rules"]) != CORE_RULES:
        yield f"core_rules must be exactly {sorted(CORE_RULES)}"
    if steps["0.3"].get("gate_decided_by") != [HUMAN]:
        yield f"0.3: only {HUMAN} may sign off the Phase 0 files (CR-02)"

    without_vnv = {s: step for s, step in steps.items() if s != "2.4.1"}
    edges = {s: next_steps(step, without_vnv, doc["flow_rules"]["end"]) for s, step in without_vnv.items()}
    # 3.2.1 is where a running service is watched. What it runs was verified in an earlier cycle.
    for released in ("2.4.2", "3.1.1", "3.1.2"):
        if released in reachable(doc["flow_rules"]["start"], edges):
            yield f"{released} can be reached without passing 2.4.1 (CR-03)"

    policy = doc["escalation_and_retry_policy"]
    if not policy.get("before_anything_else", {}).get("3.1.2"):
        yield "3.1.2 has no rule to roll back before anything else (CR-04)"
    if policy["failure_taxonomy"]["Class_D_Guardrail_Breach"].get("resume_authorized_by") != HUMAN:
        yield f"only {HUMAN} may allow work to resume after a Class D breach (CR-05)"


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
    for name, step_ids in produced.items():
        for step_id in step_ids:
            if name in owners and owners[name] not in participants(steps[step_id]):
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
        if "cycle_id" not in template:
            yield f"template {name} has no cycle_id"
    for path in true_flags_in(doc["artifact_templates"]):
        yield f"template {path} starts as true, so a copy would claim something that has not happened"


def check_permissions(doc, steps):
    matrix = doc["artifact_templates"]["autonomy_matrix"]
    permissions = matrix["role_permissions"]
    agents = set(doc["roles"]) - {"Human_Operator"}
    if set(permissions) != agents:
        yield f"role_permissions covers {sorted(permissions)}, expected {sorted(agents)}"
    for directory, entry in doc["artifact_layout"].items():
        writers = {role for role, p in permissions.items() if directory in p["write_paths"]}
        expected = set() if entry.get("append_only") else {entry["owner"]}
        if writers != expected:
            yield f"{directory} should be writable by {sorted(expected)}, not {sorted(writers)}"
    for role, permission in permissions.items():
        for path in permission["write_paths"] + permission["append_paths"]:
            if path not in doc["artifact_layout"]:
                yield f"{role} may write to {path}, which is not in artifact_layout"
    deciders = {role for step in steps.values() for role in step.get("gate_decided_by") or []}
    for role in sorted(deciders & set(permissions)):
        if "audit_logs/" not in permissions[role]["append_paths"] or "sign_gate" not in permissions[role]["allowed_tools"]:
            yield f"{role} decides gates but cannot record them"
    total = sum(p["budget_share"] for p in permissions.values())
    total += matrix["global_budget"]["contingency_reserve"]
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
            if matching_prefix(step_id, table) is None:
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
    for role in set(doc["roles"]) - {"Human_Operator"}:
        if role not in doc["system_prompts"]:
            yield f"role {role} has no system prompt"


def check_layout(doc, overrides):
    layout = doc["artifact_layout"]
    for directory in overrides:
        if directory not in layout or directory == "./":
            yield f"layout_overrides cannot rename {directory}"
    final = {d: posixpath.normpath(overrides.get(d, d)) for d in layout if d != "./"}
    for directory, path in final.items():
        if path == "." or path.startswith(("/", "..")):
            yield f"layout_overrides puts {directory} at {path}, which is not a directory inside the project"
        for other, other_path in final.items():
            inside = path == other_path or path.startswith(other_path + "/")
            if inside and layout[directory]["owner"] != layout[other]["owner"]:
                yield f"layout_overrides puts {directory} inside {other}, which {layout[other]['owner']} owns"


def check_adoption(doc, record):
    source, project = record.get("lifecycle") or {}, record.get("project") or {}
    if source.get("version") != doc["version"]:
        yield f"adoption record is for version {source.get('version')}, but this lifecycle is {doc['version']}"
    if not FIXED_REF.fullmatch(str(source.get("ref") or "")):
        yield "lifecycle.ref must be the commit or version tag you copied, not a branch"
    for key in ("name", "human_operator"):
        if not project.get(key):
            yield f"project.{key} is empty"

    models = record.get("model_map") or {}
    for tier in sorted({t["model_tier"] for t in doc["routing_rubric"]["tiers"].values()}):
        if not models.get(tier):
            yield f"model_map has no model for '{tier}'"

    profile = doc["adoption"]["profiles"].get(str(record.get("profile")))
    if profile is None:
        yield f"profile '{record.get('profile')}' is not one of {sorted(doc['adoption']['profiles'])}"
    commands = record.get("automated_checks") or {}
    for step_id, step in all_steps(doc).items():
        needed = profile and phase_of(step_id) in profile["phases"] and AUTOMATED in step["gate_decided_by"]
        if needed and not commands.get(step_id):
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
    """YAML silently keeps the last of two equal keys. Refuse them instead."""

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key, deep=True) for key, _ in node.value]
        for key in keys:
            if keys.count(key) > 1:
                raise yaml.YAMLError(f"key '{key}' appears twice{node.start_mark}")
        return super().construct_mapping(node, deep)


def read(part):
    """The YAML of a file. ValueError when it cannot be read."""
    try:
        # bandit knows only PyYAML's own safe loaders. This one is a SafeLoader too, so it builds nothing but plain data.
        return yaml.load(part.text, Loader=UniqueKeyLoader)     # nosec B506
    except yaml.YAMLError as e:
        raise ValueError(" ".join(str(e).split())) from e


GROUPS = {
    "steps": check_steps, "flow": check_flow, "core-rules": check_core_rules, "artifacts": check_artifacts,
    "permissions": check_permissions, "policy": check_policy, "references": check_references,
}
SHAPE = (AttributeError, IndexError, KeyError, TypeError, ValueError)


def checks(s):
    files, records = tuple(s["files"]), tuple(s["adoption"])

    def found(rule, part, problems):
        """The problems as findings. A file that is not laid out as the format says is one more finding."""
        try:
            return [Finding(rule, part.name, why) for why in problems()]
        except SHAPE as e:
            return [Finding(rule, part.name, f"not laid out as expected ({type(e).__name__}: {e})")]

    def group(name, look):
        rule = "lifecycle-definition." + name

        def run(i):
            for p in i.parts:
                if p.kind == "file" and matches(p.name, files):
                    def problems(p=p):
                        doc = read(p)
                        return list(look(doc, all_steps(doc)))
                    yield from found(rule, p, problems)
        return Check(rule, run, frozenset({"change"}), ENFORCE, "structural", files)

    def adoption(i):
        rule = "lifecycle-definition.adoption"
        definitions = [p for p in i.parts if p.kind == "file" and matches(p.name, files)]
        for p in i.parts:
            if p.kind != "file" or not matches(p.name, records):
                continue
            if len(definitions) != 1:
                yield Finding(rule, p.name, f"there must be one life cycle to hold the record against, not {len(definitions)}")
                continue
            yield from found(rule, p, lambda p=p: list(check_adoption(read(definitions[0]), read(p))))

    return [*[group(name, look) for name, look in GROUPS.items()],
            Check("lifecycle-definition.adoption", adoption, frozenset({"change"}), ENFORCE, "structural", files + records)]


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
    Class_B_Gate_Failure: {recovery_ladder: {tier_3_exhausted: {routing: {"0": ask, "2": ask, "4": ask}}}}
    Class_C_Budget_Overrun: {routing_on_cutoff: {"0": stop, "2": stop, "4": stop}}
    Class_D_Guardrail_Breach: {resume_authorized_by: Human_Operator}
flow_rules: {start: "0.3", end: END, resume: RESUME, written_at_every_step: []}
external_inputs: {}
adoption:
  profiles: {full: {phases: ["0", "2", "4"]}}
  core_rules: {CR-01: "", CR-02: "", CR-03: "", CR-04: "", CR-05: "", CR-06: "", CR-07: "", CR-08: ""}
lifecycle:
  - phase_id: "0"
    steps:
      - {id: "0.3", roles: {lead: Governance, approver: [Human_Operator]}, gate_decided_by: [Human_Operator], exit_gate: signed,
         estimates: {comprehension: L, action: L}, inputs: [lessons.yaml], outputs: [menu.yaml],
         transitions: [{when: gate_passed, to: "2.4.1"}]}
  - phase_id: "2"
    steps:
      - {id: "2.4.1", roles: {lead: Verifier, approver: [Governance]}, gate_decided_by: [Governance], exit_gate: tasted,
         estimates: {comprehension: L, action: L}, inputs: [menu.yaml], outputs: [tasting.yaml],
         transitions: [{when: gate_passed, to: "2.4.2"}]}
      - {id: "2.4.2", roles: {lead: Governance, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: printed,
         estimates: {comprehension: L, action: L}, inputs: [tasting.yaml], outputs: [card.yaml],
         transitions: [{when: gate_passed, to: "4.1"}]}
  - phase_id: "4"
    steps:
      - {id: "4.1", roles: {lead: Governance, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: "written, after 2.4.1",
         estimates: {comprehension: L, action: L}, inputs: [card.yaml], outputs: [lessons.yaml],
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
    *[Fixture("lifecycle-definition." + name, True, _bakery(old, new)) for name, old, new in (
        ("steps", "gate_decided_by: [Governance]", "gate_decided_by: [Verifier]"),
        ("steps", 'version: "1.0.0"', "version: 1\nversion: 2"),
        ("flow", 'to: "2.4.2"', 'to: "4.1"'),
        ("core-rules", 'to: "2.4.1"', 'to: "2.4.2"'),
        ("artifacts", "inputs: [card.yaml]", "inputs: [wish.yaml]"),
        ("permissions", "write_paths: [tastings/]", "write_paths: [tastings/, menus/]"),
        ("policy", '{"0": stop, "2": stop, "4": stop}', '{"0": stop, "2": stop}'),
        ("references", "Start at 2.4.1.", "Start at 2.4.9."),
    )],
    Fixture("lifecycle-definition.adoption", False, _bakery(record=RECORD)),
    Fixture("lifecycle-definition.adoption", True, _bakery(record=RECORD.replace("ref: v1.0.0", "ref: main"))),
    Fixture("lifecycle-definition.adoption", True, _bakery(record=RECORD.replace("The baker", '""'))),
    Fixture("lifecycle-definition.adoption", True, Input("change", (Part("lifecycle-adoption.yaml", RECORD),))),
]

pack = Pack("lifecycle-definition", (1, 0), checks, {
    "files": ["lifecycle.yaml"],
    "adoption": ["lifecycle-adoption.yaml"],
}, FIXTURES)
