"""The planted faults of the script this pack was ported from, on the life cycle that it guards.

`data/` holds the structure of agentic-lifecycle's lifecycle.yaml and its adoption template at 54e1283: the ids, names
and numbers that the checks read, with every sentence taken out. Each case breaks one thing, and expects the finding to
name it."""
import copy
import os

import pytest
import yaml

from agent_verifier import Input, Part, all_, compile_plan, ext

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN = compile_plan(all_(*ext.checks_of(ext.find(
    'lifecycle-definition', os.path.join(os.path.dirname(HERE), 'agent_verifier_lifecycle_definition')))))


def load(name):
    with open(os.path.join(HERE, 'data', name), encoding='utf-8') as f:
        return yaml.safe_load(f)


LIFECYCLE, TEMPLATE = load('lifecycle.yaml'), load('lifecycle-adoption.yaml')


def dump(data):
    return yaml.dump(data, Dumper=getattr(yaml, 'CSafeDumper', yaml.SafeDumper))


def found(doc, record=None):
    parts = [Part('lifecycle.yaml', doc if isinstance(doc, str) else dump(doc))]
    if record is not None:
        parts.append(Part('lifecycle-adoption.yaml', dump(record)))
    report = PLAN(Input('change', tuple(parts)))
    assert report.errors == []
    return [f.why for f in report.findings]


@pytest.fixture
def doc():
    return copy.deepcopy(LIFECYCLE)


@pytest.fixture
def record():
    filled = copy.deepcopy(TEMPLATE)
    filled["lifecycle"]["ref"] = "0123abc"
    filled["project"] = {"name": "Example", "human_operator": "A. Person"}
    filled["model_map"] = {tier: "some-model" for tier in filled["model_map"]}
    filled["automated_checks"] = {step: "make check" for step in filled["automated_checks"]}
    return filled


def step(doc, step_id):
    for phase in doc["lifecycle"]:
        for group in [phase] + phase.get("sub_phases", []):
            for s in group.get("steps", []):
                if s["id"] == step_id:
                    return s
    raise KeyError(step_id)


def permissions(doc, role):
    return doc["artifact_templates"]["autonomy_matrix"]["role_permissions"][role]


def failures(doc, name):
    return doc["escalation_and_retry_policy"]["failure_taxonomy"][name]


def put(target, key, value):
    target[key] = value


GO_ON = {"when": "gate_passed"}
LIFECYCLE_FAULTS = {
    # Steps
    "step 4.2 is defined twice": lambda d: put(step(d, "4.1"), "id", "4.2"),
    "2.4.1: unknown participation type 'boss'": lambda d: put(step(d, "2.4.1")["roles"], "boss", ["Planner"]),
    "2.4.1: unknown role 'Intern'": lambda d: put(step(d, "2.4.1")["roles"], "monitor", ["Intern"]),
    "2.2.2: needs exactly one lead": lambda d: put(step(d, "2.2.2"), "roles", {}),
    "2.2.2: has no exit gate": lambda d: step(d, "2.2.2").pop("exit_gate"),
    "2.2.2: nobody decides the gate": lambda d: step(d, "2.2.2").pop("gate_decided_by"),
    "2.4.1: lead Verifier decides its own gate": lambda d: put(step(d, "2.4.1"), "gate_decided_by", ["Verifier"]),
    "2.2.2: Builder decides the gate but is not": lambda d: put(step(d, "2.2.2"), "gate_decided_by", ["Builder"]),
    "2.3.1: comprehension estimate 'M-H' is not a tier": lambda d: put(step(d, "2.3.1")["estimates"], "comprehension", "M-H"),
    "2.3.3: runs_from names unknown step 2.9.9": lambda d: put(step(d, "2.3.3"), "runs_from", "2.9.9"),
    # Flow
    "2.2.2: has no transitions": lambda d: step(d, "2.2.2").pop("transitions"),
    "2.2.2: transition to unknown step 2.9.9": lambda d: put(step(d, "2.2.2")["transitions"][0], "to", "2.9.9"),
    "2.2.2: a transition's gate can only be 'failed'": lambda d: put(step(d, "2.2.2")["transitions"][0], "gate", "maybe"),
    "profile full: unknown phases ['7']": lambda d: d["adoption"]["profiles"]["full"]["phases"].append("7"),
    "profile research: must include phases": lambda d: d["adoption"]["profiles"]["research"]["phases"].remove("4"),
    "profile full: step 2.2.3 can never be reached": lambda d: put(step(d, "2.2.2")["transitions"][0], "to", "2.3.1"),
    "profile development: step 2.4.2 can never lead to END": lambda d: step(d, "2.4.2")["transitions"].pop(),
    "profile full: step 2.4.1 can never lead to END": lambda d: step(d, "2.4.1")["transitions"].insert(0, {**GO_ON, "to": "2.3.1"}),
    "profile development: 2.1.2 needs hypothesis_registry.yaml": lambda d: step(d, "2.1.2")["inputs"].append("hypothesis_registry.yaml"),
    # Core rules
    "core_rules must be exactly": lambda d: d["adoption"]["core_rules"].pop("CR-03"),
    "sign off the Phase 0 files (CR-02)": lambda d: put(step(d, "0.3"), "gate_decided_by", ["Human_Operator", "Verifier"]),
    "3.1.1 can be reached without passing 2.4.1 (CR-03)": lambda d: put(step(d, "3.2.2")["transitions"][0], "to", "3.1.1"),
    "2.4.2 can be reached without passing 2.4.1 (CR-03)": lambda d: put(step(d, "2.1.1")["transitions"][0], "to", "2.4.2"),
    "roll back before anything else (CR-04)": lambda d: d["escalation_and_retry_policy"].pop("before_anything_else"),
    "after a Class D breach (CR-05)": lambda d: put(failures(d, "Class_D_Guardrail_Breach"), "resume_authorized_by", "Governance"),
    # Artifacts
    "input wish_list.yaml is neither produced": lambda d: step(d, "2.3.1")["inputs"].append("wish_list.yaml"),
    "external input spare is never used": lambda d: put(d["external_inputs"], "spare", {}),
    "tech_spec.yaml is both an external input and an output": lambda d: put(d["external_inputs"], "tech_spec.yaml", {}),
    "output maintenance_tickets.yaml is never used": lambda d: step(d, "2.2.1")["optional_inputs"].remove("maintenance_tickets.yaml"),
    "tech_spec.yaml is in more than one directory": lambda d: d["artifact_layout"]["src/"]["holds"].append("tech_spec.yaml"),
    "tech_spec.yaml has no directory": lambda d: d["artifact_layout"]["design/"]["holds"].remove("tech_spec.yaml"),
    "artifact_layout holds spare.md": lambda d: d["artifact_layout"]["design/"]["holds"].append("spare.md"),
    "2.2.2: produces tech_spec.yaml, but its owner Builder": lambda d: step(d, "2.2.2")["outputs"].append("tech_spec.yaml"),
    "problem_statement.md has no template": lambda d: d["document_templates"].pop("problem_statement.md"),
    "template spare.md is for something no step produces": lambda d: put(d["document_templates"], "spare.md", {"owner": "Planner"}),
    "tech_spec.yaml: template owner Planner differs": lambda d: put(d["artifact_templates"]["tech_spec"], "owner", "Planner"),
    "template tech_spec has no cycle_id": lambda d: d["artifact_templates"]["tech_spec"].pop("cycle_id"),
    "sources.compliance_verified starts as true": lambda d: put(d["artifact_templates"]["raw_corpus_index"]["sources"][0], "compliance_verified", True),
    # Permissions
    "role_permissions covers": lambda d: put(d["roles"], "Auditor", {}),
    "src/ should be writable by ['Builder'], not ['Builder', 'Verifier']": lambda d: permissions(d, "Verifier")["write_paths"].append("src/"),
    "audit_logs/ should be writable by []": lambda d: permissions(d, "Planner")["write_paths"].append("audit_logs/"),
    "Verifier may write to elsewhere/": lambda d: permissions(d, "Verifier")["append_paths"].append("elsewhere/"),
    "Verifier decides gates but cannot record them": lambda d: permissions(d, "Verifier")["append_paths"].clear(),
    "Planner decides gates but cannot record them": lambda d: permissions(d, "Planner")["allowed_tools"].remove("sign_gate"),
    "more than 1": lambda d: put(permissions(d, "Builder"), "budget_share", 0.5),
    # Policy and references
    "Class B routing has no route for step 3.1.1": lambda d: failures(d, "Class_B_Gate_Failure")["recovery_ladder"]["tier_3_exhausted"]["routing"].pop("3.1.1"),
    "Class C routing_on_cutoff has a route for 9": lambda d: put(failures(d, "Class_C_Budget_Overrun")["routing_on_cutoff"], "9", "x"),
    "one backoff time per retry": lambda d: put(failures(d, "Class_A_Transient"), "max_retries", 5),
    "mentions step 2.3.10, which does not exist": lambda d: put(d["system_prompts"]["Builder"], "template", "Go to 2.3.10."),
    "role Builder has no system prompt": lambda d: d["system_prompts"].pop("Builder"),
}


@pytest.mark.parametrize("expected", LIFECYCLE_FAULTS)
def test_lifecycle_fault_is_named(doc, expected):
    LIFECYCLE_FAULTS[expected](doc)
    problems = found(doc)
    assert any(expected in problem for problem in problems), problems


CHANGE = {"target": "1.2.1", "change": "Compare 5", "reason": "Crowded field"}
RECORD_FAULTS = {
    "is for version 1.0.0": lambda r: put(r["lifecycle"], "version", "1.0.0"),
    "not a branch": lambda r: put(r["lifecycle"], "ref", "main"),
    "project.name is empty": lambda r: put(r["project"], "name", ""),
    "project.human_operator is empty": lambda r: put(r["project"], "human_operator", ""),
    "profile '['full']' is not one of": lambda r: put(r, "profile", ["full"]),
    "model_map has no model for 'Fast / Flash'": lambda r: r["model_map"].pop("Fast / Flash"),
    "automated_checks has no command for step 2.3.1": lambda r: put(r["automated_checks"], "2.3.1", ""),
    "layout_overrides cannot rename lib/": lambda r: put(r, "layout_overrides", {"lib/": "x/"}),
    "layout_overrides cannot rename ./": lambda r: put(r, "layout_overrides", {"./": "x/"}),
    "src/ at ., which is not a directory": lambda r: put(r, "layout_overrides", {"src/": "./"}),
    "src/ at ../x, which is not a directory": lambda r: put(r, "layout_overrides", {"src/": "../x"}),
    "tests/acceptance/ inside tests/unit/": lambda r: put(r, "layout_overrides", {"tests/unit/": "tests"}),
    "src/ inside governance/": lambda r: put(r, "layout_overrides", {"src/": "governance/code/"}),
    "src/ inside verification/": lambda r: put(r, "layout_overrides", {"src/": "verification"}),
    "tailoring entry 1 has no reason": lambda r: put(r, "tailoring", [{**CHANGE, "reason": ""}]),
    "tailoring entry 1 changes a core rule": lambda r: put(r, "tailoring", [{**CHANGE, "target": "core rule cr-03"}]),
    "tailoring entry 2 changes a core rule": lambda r: put(r, "tailoring", [CHANGE, {**CHANGE, "target": "adoption.core_rules"}]),
}


@pytest.mark.parametrize("expected", RECORD_FAULTS)
def test_record_fault_is_named(doc, record, expected):
    RECORD_FAULTS[expected](record)
    problems = found(doc, record)
    assert any(expected in problem for problem in problems), problems


def test_the_real_life_cycle_and_a_filled_record_pass(doc, record):
    assert found(doc, record) == []


def test_ordinary_numbers_are_not_step_references(doc):
    step(doc, "2.3.1")["exit_gate"] += " Responds within 1.5 seconds on Python 3.9 and v2.7.1."
    assert found(doc) == []


@pytest.mark.parametrize("change", [
    {"profile": "research", "automated_checks": {}},                # the checks of phases left out are not needed
    {"layout_overrides": {"design/": "app/", "src/": "app/"}},      # one owner may merge its own folders
    {"layout_overrides": {"src/": "verification-src/"}},            # a similar name is not inside a folder
])
def test_what_a_project_may_change(doc, record, change):
    assert found(doc, {**record, **change}) == []


@pytest.mark.parametrize("text", ["", "a: 1\na: 2\n", "a: [", "version: 1.0.0\n"])
def test_a_file_that_cannot_be_read_is_a_finding(text):
    assert found(text)


def test_a_badly_laid_out_record_is_a_finding(doc, record):
    record["tailoring"] = ["skip it"]
    assert any("not laid out as expected" in x for x in found(doc, record))
