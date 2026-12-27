"""The planted faults of the script this pack was ported from, on the life cycle that it guards.

`data/` holds the structure of agentic-lifecycle's lifecycle.yaml and its adoption template, version 2.0.0 at a07e4d3,
version 3.0.0 at ca3f4dd and version 4.0.0 at cefe22d: the ids, names and numbers that the checks read. Every sentence is
taken out, but for the names in it of rules that version 4 looks for. Each case breaks one thing, and expects the finding to
name it. Every test that takes `doc` runs with all versions."""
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


VERSIONS = {version: (load(f'lifecycle{end}.yaml'), load(f'lifecycle-adoption{end}.yaml'))
            for version, end in (('2.0.0', ''), ('3.0.0', '-3'), ('4.0.0', '-4'))}


def dump(data):
    return yaml.dump(data, Dumper=getattr(yaml, 'CSafeDumper', yaml.SafeDumper), sort_keys=False)      # the levels of the rubric have an order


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
    filled["model_map"] = {tier: {"model": "some-model", "effort": "low"} if version == "4.0.0" else "some-model" for tier in filled["model_map"]}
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
    "profile full: step 2.2.2 can never be reached": lambda d: put(step(d, "2.2.1")["transitions"][-1], "to", "2.2.3"),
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


@pytest.mark.parametrize("section", ["roles", "escalation_and_retry_policy", "flow_rules", "adoption", "system_prompts"])
def test_each_section_with_text_is_looked_through_for_steps(doc, section):
    doc[section]["spare"] = {"template": "{{shared_runtime_header}} At 2.9.9."}
    assert any(x.startswith(f"{section}.spare.template mentions step 2.9.9") for x in found(doc))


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
}
BROKEN_MAIN_FAULTS = {
    "Class E does not say when a commit is settled and how main is restored (CR-11)": lambda d: failures(d, "Class_E_Broken_Main").pop("settled"),
    "Class E does not say when a commit is settled and how main is restored": lambda d: put(failures(d, "Class_E_Broken_Main"), "restore", ""),
    "Class E does not say when a commit is settled": lambda d: d["escalation_and_retry_policy"]["failure_taxonomy"].pop("Class_E_Broken_Main"),
}


@pytest.mark.parametrize("version, expected", [
    *[(version, expected) for version in ("3.0.0", "4.0.0") for expected in MERGE_FAULTS],
    *[("3.0.0", expected) for expected in BROKEN_MAIN_FAULTS]], indirect=["version"])
def test_a_fault_in_the_rules_on_merging_is_named(doc, expected):
    {**MERGE_FAULTS, **BROKEN_MAIN_FAULTS}[expected](doc)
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


@pytest.mark.parametrize("rules, named", [(["CR-13"], "CR-13"), (["CR-13", "CR-14"], "CR-13 and 1 more")])
def test_a_core_rule_that_the_pack_does_not_know_is_not_passed_over(doc, rules, named):
    doc["adoption"]["core_rules"].update(dict.fromkeys(rules, ""))
    broken = copy.deepcopy(doc)
    broken["adoption"]["core_rules"].pop("CR-03")
    for given, findings in ((doc, []), (broken, ["core_rules leaves out ['CR-03']"])):
        report = ALONE(Input("change", (Part("lifecycle.yaml", dump(given)),), tree=frozenset(["lifecycle.yaml"])))
        assert [f.why for f in report.findings] == findings
        assert report.errors == [("lifecycle-definition.core-rules", "LookupError: lifecycle.yaml has the core rule %s, "
                                                                     "which this version of the pack does not know" % named)]


def test_the_name_of_an_unknown_core_rule_is_cut_short(doc):
    doc["adoption"]["core_rules"] = [*doc["adoption"]["core_rules"], "CR-13 " + "x" * 5_000]
    (_, error), = ALONE(Input("change", (Part("lifecycle.yaml", dump(doc)),), tree=frozenset(["lifecycle.yaml"]))).errors
    assert "has the core rule CR-13 xxx" in error and len(error) < 400


only_version_4 = pytest.mark.parametrize("version", ["4.0.0"], indirect=True)
NEWEST = VERSIONS["4.0.0"][0]
QA_POLICY = NEWEST["artifact_templates"]["qa_policy"]


def models(doc):
    return doc["routing_rubric"]["model_selection"]


def qa_policy(doc):
    return doc["artifact_templates"]["qa_policy"]


def going_public(doc):
    return doc["flow_rules"]["going_public"]


def rewrite(section, key, old, new, times=-1):
    assert old in section[key]
    section[key] = section[key].replace(old, new, times)


PRACTICE_FAULTS = {
    # Steps
    "deciders_at_least names the level HIGH, which is not a tier": lambda d: put(models(d), "deciders_at_least", "HIGH"),
    "leak_check.action names the level None, which is not a tier": lambda d: models(d)["leak_check"].pop("action"),
    "leak_check.comprehension names the level X, which is not a tier": lambda d: put(models(d)["leak_check"], "comprehension", "X"),
    "raised_by_task needs steps under by_comprehension and by_either_level, and nothing else": lambda d: models(d)["raised_by_task"].pop("by_either_level"),
    "raised_by_task needs steps under by_comprehension and by_either_level, and nothing": lambda d: models(d)["raised_by_task"]["by_comprehension"].clear(),
    "raised_by_task names unknown step 2.5": lambda d: models(d)["raised_by_task"]["by_either_level"].append("2.5"),
    "2.3.1: Builder takes part in more than one way": lambda d: put(step(d, "2.3.1")["roles"], "monitor", ["Builder"]),
    # Flow
    "2.2.3: nothing says what ends the way back to 2.1.3 (flow_rules.loops)": lambda d: put(step(d, "2.2.3")["transitions"][0], "when", "also if no attempts remain"),
    "3.2.2: nothing says what ends the way back to 2.3.1": lambda d: step(d, "3.2.2")["transitions"].insert(0, {"when": "attempts remain", "to": "2.3.1"}),
    "2.3.3: nothing says what ends the way back to 2.3.1": lambda d: put(step(d, "2.3.3")["transitions"][1], "ends_by", "attempts"),
    "2.4.2: nothing says what ends the way back to 2.4.1": lambda d: step(d, "2.4.2")["transitions"][0].pop("ends_by"),
    "2.3.3: nothing says what ends the way back to 2.3.3": lambda d: step(d, "2.3.3")["transitions"][0].pop("ends_by"),
    # Core rules
    "core_rules leaves out ['CR-12']": lambda d: d["adoption"]["core_rules"].pop("CR-12"),
    "qa_policy must protect the files that instruct agents (CR-09): it leaves out ['.codex/', 'GEMINI.md']": lambda d: [protected(d).remove(x) for x in ("GEMINI.md", ".codex/")],
    "qa_policy lifts the protection of .github/ (CR-09)": lambda d: protected(d).append("!.github/"),
    "2.3.3: the gate does not compare content_hashes (CR-03)": lambda d: put(step(d, "2.3.3"), "exit_gate", "It works."),
    "2.4.1: the gate does not compare content_hashes (CR-03)": lambda d: put(step(d, "2.4.1"), "exit_gate", "It works."),
    "2.3.1: has no way back to a wrong specification": lambda d: step(d, "2.3.1")["transitions"].pop(0),
    "2.3.1: has no way back to a wrong": lambda d: step(d, "2.3.1")["transitions"][0].pop("gate"),
    "going_public needs three different checks and ['already_out', 'covers', 'passed', 'private', 'programs'] (CR-12)": lambda d: going_public(d)["checks"].pop(),
    "going_public needs three different checks and": lambda d: put(going_public(d), "checks", ["Read it.", "Read it. ", "Read it again."]),
    "going_public needs three different checks": lambda d: put(going_public(d), "checks", "abc"),
    "going_public needs three different": lambda d: put(going_public(d)["checks"], 0, " "),
    "going_public needs three": lambda d: d["flow_rules"].pop("going_public"),
    "going_public needs": lambda d: going_public(d)["checks"].append("Read it."),
    "shared_runtime_header does not point to flow_rules.going_public (CR-12)": lambda d: rewrite(d["system_prompts"], "shared_runtime_header", "going_public", "covers"),
    "leaked_secret does not point to flow_rules.going_public (CR-12)": lambda d: put(failures(d, "Class_E_Broken_Main"), "leaked_secret", "Tell somebody."),
    "human_in_the_loop_triggers does not point to flow_rules.going_public (CR-12)": lambda d: put(
        d["escalation_and_retry_policy"], "human_in_the_loop_triggers", ["A Class D breach."]),
    "system_prompts.Builder leaves out the rules for every agent": lambda d: put(d["system_prompts"]["Builder"], "template", "Build it."),
    # Policy
    "Class C has no end for a repeated overrun": lambda d: failures(d, "Class_C_Budget_Overrun").pop("on_repeated_overrun"),
    # References
    "routing_rubric.model_selection.measuring mentions step 2.9.4": lambda d: put(models(d), "measuring", "At 2.9.4"),
    "improvement.progress.then mentions step 2.9.7": lambda d: put(d["improvement"]["progress"], "then", "As in 2.9.7."),
    "contexts.below mentions step 2.9.8": lambda d: put(d["contexts"], "below", "As in 2.9.8."),
    "branch_cleanup.others mentions step 2.9.7": lambda d: put(d["branch_cleanup"], "others", "At 2.9.7."),
    "backlog_policy.triage mentions step 2.9.9": lambda d: put(d["backlog_policy"], "triage", "At 2.9.9."),
    "review_standard.conduct mentions step 2.9.9": lambda d: put(d["review_standard"], "conduct", "At 2.9.9."),
    "small_change.effect mentions flow_rules.nothing, which does not exist": lambda d: put(d["adoption"], "small_change", {"effect": "See flow_rules.nothing."}),
    "flow_rules.may_be_null names alerts.value, which anomaly_alerts.yaml does not have": lambda d: put(
        d["flow_rules"]["may_be_null"], "anomaly_alerts.yaml", ["alerts.value"]),
    "flow_rules.optional_keys names entries.content_hashs, which gate_log.yaml": lambda d: put(d["flow_rules"]["optional_keys"], "gate_log.yaml", ["entries.content_hashs"]),
    "flow_rules.open_maps names a, which no.yaml does not have": lambda d: put(d["flow_rules"]["open_maps"], "no.yaml", ["a"]),
    # Practices
    "backlog_policy.close must have exactly ['done', 'duplicate', 'not_wanted', 'obsolete']": lambda d: put(d["backlog_policy"]["close"], "stale", "It is old."),
    "backlog_policy.close must have exactly": lambda d: d["backlog_policy"]["close"].pop("done"),
    "backlog_policy.close must have": lambda d: d["backlog_policy"].pop("close"),
    "backlog_policy.close.done is empty": lambda d: put(d["backlog_policy"]["close"], "done", ""),
    "4.2: the gate does not ask for backlog_policy.triage": lambda d: put(step(d, "4.2"), "exit_gate", "It is done."),
    "only the Planner closes and opens issues, so only it has update_issues": lambda d: permissions(d, "Builder")["allowed_tools"].append("update_issues"),
    "only the Planner closes and opens issues": lambda d: permissions(d, "Planner")["allowed_tools"].remove("update_issues"),
    "open_issues must not be trusted": lambda d: put(d["external_inputs"]["open_issues"], "trusted", True),
    "open_issues must not be": lambda d: d["external_inputs"]["open_issues"].pop("trusted"),
    "4.2: the gate does not ask for branch_cleanup.others": lambda d: put(step(d, "4.2"), "exit_gate", "It is done."),
    "review_report and review_standard.severity name different severities": lambda d: put(d["review_standard"]["severity"], "MINOR", "A small one."),
    "review_report and review_standard.severity name different": lambda d: d["review_standard"]["severity"].popitem(),
    "tech_spec and improvement.verification_methods name different methods": lambda d: d["improvement"]["verification_methods"].pop("shared_state"),
    "tech_spec and improvement.verification_methods name different": lambda d: d["artifact_templates"]["tech_spec"]["contracts"].clear(),
    # Prompts
    "the runtime's header must begin with the lines of contexts, in this order: stage, role, task, situation": lambda d: put(
        d["system_prompts"], "shared_runtime_header", "Hello.\n" + d["system_prompts"]["shared_runtime_header"]),
    "the runtime's header must begin with the lines of contexts": lambda d: put(d["contexts"]["task"], "line", "JOB"),
    "the runtime's header must look up permissions by role.role_id": lambda d: rewrite(d["system_prompts"], "shared_runtime_header", "role.role_id", "role.name", 1),
    "contexts.task does not say which values there are": lambda d: d["contexts"]["task"].pop("values"),
    "system_prompts.Planner has no EXECUTION PROTOCOL": lambda d: rewrite(d["system_prompts"]["Planner"], "template", "EXECUTION PROTOCOL", "PROTOCOL"),
}


@only_version_4
@pytest.mark.parametrize("expected", PRACTICE_FAULTS)
def test_a_fault_in_the_rules_since_version_4_is_named(doc, expected):
    PRACTICE_FAULTS[expected](doc)
    problems = found(doc)
    assert any(expected in problem for problem in problems), problems


@only_version_4
@pytest.mark.parametrize("section, start", [
    ("backlog_policy", "backlog_policy has no "), ("branch_cleanup", "branch_cleanup has no "), ("review_standard", "review_standard has no "),
    ("improvement", "improvement has no "), ("contexts", "contexts")])
def test_every_part_of_a_practice_is_needed(doc, section, start):
    whole = doc[section]
    for name in whole:
        for empty in ({}, {name: ""}, {name: None}):
            if not (section == "contexts" and empty and isinstance(whole[name], dict)):
                doc[section] = {**{x: whole[x] for x in whole if x != name}, **empty}
                wanted = f"{start}.{name} does" if isinstance(whole[name], dict) and section == "contexts" else \
                    "backlog_policy.close must have" if name == "close" else f"{start}{' has no ' if section == 'contexts' else ''}{name}"
                assert any(problem.startswith(wanted) for problem in found(doc)), (name, empty)


@only_version_4
@pytest.mark.parametrize("name", ["backlog_policy", "branch_cleanup", "review_standard", "improvement"])
def test_a_practice_that_is_missing_is_named_and_hides_nothing_in_the_others(doc, name):
    del doc[name]
    put(step(doc, "4.2"), "exit_gate", "It is done.")
    problems = found(doc)
    assert f"there is no {name}, which goes with the other rules since version 4" in problems
    asked = {"backlog_policy": "backlog_policy.triage", "branch_cleanup": "branch_cleanup.others", "review_standard": "review_standard.changes",
             "improvement": "improvement.retrospective"}
    assert {x for x in asked if f"4.2: the gate does not ask for {asked[x]}" in problems} == set(asked) - {name}
    assert not any("not laid out as expected" in x for x in problems)


@only_version_4
@pytest.mark.parametrize("kept", [*MODULE.practices.SECTIONS, "going_public", "CR-12", None])
def test_a_life_cycle_with_a_part_of_the_rules_since_version_4_needs_them_all(doc, kept):
    parts = {**dict.fromkeys(MODULE.practices.SECTIONS, doc), "going_public": doc["flow_rules"], "CR-12": doc["adoption"]["core_rules"]}
    for name, section in parts.items():
        if name != kept:
            section.pop(name)
    problems = found(doc)
    assert any("has no way back to a wrong specification" in x for x in problems) is False
    doc["routing_rubric"]["model_selection"]["deciders_at_least"] = "X"
    assert any("deciders_at_least names the level X" in x for x in found(doc)) == bool(kept)
    assert any("CR-12" in x for x in problems) == bool(kept)


@only_version_4
def test_the_rules_since_version_4_need_those_on_merging(doc):
    for section, name in ((step(doc, "2.3.2"), "isolation"), (doc["artifact_templates"], "qa_policy"), (doc["system_prompts"], "Independent_Review"),
                          (doc["escalation_and_retry_policy"]["failure_taxonomy"], "Class_E_Broken_Main"),
                          *((doc["adoption"]["core_rules"], f"CR-{n}") for n in ("09", "10", "11"))):
        del section[name]
    problems = found(doc)
    assert "core_rules leaves out ['CR-09', 'CR-10', 'CR-11']" in problems and "system_prompts has no Independent_Review for 2.3.2 (CR-10)" in problems


@only_version_4
@pytest.mark.parametrize("names, start", [
    (NEWEST["review_standard"]["areas"], "review_standard.areas has no "), (NEWEST["improvement"]["measures"], "improvement.measures has no "),
    (NEWEST["improvement"]["statements"], "improvement.statements has no "), (NEWEST["improvement"]["progress"], "improvement.progress has no "),
    (NEWEST["improvement"]["retrospective"], "improvement.retrospective has no "),
    (("everything_else", "counts_only_if"), "improvement.verification_methods has no ")])
def test_every_part_of_a_part_is_needed(doc, names, start):
    section, _, name = start.partition(" ")[0].partition(".")
    for part in names:
        kept = doc[section][name].pop(part)
        assert f"{start}{part}" in found(doc)
        doc[section][name][part] = kept


@only_version_4
def test_the_gates_ask_for_what_was_agreed(doc):
    asked = {("2.3.2", "every area of review_standard"), ("4.1", "review_standard.evaluation"), ("4.2", "review_standard.follow_up"), ("4.2", "review_standard.changes"),
             ("1.1.1", "improvement.progress.before"), ("1.2.3", "improvement.progress"), ("2.1.3", "improvement.verification_methods"), ("2.2.3", "improvement.alternatives"),
             ("2.2.3", "improvement.shared_work"), ("2.2.3", "improvement.statements"), ("2.2.3", "improvement.verification_methods"), ("2.3.5", "improvement.progress"),
             ("2.4.1", "improvement.verification_methods"), ("4.1", "improvement.measures"), ("4.2", "improvement.retrospective"), ("4.2", "backlog_policy.triage"),
             ("4.2", "branch_cleanup.others")}
    for step_id, rule in asked:
        gate = step(doc, step_id)["exit_gate"]
        rewrite(step(doc, step_id), "exit_gate", rule, "the usual")
        assert f"{step_id}: the gate does not ask for {rule}" in found(doc)
        step(doc, step_id)["exit_gate"] = gate
    for each in steps_of(doc):
        each["exit_gate"] = "It is done."
    assert {x for x in found(doc) if " the gate does not ask for " in x} == {f"{step_id}: the gate does not ask for {rule}" for step_id, rule in asked}


@only_version_4
def test_who_works_with_issues_is_given_them(doc):
    given = [s for s in steps_of(doc) if "open_issues" in s.get("optional_inputs", [])]
    needed = {"1.1.1", "2.1.1", "2.4.2", "3.2.1", "3.2.2", "4.2"}
    assert needed <= {s["id"] for s in given}
    for each in given:
        each["optional_inputs"].remove("open_issues")
    assert {x for x in found(doc) if "needs open_issues here" in x} == {f"{s}: backlog_policy needs open_issues here" for s in needed}


@only_version_4
def test_the_reviewer_is_given_the_policies_and_the_standard(doc):
    for policy in ("guardrail_policy.yaml", "qa_policy.yaml"):
        changed = copy.deepcopy(doc)
        step(changed, "2.3.2")["inputs"].remove(policy)
        assert found(changed) == ["2.3.2: the reviewer is not given guardrail_policy.yaml and qa_policy.yaml"]
    for name in ("conduct", "areas", "severity"):
        changed = copy.deepcopy(doc)
        rewrite(changed["system_prompts"]["Independent_Review"], "template", "{{review_standard.%s}}" % name, "as usual")
        assert found(changed) == [f"system_prompts.Independent_Review is not given review_standard.{name}"]


@only_version_4
@pytest.mark.parametrize("empty", [None, [], ""])
def test_every_part_of_the_rule_for_a_broken_main_is_needed(doc, empty):
    rules = {"triggers", "settled", "order", "confirm", "restore", "request_to_restore", "leaked_secret", "rework", "commit_without_merge_receipt",
             "requested_revert", "circuit_breaker"}
    failures(doc, "Class_E_Broken_Main").update(dict.fromkeys(rules, empty))
    assert {x for x in found(doc) if "Class_E_Broken_Main has no" in x} == {f"Class_E_Broken_Main has no {name} (CR-11)" for name in rules}
    del doc["escalation_and_retry_policy"]["failure_taxonomy"]["Class_E_Broken_Main"]
    problems = found(doc)
    assert "Class_E_Broken_Main has no settled (CR-11)" in problems and not any("Class E does not say" in x for x in problems)      # not twice


@only_version_4
@pytest.mark.parametrize("name", sorted(QA_POLICY.keys() - {"file", "owner", "cycle_id", "generated_paths"}))
def test_every_part_of_the_policy_on_merging_is_needed(doc, name):
    def problems(value):
        qa_policy(doc)[name] = value
        return [x for x in found(doc) if x.startswith("qa_policy")]
    whole = QA_POLICY[name]
    if name in ("checks", "test_audit", "change_size", "circuit_breaker"):
        for key in whole:
            for empty in ("", " ", None):
                assert problems({**whole, key: empty}) == [f"qa_policy.{name} must have {sorted(whole)} (CR-09)"]
    elif name == "protected_paths":
        for path in whole:
            assert bool(problems([x for x in whole if x != path])) == (not path.startswith("!"))
    elif name in ("needs_human_operator", "switched_off"):
        for value in (None, ["change_size", "removed_tests"], {"mutations": "x"}):
            assert problems(value) == ["qa_policy must start with needs_human_operator ['change_size', 'protected_paths', 'removed_tests'] "
                                       "and nothing in switched_off (CR-09)"]
    else:
        for empty in (None, [], ""):
            assert problems(empty) == [f"qa_policy.{name} is empty (CR-09)"]
    assert problems(whole) == []


@only_version_4
@pytest.mark.parametrize("key", ["covers", "passed", "private", "programs", "already_out", "checks"])
def test_every_part_of_the_rule_against_leaks_is_needed(doc, key):
    for empty in ("", None):
        going_public(doc)[key] = empty
        assert any("going_public needs" in x for x in found(doc))


@only_version_4
def test_the_verification_is_given_what_it_measures_against_and_a_way_back_for_each_fault(doc):
    for name in ("gate_log.yaml", "functional_reqs.yaml", "tech_spec.yaml", "architecture_blueprint.md"):
        changed = copy.deepcopy(doc)
        step(changed, "2.4.1")["inputs"].remove(name)
        assert "2.4.1: needs gate_log.yaml and what the release is measured against (CR-03)" in found(changed)
    for target in ("2.1.2", "2.1.3", "2.2.3", "2.3.1"):
        changed = copy.deepcopy(doc)
        step(changed, "2.4.1")["transitions"] = [t for t in step(changed, "2.4.1")["transitions"] if t["to"] != target]
        assert "2.4.1: needs a way back for each kind of fault (CR-03)" in found(changed)


@only_version_4
@pytest.mark.parametrize("name", ["flow_rules.reaching_mian", "flow_ruls.reaching_main", "Class_E_Broken_Mian.confirm", "reviw_standard.follow_up",
                                  "isolation.see", "Class_B_Gate_Failure.attempt_9", "backlog_policy.close.done.now", "qa_policy.checks.nothing"])
def test_a_name_that_leads_nowhere_is_found(doc, name):
    step(doc, "2.2.2")["exit_gate"] = f"It holds ({name}, again {name})."
    assert found(doc) == [f"lifecycle.sub_phases.steps.exit_gate mentions {name}, which does not exist"]


@only_version_4
@pytest.mark.parametrize("name", [
    "flow_rules.reaching_main", "isolation.sees", "Class_B_Gate_Failure.attempt_1", "Class_B_Gate_Failure.max_retries", "qa_policy.yaml", "qa_policy.checks.tests",
    "adoption.", "other.name", "see flow_rules.md", "flow_rules.yml", "lifecycle.ref", "qa_policy.json", "window.close", "role.role_id", "a/flow_rules.nothing"])
def test_a_name_that_leads_somewhere_is_accepted(doc, name):
    step(doc, "2.2.2")["exit_gate"] = f"It holds ({name})."
    assert found(doc) == []


@only_version_4
def test_each_name_is_looked_up_by_itself(doc):
    step(doc, "2.2.2")["exit_gate"] = "Neither other.start nor flow_ruls.nothing, but flow_ruls.start."
    assert found(doc) == ["lifecycle.sub_phases.steps.exit_gate mentions flow_ruls.start, which does not exist"]


@only_version_4
def test_many_names_that_resemble_sections_take_no_long_time(doc):
    doc.update({"a" * 30 + f"{n:03}": {"k": 1} for n in range(400)})
    doc["spare"] = " ".join("a" * 30 + f"b{n:04}.k" for n in range(5_000))
    start = time.perf_counter()
    assert "not laid out as expected (ValueError: it has too many names like flow_rules.start that begin with no section)" in found(doc)
    assert time.perf_counter() - start < 1


@only_version_4
@pytest.mark.parametrize("path, said", [
    ("artifact_templates.qa_policy", "qa_policy.checks must have"), ("artifact_templates.qa_policy.protected_paths", "it leaves out ['.agent/'"),
    ("artifact_templates.qa_policy.checks", "qa_policy.checks must have"), ("backlog_policy.close", "backlog_policy.close must have"),
    ("escalation_and_retry_policy.failure_taxonomy.Class_E_Broken_Main", "Class_E_Broken_Main has no order"),
    ("flow_rules.going_public", "going_public needs"), ("review_standard.areas", "review_standard.areas has no security"), ("contexts", "contexts.role does not say"),
    ("review_standard.severity", "name different severities"), ("improvement.verification_methods", "improvement has no verification_methods"),
    ("improvement.measures", "improvement has no measures")])
def test_a_part_that_is_missing_or_empty_is_named_and_stops_no_check(doc, path, said):
    *above, name = path.split(".")
    section = doc
    for part in above:
        section = section[part]
    for empty in ([None] if name not in ("qa_policy", "Class_E_Broken_Main", "contexts") else []) + ["gone"]:      # these are looked at as a whole elsewhere
        section.update({name: empty})
        if empty == "gone":
            del section[name]
        problems = found(doc)
        assert any(said in x for x in problems) and not any("not laid out" in x for x in problems), problems


@only_version_4
def test_an_empty_list_in_a_template_has_none_of_the_keys(doc):
    doc["artifact_templates"]["research_backlog"]["threads"] = []
    assert "flow_rules.optional_keys names threads.question, which research_backlog.yaml does not have" in found(doc)


@only_version_4
def test_a_step_may_be_given_no_more_than_it_needs(doc):
    step(doc, "2.4.1")["inputs"] = ["gate_log.yaml", "functional_reqs.yaml", "tech_spec.yaml", "architecture_blueprint.md"]
    step(doc, "2.3.2")["inputs"] = ["guardrail_policy.yaml", "qa_policy.yaml"]
    assert not any(x.startswith(("2.4.1: needs", "2.3.2: the reviewer")) for x in found(doc))


@pytest.mark.parametrize("version", ["2.0.0", "3.0.0"], indirect=True)
def test_what_version_4_asks_for_is_not_asked_of_older_ones(doc):
    step(doc, "2.2.2")["exit_gate"] = "It holds (flow_rules.nothing)."
    step(doc, "2.3.1")["roles"]["monitor"] = ["Builder"]
    doc["routing_rubric"]["text"] = "At 2.9.9."
    assert found(doc) == [] and not any("ends_by" in t for s in steps_of(doc) for t in s["transitions"])


@only_version_4
@pytest.mark.parametrize("role", ["Governance", "Planner", "Researcher", "Builder", "Verifier"])
@pytest.mark.parametrize("line, right", [
    ("Keep it sharp.", False), ("Keep it sharp (2.3.1)", False), ("In (0.1 to 0.3): Go.", False), ("In (2.3.1, 2.3.9): Go.", False), ("In (2.3): Go.", False),
    ("Go: Now.\n\n10. Keep it sharp.", False), ("Keep (the knives) sharp: Go.", True), ("On Class B: Go.", True), ("During Coding (2.3.1, 2.3.3): Go.", True),
    ("During (1.2.2):", True), ("Go: Now.\n   - An indented line", True)])
def test_a_line_of_a_protocol_says_where_it_applies(doc, role, line, right):
    rewrite(doc["system_prompts"][role], "template", "\n\nREQUIRED OUTPUTS", f"\n9. {line}\n\nREQUIRED OUTPUTS")
    problems = [x.partition(": ")[0] for x in found(doc) if "mentions step 2.3.9" not in x]
    assert problems == ([] if right else [f"system_prompts.{role} must say where this applies, with a colon after it and ids of steps in brackets"])


CHANGE = {"target": "1.2.1", "change": "Compare 5", "reason": "Crowded field"}
RECORD_FAULTS = {
    "is for version 1.0.0": lambda r: put(r["lifecycle"], "version", "1.0.0"),
    "unknown key tailorings": lambda r: put(r, "tailorings", []),
    "project.name is empty": lambda r: put(r["project"], "name", ""),
    "project.human_operator is empty": lambda r: put(r["project"], "human_operator", ""),
    "human_operator must name a person": lambda r: put(r["project"], "human_operator", "governance"),
    "profile '['full']' is not one of": lambda r: put(r, "profile", ["full"]),
    "automated_checks has no command for step 2.3.1": lambda r: put(r["automated_checks"], "2.3.1", ""),
    "automated_checks has no command for step 2.2.1": lambda r: put(r["automated_checks"], "2.2.1", " true "),
    "automated_checks has no command for step 2.2.2": lambda r: put(r["automated_checks"], "2.2.2", True),
    "automated_checks has no command for step 2.3.3": lambda r: put(r["automated_checks"], "2.3.3", "/bin/true"),
    "automated_checks has no command for step 2.3.2": lambda r: put(r["automated_checks"], "2.3.2", "# later"),
    "layout_overrides cannot rename lib/": lambda r: put(r, "layout_overrides", {"lib/": "x/"}),
    "layout_overrides cannot rename ./*": lambda r: put(r, "layout_overrides", {"./*": "x/"}),
    "audit_logs/ inside governance/": lambda r: put(r, "layout_overrides", {"audit_logs/": "governance/audit/"}),
    "src/ at ., which is not a plain directory": lambda r: put(r, "layout_overrides", {"src/": "./"}),
    "src/ at ../x, which is not a plain directory": lambda r: put(r, "layout_overrides", {"src/": "../x"}),
    "src/ at *, which is not a plain directory": lambda r: put(r, "layout_overrides", {"src/": "./*"}),
    "tests/acceptance/ inside tests/unit/": lambda r: put(r, "layout_overrides", {"tests/unit/": "tests"}),
    "src/ inside governance/": lambda r: put(r, "layout_overrides", {"src/": "governance/code/"}),
    "src/ inside verification/": lambda r: put(r, "layout_overrides", {"src/": "verification"}),
    "src/ at .Git/hooks, which is not a plain directory": lambda r: put(r, "layout_overrides", {"src/": ".Git/hooks"}),
    "src/ inside governance/, which": lambda r: put(r, "layout_overrides", {"src/": "Governance/code/"}),
    "tailoring entry 2 has no target, or one that is not text": lambda r: put(r, "tailoring", [CHANGE, {**CHANGE, "target": 4.2}]),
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


@pytest.mark.parametrize("version", ["2.0.0", "3.0.0"], indirect=True)
def test_each_name_of_a_tier_needs_a_model_before_version_4(doc, record):
    record["model_map"].pop("Fast / Flash")
    assert found(doc, record) == ["model_map has no model for 'Fast / Flash'"]


MACHINE = {"machine": "a small server", "cost": "as agreed", "sent": "src/ and tests/"}
OWN = {"model": "m", "above": "H", "use_for": "Proofs"}         # a level that a project adds
NEWER_RECORD_FAULTS = {
    "model_map needs a model for level MAX": lambda r: r["model_map"].pop("MAX"),
    "model_map needs a model for level": lambda r: put(r, "model_map", "some-model"),
    "model_map has no model for level H, or an effort that is not a word or a number": lambda r: put(r["model_map"]["H"], "effort", " "),
    "model_map has no model for level M": lambda r: put(r["model_map"], "M", "some-model"),
    "model_map has no model for level L": lambda r: put(r["model_map"]["L"], "model", ""),
    "model_map has no model for level XN": lambda r: put(r["model_map"], "XN", {"model": "m", "effort": None}),
    "model_map has no model for level XO": lambda r: put(r["model_map"], "XO", {"model": "m", "effort": ["low", "high"]}),
    "model_map has no model for level MAX": lambda r: put(r["model_map"]["MAX"], "effort", True),
    "model_map has 'Hgh', which is not one of L, M, H, MAX, without use_for or the one below MAX": lambda r: put(r["model_map"], "Hgh", {"model": "some-model"}),
    "model_map has 'XH', which is not one of": lambda r: put(r["model_map"], "XH", {"model": "some-model", "above": "H"}),
    "model_map has 'XM', which is not one of": lambda r: put(r["model_map"], "XM", {**OWN, "above": "MAX"}),
    "model_map has a level '5' that is not one word of A-Z": lambda r: put(r["model_map"], 5, OWN),
    "model_map has a level 'a b' that is not one word of A-Z": lambda r: put(r["model_map"], "a b", OWN),
    "model_map has a level 'h' that is not one word of A-Z": lambda r: put(r["model_map"], "h", OWN),
    "model_map has a level 'm' that is not one word": lambda r: r["model_map"].update(m=r["model_map"].pop("M")),
    "model_map has a vendor without a name in level M": lambda r: put(r["model_map"]["M"], "vendor", ["a"]),
    "model_map has an unknown key efort in level MAX": lambda r: put(r["model_map"], "MAX", {"model": "m", "efort": "high"}),
    "model_map has two levels of its own above the same one": lambda r: r["model_map"].update(XH=OWN, XXH=OWN),
    "automated_checks has no command for step 2.3.1": lambda r: r["automated_checks"].pop("2.3.1"),
    "other_machines entry 1 has no machine, or one that is not text": lambda r: put(r, "other_machines", [{**MACHINE, "machine": " "}]),
    "other_machines entry 1 has no cost": lambda r: put(r, "other_machines", [{**MACHINE, "cost": ""}]),
    "other_machines entry 2 has no sent": lambda r: put(r, "other_machines", [MACHINE, {**MACHINE, "sent": ["src/"]}]),
}


@only_version_4
@pytest.mark.parametrize("expected", NEWER_RECORD_FAULTS)
def test_a_fault_in_what_a_record_says_since_version_4_is_named(doc, record, expected):
    NEWER_RECORD_FAULTS[expected](record)
    problems = found(doc, record)
    assert any(expected in problem for problem in problems), problems


@only_version_4
def test_models_and_machines_that_a_record_may_name(doc, record):
    for levels in ({"MAX": {"model": "the-only-one", "effort": 32000}},
                   {"L": {"model": "a", "vendor": "another"}, "H": {"model": "b"}, "XH": OWN, "XM": {**OWN, "above": "M"}, "MAX": {"model": "d", "effort": 0.5}}):
        assert found(doc, {**record, "model_map": levels}) == []
    record["model_map"]["M"]["above"] = "H"                     # it says nothing about a level of the rubric
    assert found(doc, {**record, "model_map": {**record["model_map"], "XH": OWN}}) == []
    for machines in ([], None, [MACHINE]):
        assert found(doc, {**record, "other_machines": machines}) == []
    without = {name: {"model": "m", "use_for": "Proofs"} for name in ("XH", "XXH")}
    assert not any("above the same one" in x for x in found(doc, {**record, "model_map": {**record["model_map"], **without}}))


@only_version_4
def test_a_model_map_of_another_kind_is_named(doc, record):
    for wrong in (None, "some-model", []):
        assert found(doc, {**record, "model_map": wrong}) == ["model_map needs a model for level MAX"]
    record["model_map"]["XT"] = "some-model"
    assert found(doc, record) == ["model_map has no model for level XT, or an effort that is not a word or a number"]


@pytest.mark.parametrize("version", ["2.0.0", "3.0.0"], indirect=True)
def test_a_record_names_no_other_machines_before_version_4(doc, record):
    assert found(doc, {**record, "other_machines": [MACHINE]}) == ["unknown key other_machines"]


@pytest.mark.parametrize("path", ["{src,governance}/", "~/x", "$HOME/x", "C:/x", ".git/hooks", ".GIT", "/x", "a//../../x", "a b", "", "src/.git/hooks",
                                  "governance./code", ".git./hooks", ".g\u0334it/x"])
def test_only_a_plain_directory_name_is_accepted(doc, record, path):
    assert any("not a plain directory inside the project" in x for x in found(doc, {**record, "layout_overrides": {"src/": path}}))


def test_two_spellings_of_one_name_are_one_directory(doc, record):
    record["layout_overrides"] = {"src/": "pr\u00fcfung/", "verification/": "pru\u0308fung/"}
    assert found(doc, record) == [f"layout_overrides puts {a}/ inside {b}/, which {owner} owns" for a, b, owner in (
        ("src", "verification", "Verifier"), ("verification", "src", "Builder"))]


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
    needed = {"2.0.0": (), "3.0.0": ("2.3.2", "2.3.3"), "4.0.0": ("2.3.1", "2.3.2", "2.3.3")}[version]
    assert found(doc, record) == [f"automated_checks has no command for step {s}" for s in needed]
    record["automated_checks"] = {s: commands[s] for s in needed}
    assert found(doc, record) == []


@pytest.mark.parametrize("change", [
    {"layout_overrides": {"design/": "app/", "src/": "app/"}},      # one owner may merge its own folders
    {"layout_overrides": {"src/": "verification-src/"}},            # a similar name is not inside a folder
    *[{"layout_overrides": {"src/": path}} for path in ("lib", ".gitlab/", "packages/@acme/core-2", "c++", "prüfung/", "pru\u0308fung/", "स्रोत/")],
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
    assert len(found('a: [')) == 9 and read_once.cache_info().misses == 1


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
    added[0]['transitions'][:0] = [{'when': 'x', 'gate': 'failed', 'to': '4.1', 'ends_by': 'cap'}] * more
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
    assert report.outcome() == "unchecked" and len(report.errors) == 9 and report.findings == []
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
    assert len(ext.checks_of(PACK, RECORDED)) == 10 and len(ext.checks_of(PACK)) == 9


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
