"""The planted faults of the script this pack was ported from, on the life cycle that it guards.

`data/` holds the structure of agentic-lifecycle's lifecycle.yaml and its adoption template, version 2.0.0 at a07e4d3 and
version 3.0.0 at ca3f4dd: the ids, names and numbers that the checks read, with every sentence taken out. Each case breaks
one thing, and expects the finding to name it. Every test that takes `doc` runs with both versions."""
import copy
import os
import sys
import time

import pytest
import yaml

from agent_verifier import Input, Part, all_, compile_plan, ext

HERE = os.path.dirname(os.path.abspath(__file__))
PACK = ext.find('lifecycle-definition', os.path.join(os.path.dirname(HERE), 'agent_verifier_lifecycle_definition'))
RECORDED = {'adoption': ['lifecycle-adoption.yaml']}
ALONE, WITH_RECORD = (compile_plan(all_(*ext.checks_of(PACK, given))) for given in ({}, RECORDED))
MODULE = sys.modules['agent_verifier_pack_at_lifecycle_definition']
read, read_once = MODULE.read, MODULE.read_once


def load(name):
    with open(os.path.join(HERE, 'data', name), encoding='utf-8') as f:
        return yaml.safe_load(f)


VERSIONS = {'2.0.0': (load('lifecycle.yaml'), load('lifecycle-adoption.yaml')), '3.0.0': (load('lifecycle-3.yaml'), load('lifecycle-adoption-3.yaml'))}


def dump(data):
    return yaml.dump(data, Dumper=getattr(yaml, 'CSafeDumper', yaml.SafeDumper))


def found(doc, record=None):
    parts = [Part('lifecycle.yaml', doc if isinstance(doc, str) else dump(doc))]
    if record is not None:
        parts.append(Part('lifecycle-adoption.yaml', dump(record)))
    plan = ALONE if record is None else WITH_RECORD
    report = plan(Input('change', tuple(parts), tree=frozenset(p.name for p in parts)))
    assert report.errors == []
    return [f.why for f in report.findings]


@pytest.fixture(params=VERSIONS)
def version(request):
    return request.param


@pytest.fixture
def doc(version):
    return copy.deepcopy(VERSIONS[version][0])


@pytest.fixture
def record(version):
    filled = copy.deepcopy(VERSIONS[version][1])
    filled["lifecycle"]["ref"] = "0123abc"
    filled["project"] = {"name": "Example", "human_operator": "A. Person"}
    filled["model_map"] = {tier: "some-model" for tier in filled["model_map"]}
    filled["automated_checks"] = {step: "make check" for step in filled["automated_checks"]}
    return filled


def steps_of(doc):
    return [s for phase in doc["lifecycle"] for group in [phase] + phase.get("sub_phases", []) for s in group.get("steps", [])]


def step(doc, step_id):
    return next(s for s in steps_of(doc) if s["id"] == step_id)


def permissions(doc, role):
    return doc["artifact_templates"]["autonomy_matrix"]["role_permissions"][role]


def failures(doc, name):
    return doc["escalation_and_retry_policy"]["failure_taxonomy"][name]


def put(target, key, value):
    target[key] = value


GO_ON = {"when": "gate_passed"}
CONTRADICTORY = [{"when": "x", "to": "2.3.1"}, {"when": "x", "to": "2.1.2"}, {**GO_ON, "gate": "failed", "to": "2.1.1"}, {**GO_ON, "to": "2.4.2"}]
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
    "3.2.1: runs_from names unknown step 2.9.9": lambda d: put(step(d, "3.2.1"), "runs_from", "2.9.9"),
    # Flow
    "2.2.2: has no transitions": lambda d: step(d, "2.2.2").pop("transitions"),
    "2.2.2: transition to unknown step 2.9.9": lambda d: put(step(d, "2.2.2")["transitions"][0], "to", "2.9.9"),
    "2.2.2: only a step with runs_until may move on": lambda d: put(step(d, "2.2.2")["transitions"][0], "gate", "any"),
    "2.2.2: a transition's gate can only be 'failed'": lambda d: put(step(d, "2.2.2")["transitions"][0], "gate", "maybe"),
    "profile full: unknown phases ['7']": lambda d: d["adoption"]["profiles"]["full"]["phases"].append("7"),
    "profile research: must include phases": lambda d: d["adoption"]["profiles"]["research"]["phases"].remove("4"),
    "profile full: step 2.2.3 can never be reached": lambda d: put(step(d, "2.2.2")["transitions"][0], "to", "2.3.1"),
    "profile development: step 2.4.2 can never lead to END": lambda d: step(d, "2.4.2")["transitions"].pop(),
    "profile full: step 2.4.1 can never lead to END": lambda d: step(d, "2.4.1")["transitions"].insert(0, {**GO_ON, "to": "2.3.1"}),
    "profile development: 2.1.2 needs hypothesis_registry.yaml": lambda d: step(d, "2.1.2")["inputs"].append("hypothesis_registry.yaml"),
    "profile full: 0.1 needs alignment_audit_report.md": lambda d: step(d, "0.1")["inputs"].append("alignment_audit_report.md"),
    "profile full: 2.2.2 needs execution_dag.yaml": lambda d: step(d, "2.2.2")["inputs"].append("execution_dag.yaml"),
    "2.4.1: a failed gate leads forward to 2.4.2": lambda d: step(d, "2.4.1")["transitions"].insert(0, {"gate": "failed", "when": "x", "to": "2.4.2"}),
    "3.1.2 can be reached without passing 2.4.1 (CR-03) ": lambda d: put(
        step(d, "3.2.2"), "transitions", [{**GO_ON, "to": "4.1"}, {"gate": "failed", "when": "x", "to": "3.1.2"}]),
    "2.1.1: a transition that needs a passed gate says that its gate is 'failed'": lambda d: put(step(d, "2.1.1"), "transitions", CONTRADICTORY),
    "3.2.1: a transition that needs a passed gate says that its gate is 'any'": lambda d: put(step(d, "3.2.1")["transitions"][0], "when", "gate_passed"),
    "profile full: 2.4.2 can be reached without passing 2.4.1 (CR-03) ": lambda d: put(step(d, "2.1.1"), "transitions", CONTRADICTORY),
    "2.2.2: has no transition for a passed gate": lambda d: put(step(d, "2.2.2"), "transitions", [{"gate": "failed", "when": "x", "to": "2.2.1"}]),
    # Core rules
    "profile development_and_operations: 3.1.1 can be reached without passing 2.4.1 (CR-03)": lambda d: put(
        step(d, "0.3")["transitions"][-1], "to", "3.1.1"),           # in the profile full, the step before it hides this one
    "profile full: 2.4.2 can be reached without passing 2.4.1 (CR-03)": lambda d: step(d, "2.4.1").update(
        runs_until="x", transitions=[{"gate": "any", "when": "x", "to": "2.4.2"}, *step(d, "2.4.1")["transitions"]]),
    "profile full: work can start without passing 0.3 (CR-02)": lambda d: step(d, "0.3").update(
        runs_until="x", transitions=[{"gate": "any", "when": "x", "to": "2.1.1"}, *step(d, "0.3")["transitions"]]),
    "profile research: work can start without passing 0.3 (CR-02)": lambda d: step(d, "0.2")["transitions"].insert(0, {"when": "x", "to": "RESUME"}),
    "it has no profile": lambda d: d["adoption"]["profiles"].clear(),
    "5.1: is in no profile": lambda d: put(step(d, "4.2"), "id", "5.1"),
    "core_rules leaves out ['CR-03']": lambda d: d["adoption"]["core_rules"].pop("CR-03"),
    "signed_files leaves out ['lifecycle-adoption.yaml'] (CR-02)": lambda d: d["flow_rules"]["signed_files"].remove("lifecycle-adoption.yaml"),
    "signed_files leaves out ['guardrail_policy.yaml'] (CR-02)": lambda d: d["flow_rules"]["signed_files"].remove("guardrail_policy.yaml"),
    "3.2.1: an incident must not wait": lambda d: step(d, "3.2.1")["transitions"][0].pop("gate"),
    "sign off the Phase 0 files (CR-02)": lambda d: put(step(d, "0.3"), "gate_decided_by", ["Human_Operator", "Verifier"]),
    "work can start without passing 0.3 (CR-02)": lambda d: put(step(d, "0.2")["transitions"][0], "to", "2.1.1"),
    "3.1.2 can be reached without passing 2.4.1 (CR-03)": lambda d: put(step(d, "3.2.2")["transitions"][0], "to", "3.1.2"),
    "3.1.1 can be reached without passing 2.4.1 (CR-03)": lambda d: put(step(d, "3.2.2")["transitions"][0], "to", "3.1.1"),
    "2.4.2 can be reached without passing 2.4.1 (CR-03)": lambda d: put(step(d, "2.1.1")["transitions"][0], "to", "2.4.2"),
    "roll back before anything else (CR-04)": lambda d: d["escalation_and_retry_policy"].pop("before_anything_else"),
    "after a Class D breach (CR-05)": lambda d: put(failures(d, "Class_D_Guardrail_Breach"), "resume_authorized_by", "Governance"),
    "after a Class D breach (CR-05) ": lambda d: put(failures(d, "Class_D_Guardrail_Breach"), "retryable", True),
    # Artifacts
    "input wish_list.yaml is neither produced": lambda d: step(d, "2.3.1")["inputs"].append("wish_list.yaml"),
    "external input spare is never used": lambda d: put(d["external_inputs"], "spare", {}),
    "tech_spec.yaml is both an external input and an output": lambda d: put(d["external_inputs"], "tech_spec.yaml", {}),
    "output maintenance_tickets.yaml is never used": lambda d: [
        s["optional_inputs"].remove("maintenance_tickets.yaml")
        for s in steps_of(d) if "maintenance_tickets.yaml" in s.get("optional_inputs", [])
    ],
    "tech_spec.yaml is in more than one directory": lambda d: d["artifact_layout"]["src/"]["holds"].append("tech_spec.yaml"),
    "tech_spec.yaml has no directory": lambda d: d["artifact_layout"]["design/"]["holds"].remove("tech_spec.yaml"),
    "artifact_layout holds spare.md": lambda d: d["artifact_layout"]["design/"]["holds"].append("spare.md"),
    "2.2.2: produces tech_spec.yaml, but its owner Builder": lambda d: step(d, "2.2.2")["outputs"].append("tech_spec.yaml"),
    "problem_statement.md has no template": lambda d: d["document_templates"].pop("problem_statement.md"),
    "template spare.md is for something no step produces": lambda d: put(d["document_templates"], "spare.md", {"owner": "Planner"}),
    "tech_spec.yaml: template owner Planner differs": lambda d: put(d["artifact_templates"]["tech_spec"], "owner", "Planner"),
    "template tech_spec has no cycle_id": lambda d: d["artifact_templates"]["tech_spec"].pop("cycle_id"),
    "template knowledge_archive_entry has no cycle_id": lambda d: d["artifact_templates"]["knowledge_archive_entry"]["entries"][0].pop("cycle_id"),
    "template gate_log has no cycle_id": lambda d: d["artifact_templates"]["gate_log"]["entries"][0].pop("cycle_id"),
    "sources.compliance_verified starts as true": lambda d: put(d["artifact_templates"]["raw_corpus_index"]["sources"][0], "compliance_verified", True),
    # Permissions
    "role_permissions covers": lambda d: put(d["roles"], "Auditor", {}),
    "src/ should be writable by ['Builder'], not ['Builder', 'Verifier']": lambda d: permissions(d, "Verifier")["write_paths"].append("src/"),
    "audit_logs/ should be writable by []": lambda d: permissions(d, "Planner")["write_paths"].append("audit_logs/"),
    "Verifier may add to src/, which Builder owns": lambda d: permissions(d, "Verifier")["append_paths"].append("src/"),
    "allowed_tools of Governance is not a list": lambda d: put(permissions(d, "Governance"), "allowed_tools", "publish_release"),
    "needs_gate_log_approval of Builder is not a list": lambda d: put(permissions(d, "Builder"), "needs_gate_log_approval", "deploy_production"),
    "Verifier may write to elsewhere/": lambda d: permissions(d, "Verifier")["append_paths"].append("elsewhere/"),
    "Verifier decides gates but cannot record them": lambda d: permissions(d, "Verifier")["append_paths"].clear(),
    "Planner decides gates but cannot record them": lambda d: permissions(d, "Planner")["allowed_tools"].remove("sign_gate"),
    "Builder decides no gate but could record one": lambda d: permissions(d, "Builder")["allowed_tools"].append("sign_gate"),
    "Builder may use retire_service without an approval": lambda d: permissions(d, "Builder")["needs_gate_log_approval"].remove("retire_service"),
    "2.2.1: Builder decides the gate but is not": lambda d: put(step(d, "2.2.1"), "gate_decided_by", ["Builder"]),
    "add up to 1.050, more than 1": lambda d: put(d["artifact_templates"]["autonomy_matrix"]["global_budget"], "contingency_reserve", 0.15),
    "the contingency reserve must be a number from 0 to 1": lambda d: put(
        d["artifact_templates"]["autonomy_matrix"]["global_budget"], "contingency_reserve", float("nan")),
    "the budget share of Builder must be a number from 0 to 1": lambda d: put(permissions(d, "Builder"), "budget_share", -0.1),
    "the budget share of Planner must be a number from 0 to 1": lambda d: put(permissions(d, "Planner"), "budget_share", 1.1),
    "the budget share of Verifier must be a number from 0 to 1": lambda d: put(permissions(d, "Verifier"), "budget_share", "0.1"),
    "more than 1": lambda d: put(permissions(d, "Builder"), "budget_share", 0.5),
    # Policy and references
    "Class B routing has no route for step 3.1.1": lambda d: failures(d, "Class_B_Gate_Failure")["recovery_ladder"]["tier_3_exhausted"]["routing"].pop("3.1.1"),
    "Class C routing_on_cutoff has no route for step 4.2": lambda d: put(failures(d, "Class_C_Budget_Overrun")["routing_on_cutoff"], "4.2", ""),
    "Class C routing_on_cutoff has a route for 9": lambda d: put(failures(d, "Class_C_Budget_Overrun")["routing_on_cutoff"], "9", "x"),
    "one backoff time per retry": lambda d: put(failures(d, "Class_A_Transient"), "max_retries", 5),
    "template mentions step 2.7.1, which does not exist": lambda d: put(d["system_prompts"]["Builder"], "template", "Go to 2.7.1."),
    "exit_gate mentions step 2.8.1, which does not exist": lambda d: put(step(d, "2.2.2"), "exit_gate", "As in 2.8.1"),
    "escalation_and_retry_policy.attempt_counting mentions step 2.9.1": lambda d: put(d["escalation_and_retry_policy"], "attempt_counting", "2.9.1"),
    "role Builder has no system prompt": lambda d: d["system_prompts"].pop("Builder"),
}


@pytest.mark.parametrize("expected", LIFECYCLE_FAULTS)
def test_lifecycle_fault_is_named(doc, expected):
    LIFECYCLE_FAULTS[expected](doc)
    problems = found(doc)
    assert any(expected.strip() in problem for problem in problems), problems


def isolation(doc):
    return step(doc, "2.3.2")["isolation"]


def protected(doc):
    return doc["artifact_templates"]["qa_policy"]["protected_paths"]


MERGE_FAULTS = {
    "core_rules leaves out ['CR-10']": lambda d: d["adoption"]["core_rules"].pop("CR-10"),
    "core_rules leaves out ['CR-09', 'CR-10', 'CR-11']": lambda d: [d["adoption"]["core_rules"].pop(f"CR-{n}") for n in ("09", "10", "11")],
    "profile full: 2.3.3 can be reached without passing 2.3.2 (CR-10)": lambda d: put(step(d, "2.3.1")["transitions"][-1], "to", "2.3.3"),
    "profile full: 2.4.1 can be reached without passing 2.3.3 (CR-09)": lambda d: put(step(d, "2.3.2")["transitions"][-1], "to", "2.3.4"),
    "profile development: 2.3.3 can be reached without passing 2.3.2 (CR-10)": lambda d: step(d, "0.3")["transitions"].insert(-1, {"when": "x", "to": "2.3.3"}),
    "profile development: 2.4.1 can be reached without passing 2.3.3 (CR-09)": lambda d: step(d, "0.3")["transitions"].insert(-1, {"when": "x", "to": "2.4.1"}),
    "2.3.2: only deterministic checks may allow a merge (CR-09)": lambda d: put(step(d, "2.3.2"), "gate_decided_by", ["Planner"]),
    "2.3.3: only deterministic checks may allow a merge (CR-09)": lambda d: step(d, "2.3.3")["gate_decided_by"].append("Governance"),
    "qa_policy must protect governance/ and .github/ (CR-09)": lambda d: d["artifact_templates"].pop("qa_policy"),
    "qa_policy must protect governance/ and .github/": lambda d: protected(d).remove(".github/"),
    "qa_policy must protect governance/": lambda d: protected(d).remove("/governance/*"),
    "qa_policy must protect": lambda d: put(d["artifact_templates"]["qa_policy"], "protected_paths", None),
    "qa_policy lifts the protection of /governance/qa_policy.yaml (CR-09)": lambda d: protected(d).append("!/governance/qa_policy.yaml"),
    "2.3.2: the review must be isolated and not led by the author's role (CR-10)": lambda d: put(step(d, "2.3.2")["roles"], "lead", "Builder"),
    "2.3.2: the review must be isolated and not led by the author's role": lambda d: step(d, "2.3.2").pop("isolation"),
    "2.3.2: the review must be isolated and not led": lambda d: isolation(d).pop("never_sees"),
    "2.3.2: the review must be isolated": lambda d: put(isolation(d), "sees", []),
    "2.3.2: the review must be": lambda d: put(isolation(d), "never_sees", "nothing"),
    "system_prompts has no Independent_Review for 2.3.2 (CR-10)": lambda d: d["system_prompts"].pop("Independent_Review"),
    "Class E does not say when a commit is settled and how main is restored (CR-11)": lambda d: failures(d, "Class_E_Broken_Main").pop("settled"),
    "Class E does not say when a commit is settled and how main is restored": lambda d: put(failures(d, "Class_E_Broken_Main"), "restore", ""),
    "Class E does not say when a commit is settled": lambda d: d["escalation_and_retry_policy"]["failure_taxonomy"].pop("Class_E_Broken_Main"),
}


@pytest.mark.parametrize("version", ["3.0.0"], indirect=True)
@pytest.mark.parametrize("expected", MERGE_FAULTS)
def test_a_fault_in_the_rules_on_merging_is_named(doc, expected):
    MERGE_FAULTS[expected](doc)
    problems = found(doc)
    assert any(expected in problem for problem in problems), problems


@pytest.mark.parametrize("version", ["3.0.0"], indirect=True)
@pytest.mark.parametrize("kept", ["CR-11", "isolation", "qa_policy", "Independent_Review", "Class_E_Broken_Main", None])
def test_a_life_cycle_with_a_part_of_the_rules_on_merging_needs_them_all(doc, kept):
    parts = {"isolation": step(doc, "2.3.2"), "qa_policy": doc["artifact_templates"], "Independent_Review": doc["system_prompts"],
             "Class_E_Broken_Main": doc["escalation_and_retry_policy"]["failure_taxonomy"],
             **dict.fromkeys(("CR-09", "CR-10", "CR-11"), doc["adoption"]["core_rules"])}
    for name, section in parts.items():
        if name != kept:
            section.pop(name)
    assert any("core_rules leaves out ['CR-09', 'CR-10'" in problem for problem in found(doc)) == bool(kept)


@pytest.mark.parametrize("version", ["3.0.0"], indirect=True)
def test_no_more_than_the_policy_and_the_workflows_has_to_be_protected(doc):
    protected(doc)[:] = ["/governance/*", ".github/"]
    assert found(doc) == []


@pytest.mark.parametrize("rules, named", [(["CR-12"], "CR-12"), (["CR-12", "CR-13"], "CR-12 and 1 more")])
def test_a_core_rule_that_the_pack_does_not_know_is_not_passed_over(doc, rules, named):
    doc["adoption"]["core_rules"].update(dict.fromkeys(rules, ""))
    broken = copy.deepcopy(doc)
    broken["adoption"]["core_rules"].pop("CR-03")
    for given, findings in ((doc, []), (broken, ["core_rules leaves out ['CR-03']"])):
        report = ALONE(Input("change", (Part("lifecycle.yaml", dump(given)),), tree=frozenset(["lifecycle.yaml"])))
        assert [f.why for f in report.findings] == findings
        assert report.errors == [("lifecycle-definition.core-rules", "LookupError: lifecycle.yaml has the core rule %s, "
                                                                     "which this version of the pack does not know" % named)]


CHANGE = {"target": "1.2.1", "change": "Compare 5", "reason": "Crowded field"}
RECORD_FAULTS = {
    "is for version 1.0.0": lambda r: put(r["lifecycle"], "version", "1.0.0"),
    "unknown key tailorings": lambda r: put(r, "tailorings", []),
    "project.name is empty": lambda r: put(r["project"], "name", ""),
    "project.human_operator is empty": lambda r: put(r["project"], "human_operator", ""),
    "human_operator must name a person": lambda r: put(r["project"], "human_operator", "governance"),
    "profile '['full']' is not one of": lambda r: put(r, "profile", ["full"]),
    "model_map has no model for 'Fast / Flash'": lambda r: r["model_map"].pop("Fast / Flash"),
    "automated_checks has no command for step 2.3.1": lambda r: put(r["automated_checks"], "2.3.1", ""),
    "automated_checks has no command for step 2.2.1": lambda r: put(r["automated_checks"], "2.2.1", " true "),
    "automated_checks has no command for step 2.2.2": lambda r: put(r["automated_checks"], "2.2.2", True),
    "automated_checks has no command for step 2.3.3": lambda r: put(r["automated_checks"], "2.3.3", "/bin/true"),
    "automated_checks has no command for step 2.3.2": lambda r: put(r["automated_checks"], "2.3.2", "# later"),
    "layout_overrides cannot rename lib/": lambda r: put(r, "layout_overrides", {"lib/": "x/"}),
    "layout_overrides cannot rename ./*": lambda r: put(r, "layout_overrides", {"./*": "x/"}),
    "audit_logs/ inside governance/": lambda r: put(r, "layout_overrides", {"audit_logs/": "governance/audit/"}),
    "src/ at ., which is not a directory": lambda r: put(r, "layout_overrides", {"src/": "./"}),
    "src/ at ../x, which is not a directory": lambda r: put(r, "layout_overrides", {"src/": "../x"}),
    "src/ at *, which is not a directory": lambda r: put(r, "layout_overrides", {"src/": "./*"}),
    "tests/acceptance/ inside tests/unit/": lambda r: put(r, "layout_overrides", {"tests/unit/": "tests"}),
    "src/ inside governance/": lambda r: put(r, "layout_overrides", {"src/": "governance/code/"}),
    "src/ inside verification/": lambda r: put(r, "layout_overrides", {"src/": "verification"}),
    "tailoring entry 1 has no target": lambda r: put(r, "tailoring", [{**CHANGE, "target": ""}]),
    "tailoring entry 1 has no change": lambda r: put(r, "tailoring", [{**CHANGE, "change": ""}]),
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


def test_without_a_known_profile_no_command_is_asked_for(doc, record):
    record.update(profile="Full", automated_checks={})
    assert found(doc, record) == [f"profile 'Full' is not one of {sorted(doc['adoption']['profiles'])}"]


def test_nothing_may_be_held_in_reserve(doc):
    doc["artifact_templates"]["autonomy_matrix"]["global_budget"]["contingency_reserve"] = 0
    assert found(doc) == []


def test_a_role_may_add_to_its_own_folder(doc):
    permissions(doc, "Builder")["append_paths"].append("src/")
    assert found(doc) == []


def test_a_folder_that_says_it_is_not_append_only_is_like_one_that_says_nothing(doc, record):
    doc["artifact_layout"]["governance/"]["append_only"] = False
    assert found(doc, record) == []
    record["layout_overrides"] = {"audit_logs/": "governance/audit/"}
    assert found(doc, record) == ["layout_overrides puts audit_logs/ inside governance/, which Governance owns"]


def test_ordinary_numbers_are_not_step_references(doc):
    step(doc, "2.3.1")["exit_gate"] += " Responds within 1.5 seconds on Python 3.10.2, API 1.0.0, section 7.1.2 and v2.7.1."
    assert found(doc) == []


def test_the_checks_of_phases_left_out_are_not_needed_but_for_a_merge(doc, record, version):
    commands, record["automated_checks"], record["profile"] = record["automated_checks"], {}, "research"
    needed = ("2.3.2", "2.3.3") if version == "3.0.0" else ()
    assert found(doc, record) == [f"automated_checks has no command for step {s}" for s in needed]
    record["automated_checks"] = {s: commands[s] for s in needed}
    assert found(doc, record) == []


@pytest.mark.parametrize("change", [
    {"layout_overrides": {"design/": "app/", "src/": "app/"}},      # one owner may merge its own folders
    {"layout_overrides": {"src/": "verification-src/"}},            # a similar name is not inside a folder
    {"tailoring": [CHANGE]},
])
def test_what_a_project_may_change(doc, record, change):
    assert found(doc, {**record, **change}) == []


@pytest.mark.parametrize("ref", ["{}", "v{}", "0123ABC", "a" * 40])
def test_fixed_refs_are_accepted(doc, record, version, ref):
    record["lifecycle"]["ref"] = ref.format(version)
    assert found(doc, record) == []


@pytest.mark.parametrize("ref", ["main", "v1.0.0", "0123abc-dirty", "abc", "", None])
def test_other_refs_are_refused(doc, record, ref):
    record["lifecycle"]["ref"] = ref
    assert any("lifecycle.ref must be the commit" in x for x in found(doc, record))


def test_a_step_may_have_only_unconditional_exits(doc):
    for transition in step(doc, "3.2.1")["transitions"]:
        transition["gate"] = "any"
    assert not any("no transition for a passed gate" in x for x in found(doc))


@pytest.mark.parametrize("text", ["", "a: 1\na: 2\n", "a: [", "version: 1.0.0\n", "a: 1\n? [a, b]\n: 1\n",
                                  "a: !!python/object/apply:os.getcwd []\n"])
def test_a_file_that_cannot_be_read_is_a_finding(text):
    assert found(text)


def test_what_the_checks_share_is_read_once_and_left_alone(doc, record):
    texts = [dump(doc), dump(record)]
    read_once.cache_clear()
    found(texts[0], record)
    kept = [read(x) for x in texts]
    assert read_once.cache_info().misses == 2 and kept == [doc, record]


def test_a_file_that_cannot_be_read_is_tried_once():
    read_once.cache_clear()
    assert len(found('a: [')) == 7 and read_once.cache_info().misses == 1


def bomb(levels):
    """A few lines whose aliases stand for nine times as much on each level."""
    return 'x0: &x0 [a, b]\n' + ''.join('x%d: &x%d [%s]\n' % (n, n, ', '.join(['*x%d' % (n - 1)] * 9)) for n in range(1, levels))


def chain(levels, times):
    """A few short lines, each of which nests the one before it so many levels deeper. The last is a name in a mapping."""
    return 'x0: &x0 [a]\n' + ''.join('x%d: &x%d %s*x%d%s\n' % (n, n, '[' * levels, n - 1, ']' * levels) for n in range(1, times)) \
        + '? *x%d\n: 0\n' % (times - 1)


@pytest.mark.parametrize('text', [
    '[' * 40_000, '- ' * 40_000, '? ' * 40_000, '{a: ' * 40_000, 'a: &a [*a]\n', 'a: *b\n', bomb(9), bomb(40),
    'a: &a x\nb: &a [*a]\n', chain(48, 25), chain(49, 2), bomb(6) + 'x: [%s]\n' % ', '.join(['*x5'] * 9), 'a: &a %s\nb: [%s]\n' % ('x' * 30_000, ', '.join(['*a'] * 20)),
    ('[' + 'a,' * 120_000) * 16], ids=range(14))
def test_a_hostile_file_is_a_finding_and_takes_no_long_time(text):
    start = time.perf_counter()                 # one that is nested so deep crashes Python in PyYAML's own parser, or is refused there
    assert all('nested' in why or 'nesting' in why or 'alias' in why for why in found(text)) and found(text)
    assert time.perf_counter() - start < 1


ONES = ':1' * 100_000                           # 1:1:1 is a number in base 60


@pytest.mark.parametrize('text', [
    'a: 1' + ONES, 'a: 1%s.5' % ONES, 'a: !!int "1%s"' % ONES, 'a: !!int {? !!str x : 1, = : "1%s"}' % ONES,
    'a: 1%s\nb: {c: 1, c: 1}\n' % ONES,
    'a: {%s}\n' % ', '.join('%d: 0' % (n * (2 ** 61 - 1)) for n in range(1, 9_000)),        # Python gives them all one hash
    'a: {%s}\n' % ', '.join('n%d: 0' % n for n in range(20_000)), 'k' * 201 + ': 0\n'], ids=range(8))
def test_what_python_reads_slowly_is_refused(text):
    start = time.perf_counter()
    assert all(' has more than ' in why for why in found(text)) and found(text)
    assert time.perf_counter() - start < 1


@pytest.mark.parametrize('fits, does_not', [
    ('[' * 50 + ']' * 50, '[' * 51 + ']' * 51), ('[&a [[b]], %s*a%s]' % ('[' * 47, ']' * 47), '[&a [[b]], %s*a%s]' % ('[' * 48, ']' * 48)), ('x' * 249_999, 'x' * 250_000), ('1' * 20, '1' * 21), ('0.' + '1' * 18, '0.' + '1' * 19),
    ('k' * 200 + ': 0', 'k' * 201 + ': 0'), *[('\n'.join('n%d: 0' % n for n in range(500)), '\n'.join('n%d: 0' % n for n in range(501)))]], ids=range(7))
def test_the_limits_of_a_text(fits, does_not):
    assert read(fits) is not None
    with pytest.raises(ValueError, match='more than|longer than'):
        read(does_not)


@pytest.mark.parametrize('text', ['a: 2001-01-01 00:00:00 +99:00\n', 'a: 2001-13-01\n', 'a: !!int ""\n', 'a: !!timestamp x\n', 'a: !!map x\n'])
def test_what_pyyaml_trips_over_is_a_finding(text):
    assert found(text) and all('not laid out as expected (ValueError' in why for why in found(text))


@pytest.mark.parametrize('text', [
    '%%TAG !e! tag:%s\n---\n%s' % ('a' * 150_000, '- !e!a\n' * 21_000), ''.join('%%TAG !e%d! a\n' % n for n in range(200_000)) + '--- a\n',
    '# a\r%TAG !e! a\r--- a\r', '# a\u2028%TAG !e! a\n--- a\n', '\ufeff%TAG !e! a\n--- a\n'], ids=range(5))
def test_a_tag_directive_is_refused_before_it_is_read(text):
    start = time.perf_counter()
    assert all('it has a %TAG directive' in why for why in found(text)) and found(text)
    assert time.perf_counter() - start < 1


def test_the_signs_of_a_tag_count():
    for text in ('!<%s> a' % ('t' * 250_000), '!<%s> [a]' % ('t' * 250_000)):
        assert all('longer than 250000 signs' in why for why in found(text))


def test_what_was_found_before_the_layout_breaks_is_kept(doc):
    step(doc, "0.1").pop("exit_gate")
    step(doc, "4.2").pop("estimates")
    problems = found(doc)
    assert problems == ["0.1: has no exit gate", "not laid out as expected (KeyError: 'estimates')"]


def test_a_long_problem_is_cut_short(doc):
    step(doc, "2.2.2")["transitions"].append({"gate": "failed", "when": "x", "to": "9" * 1_000})
    assert "2.2.2: transition to unknown step " + "9" * 466 + "..." in found(doc)


def test_a_mapping_that_takes_in_another_is_refused():
    assert all('takes in another with <<' in why for why in found('a: &a {b: 1}\nc: {<<: *a}\n'))


def test_a_second_document_is_refused_at_once():
    start = time.perf_counter()
    problems = found('---\n' * 1_000_000)
    assert problems and all('it holds more than one document' in why for why in problems)
    assert time.perf_counter() - start < 1


def grow(doc, steps, transitions, profiles):
    """The life cycle with a chain of more steps before its last one, up to so many of each. It stays consistent."""
    last = step(doc, '4.2')
    group = next(g for phase in doc['lifecycle'] for g in [phase] + phase.get('sub_phases', []) if last in g.get('steps', []))
    group['steps'].remove(last)
    added = [{**last, 'id': '4.1.%d' % n, 'inputs': [], 'optional_inputs': [], 'outputs': [], 'optional_outputs': []}
             for n in range(steps - len(steps_of(doc)) - 1)]
    for this, following in zip(added, [*added[1:], last]):
        this['transitions'] = [{'when': 'gate_passed', 'to': following['id']}]
    for transition in (t for s in steps_of(doc) for t in s['transitions'] if t['to'] == '4.2'):
        transition['to'] = added[0]['id']
    group['steps'] += [*added, last]
    more = transitions - sum(len(s['transitions']) for s in steps_of(doc))
    added[0]['transitions'][:0] = [{'when': 'x', 'gate': 'failed', 'to': '4.1'}] * more
    known = doc['adoption']['profiles']
    known.update({'more-%d' % n: known['full'] for n in range(profiles - len(known))})
    return doc


def test_the_largest_life_cycle_takes_no_long_time(doc):
    text = dump(grow(doc, 200, 1_000, 20))
    start = time.perf_counter()
    assert found(text) == []
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize('size, why', [
    ((201, 1_000, 20), 'more than 200 steps'), ((200, 1_001, 20), 'more than 1000 transitions'), ((200, 1_000, 21), 'no profile, or more than 20 profiles')])
def test_a_larger_life_cycle_is_refused(doc, size, why):
    assert any('it has ' + why in x for x in found(grow(doc, *size)))


def test_a_long_list_of_problems_is_cut_short(doc):
    doc['external_inputs'].update({'spare-%d' % n: {} for n in range(100)})
    assert len(found(doc)) == 100
    doc['external_inputs'].update({'spare-%d' % n: {} for n in range(300)})
    problems = found(doc)
    assert len(problems) == 101 and problems[-1] == 'there are more problems than these 100'


def test_aliases_are_read_like_what_they_stand_for(doc):
    text = dump(doc) + 'more: &more [a, b]\nagain: [*more, *more]\n' + bomb(5)
    assert found(text) == []


def test_a_run_without_a_life_cycle_could_not_check(doc):
    other = Input("change", (Part("menu.md", "Soup"),), tree=frozenset(["menu.md"]), unread=("photo.png",))
    report = ALONE(other)
    assert report.outcome() == "unchecked" and len(report.errors) == 7 and report.findings == []
    assert ALONE(Input("change", (Part("lifecycle.yaml", dump(doc)),), unread=("photo.png",))).outcome() == "pass"


@pytest.mark.parametrize("name", [None, "lifecycle-adoption.yaml", "governance/lifecycle-adoption.yaml"])
def test_a_run_without_the_record_could_not_check_it(doc, record, name):
    parts = [Part("lifecycle.yaml", dump(doc))]
    if name:                                            # deleted, which leaves no text and no place in the tree, or in another folder
        parts.append(Part(name, dump(record) if "/" in name else ""))
    given = Input("change", tuple(parts), tree=frozenset(p.name for p in parts if p.text))
    report = WITH_RECORD(given)
    assert report.outcome() == "unchecked" and [x for x, _ in report.errors] == ["lifecycle-definition.adoption"]
    assert ALONE(given).outcome() == "pass"


def test_a_file_that_is_named_and_not_there_is_never_passed_over(doc, record):
    def run(names, **settings):
        parts = tuple(Part(x, dump(record if "adoption" in x else doc)) for x in names)
        report = compile_plan(all_(*ext.checks_of(PACK, settings)))(Input("change", parts, tree=frozenset(names), unread=("linked.yaml",)))
        return report.outcome(), {name for name, _ in report.errors}, {f.where for f in report.findings}
    every, record_alone = {"lifecycle-definition." + x for x in MODULE.GROUPS}, {"lifecycle-definition.adoption"}
    assert run(["lifecycle.yaml"], files=["lifecycle.yaml", "support/lifecycle.yaml"]) == ("unchecked", every, set())
    assert run(["lifecycle.yaml", "a/adoption.yaml"], adoption=["a/adoption.yaml", "b/adoption.yaml"]) == ("unchecked", record_alone, set())
    assert run(["lifecycle.yaml", "a/adoption.yaml"], files=["lifecycle.yaml", "old.yaml"], adoption=["a/adoption.yaml"]) == (
        "unchecked", every | record_alone, set())
    assert run(["lifecycle.yaml"], files=["lifecycle.yaml", "linked.yaml"]) == ("fail", set(), {"linked.yaml"})
    assert run(["lifecycle.yaml", "a/adoption.yaml"], files=["lifecycle.yaml", "linked.yaml"], adoption=["a/adoption.yaml"]) == (
        "fail", set(), {"linked.yaml", "a/adoption.yaml"})


def test_a_record_is_held_against_one_life_cycle(doc, record):
    parts = [Part(name, dump(doc)) for name in ("a/lifecycle.yaml", "b/lifecycle.yaml")] + [Part("lifecycle-adoption.yaml", dump(record))]
    report = compile_plan(all_(*ext.checks_of(PACK, {"files": ["*/lifecycle.yaml"], **RECORDED})))(Input("change", tuple(parts)))
    assert [f.why for f in report.findings] == ["there must be one life cycle to hold the record against, and one that can be read: here are 2, and 0 that cannot be read"]
    assert len(ext.checks_of(PACK, RECORDED)) == 8 and len(ext.checks_of(PACK)) == 7


def test_a_badly_laid_out_record_is_a_finding(doc, record):
    record["tailoring"] = ["skip it"]
    assert any("not laid out as expected" in x for x in found(doc, record))


@pytest.mark.parametrize("kind", ["role", "kind of taking part", "role without a prompt"])
def test_the_problems_that_are_named_are_the_first_in_the_file(doc, kind):
    """The order of a set differs from one run to the next. With it, another 100 of many problems were named each time."""
    names, step = [f"baker_{n}" for n in range(100, 250)], doc["lifecycle"][0]["steps"][0]
    if kind == "role":
        step["roles"]["consulted"] = names
    elif kind == "kind of taking part":
        step["roles"].update(dict.fromkeys(names, "Planner"))
    else:
        doc["roles"].update(dict.fromkeys(names, {}))
    problems = " ".join(found(doc))
    assert "there are more problems" in problems and [name for name in names if name in problems][-1] < "baker_200"
