"""The examples of the pack: a small life cycle for each check that it leaves alone, and some in which it finds something."""
from agent_verifier import Fixture, Input, Part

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

# The same bakery, once its agents also write recipes and change them: a life cycle with the rules since version 4. It is
# consistent but for its artifacts and permissions, of which it has only what the other checks read.
RECIPES = """
version: "2.0.0"
roles: {Human_Operator: {}, Governance: {}, Planner: {}, Builder: {}, Verifier: {}}
participation_types: {lead: "", approver: ""}
routing_rubric:
  tiers: {L: {}, H: {}}
  model_selection:
    deciders_at_least: H
    leak_check: {comprehension: L, action: L}
    raised_by_task: {by_comprehension: ["2.1.3"], by_either_level: ["2.3.2"]}
escalation_and_retry_policy:
  before_anything_else: {"3.1.2": "Take the new recipe down."}
  human_in_the_loop_triggers: ["Something private went out (flow_rules.going_public)."]
  failure_taxonomy:
    Class_A_Transient: {max_retries: 1, backoff_seconds: [5]}
    Class_B_Gate_Failure: {recovery_ladder: {tier_3_exhausted: {routing: {"0": ask, "1": ask, "2": ask, "3": ask, "4": ask}}}}
    Class_C_Budget_Overrun: {routing_on_cutoff: {"0": stop, "1": stop, "2": stop, "3": stop, "4": stop}, on_repeated_overrun: "The baker decides."}
    Class_D_Guardrail_Breach: {resume_authorized_by: Human_Operator, retryable: false}
    Class_E_Broken_Main:
      {triggers: [bad_batch], settled: "All loaves of a day rose.", order: "The newest change first.", confirm: "Bake it once more.",
       restore: "Bake by the last good recipe.", request_to_restore: "Anyone may ask.", leaked_secret: "Go by flow_rules.going_public.",
       rework: "Start from the good one.", commit_without_merge_receipt: "Take it back.", requested_revert: "Only what was asked for.",
       circuit_breaker: "Stop after two."}
flow_rules:
  start: "0.1"
  end: END
  resume: RESUME
  written_at_every_step: [gate_log.yaml]
  signed_files: [menu.yaml, lifecycle.yaml, lifecycle-adoption.yaml]
  optional_keys: {tech_spec.yaml: [contracts.verification_method]}
  open_maps: {}
  may_be_null: {}
  going_public:
    {covers: "All that guests can read.", checks: ["A program looks for private names.", "The author reads it.", "Somebody else reads it."],
     passed: "All three found nothing.", private: "Names of guests, and what a supplier asks.", programs: "They count as one of the three.",
     already_out: "Tell the baker, and nobody else."}
external_inputs: {open_issues: {provided_by: guests, trusted: false}}
backlog_policy:
  close: {done: "It is on the shelf.", duplicate: "Somebody wished for it before.", obsolete: "We bake it no more.", not_wanted: "The baker said no."}
  new_work: "The baker says yes first."
  next_piece: "The oldest wish."
  claim: "Put your name on it."
  keep_going: "Finish it before you take another."
  urgent: "Whatever could make somebody ill."
  scope: "One recipe."
  triage: "Once in each cycle."
  levels: "Say how hard it is."
  closing: "Say why."
  keep_open: "Its age is no reason to close it."
  tickets: "Each names its wish."
  reopen: "When it comes back."
  measure: "How long the oldest has waited."
branch_cleanup: {delete: "Drafts that are on the shelf.", keep: "The others.", others: "Ask whose they are.", how: "One by one.", who: "The planner."}
review_standard:
  conduct: "Taste it, and say what you tasted."
  areas: {correctness: weights, corner_cases: "a cold oven", tests: "a trial loaf", quality: words, performance: "hours in the oven",
          security: allergens, secrecy: suppliers, governance: "the menu", improvements: "what would be better"}
  severity: {BLOCKING: "Nobody should eat it.", MINOR: "It could be better."}
  reviewer: "Not whoever wrote it."
  follow_up: "Each finding is repaired or on the list."
  evaluation: "How many bad loaves did a review miss?"
  changes: "Only after a comparison."
improvement:
  statements: {FACT: seen, INFERENCE: concluded, ASSUMPTION: "not yet tried", OPINION: taste, at_a_gate: "Facts decide."}
  alternatives: "Compare two at least."
  shared_work: "Ask the other shops first."
  verification_methods: {by_weight: "Weigh it.", everything_else: "Bake it.", counts_only_if: "Somebody else could repeat it."}
  progress: {before: "Say what would end it.", stalled: "Two trials that taught nothing.", then: "Stop, and ask."}
  measures: {effectiveness: sold, output: baked, efficiency: flour, process: "days for a recipe", tools: "failures of the oven", use: "who used it"}
  retrospective: {look_back: "What went wrong?", look_outside: "What do others do?", look_further: "What does nobody do yet?", changes: "One at a time."}
contexts:
  stage: {line: ACTIVE_NODE, values: "The id of a step."}
  role: {line: ROLE_ASSIGNMENT, values: "A name in roles."}
  task: {line: TASK, values: "A ticket, or nothing."}
  situation: {line: SITUATION, values: "What went wrong, or nothing."}
  below: "2.3 covers 2.3.1."
  giving_them: "All four at once."
  prompt_lines: "A line for another step is left out."
  changes: "A name keeps its meaning."
adoption:
  profiles: {full: {phases: ["0", "1", "2", "3", "4"]}}
  core_rules: {CR-01: "", CR-02: "", CR-03: "", CR-04: "", CR-05: "", CR-06: "", CR-07: "", CR-08: "", CR-09: "", CR-10: "", CR-11: "", CR-12: ""}
lifecycle:
  - phase_id: "0"
    steps:
      - {id: "0.1", roles: &governs {lead: Governance, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: drafted, estimates: &low {comprehension: L, action: L},
         inputs: [], outputs: [menu.yaml], transitions: [{when: gate_passed, to: "0.2"}]}
      - {id: "0.2", roles: *governs, gate_decided_by: [Verifier], exit_gate: priced, estimates: *low, inputs: [menu.yaml], outputs: [],
         transitions: [{when: gate_passed, to: "0.3"}, {when: "a price is missing, and attempts remain", gate: failed, to: "0.1"}]}
      - {id: "0.3", roles: {lead: Governance, approver: [Human_Operator]}, gate_decided_by: [Human_Operator], exit_gate: signed, estimates: *low,
         inputs: [menu.yaml], outputs: [], transitions: [{when: gate_passed, to: "1.1.1"}]}
  - phase_id: "1"
    steps:
      - {id: "1.1.1", roles: &plans {lead: Planner, approver: [Verifier]}, gate_decided_by: [Verifier], exit_gate: "asked, by improvement.progress.before",
         estimates: *low, inputs: [], optional_inputs: [open_issues], outputs: [], transitions: [{when: gate_passed, to: "1.2.3"}]}
      - {id: "1.2.3", roles: *plans, gate_decided_by: [Verifier], exit_gate: "learned, by improvement.progress", estimates: *low, inputs: [], outputs: [],
         transitions: [{when: "a question is open", to: "1.2.3", ends_by: cap}, {when: gate_passed, to: "2.1.2"}]}
  - phase_id: "2"
    steps:
      - {id: "2.1.2", roles: *plans, gate_decided_by: [Verifier], exit_gate: listed, estimates: *low, inputs: [], outputs: [functional_reqs.yaml],
         transitions: [{when: gate_passed, to: "2.1.3"}]}
      - {id: "2.1.3", roles: &builds {lead: Builder, approver: [Planner]}, gate_decided_by: [Planner], exit_gate: "specified, by improvement.verification_methods",
         estimates: *low, inputs: [functional_reqs.yaml], outputs: [tech_spec.yaml], transitions: [{when: gate_passed, to: "2.2.3"}]}
      - {id: "2.2.3", roles: *builds, gate_decided_by: [Planner], estimates: *low, inputs: [tech_spec.yaml], outputs: [architecture_blueprint.md],
         exit_gate: "drawn, by improvement.alternatives, improvement.shared_work, improvement.statements and improvement.verification_methods",
         transitions: [{when: gate_passed, to: "2.3.1"}]}
      - {id: "2.3.1", roles: *builds, gate_decided_by: [automated_check], exit_gate: baked, estimates: *low, inputs: [architecture_blueprint.md], outputs: [],
         transitions: [{when: attempts remain, gate: failed, to: "2.1.3"}, {when: gate_passed, to: "2.3.2"}]}
      - {id: "2.3.2", roles: {lead: Verifier}, gate_decided_by: [automated_check], exit_gate: "tasted in every area of review_standard", estimates: *low,
         inputs: [menu.yaml, guardrail_policy.yaml, qa_policy.yaml], outputs: [], isolation: {sees: [the loaf], never_sees: [the name of the baker]},
         transitions: [{when: attempts remain, gate: failed, to: "2.3.1"}, {when: gate_passed, to: "2.3.3"}]}
      - {id: "2.3.3", roles: *plans, gate_decided_by: [automated_check], exit_gate: "on the shelf, with the same content_hashes", estimates: *low,
         inputs: [], outputs: [], transitions: [{when: "another change came first", to: "2.3.3", ends_by: wait}, {when: gate_passed, to: "2.3.5"}]}
      - {id: "2.3.5", roles: *plans, gate_decided_by: [Verifier], exit_gate: "sold, by improvement.progress", estimates: *low, inputs: [], outputs: [],
         transitions: [{when: gate_passed, to: "2.4.1"}]}
      - {id: "2.4.1", roles: {lead: Verifier, approver: [Planner]}, gate_decided_by: [Planner], estimates: *low, outputs: [],
         exit_gate: "measured, by improvement.verification_methods, with the same content_hashes",
         inputs: [functional_reqs.yaml, tech_spec.yaml, architecture_blueprint.md, gate_log.yaml],
         transitions: [{when: "a wish was wrong, and attempts remain", gate: failed, to: "2.1.2"}, {when: "a weight was wrong, and attempts remain", gate: failed, to: "2.1.3"},
                       {when: "the plan was wrong, and attempts remain", gate: failed, to: "2.2.3"}, {when: attempts remain, gate: failed, to: "2.3.1"},
                       {when: gate_passed, to: "3.2.1"}]}
  - phase_id: "3"
    steps:
      - {id: "3.2.1", roles: {lead: Verifier, approver: [Planner]}, gate_decided_by: [Planner], exit_gate: watched, estimates: *low, inputs: [], optional_inputs: [open_issues],
         outputs: [], runs_until: "the shop closes", transitions: [{when: "a guest complains", gate: any, to: "3.2.2"}, {when: gate_passed, to: "4.1"}]}
      - {id: "3.2.2", roles: *plans, gate_decided_by: [Verifier], exit_gate: "put right", estimates: *low, inputs: [], optional_inputs: [open_issues], outputs: [],
         transitions: [{when: "a recipe is at fault", to: "2.3.1", ends_by: cap}, {when: gate_passed, to: "3.2.1", ends_by: service}]}
  - phase_id: "4"
    steps:
      - {id: "4.1", roles: *governs, gate_decided_by: [Verifier], exit_gate: "written, by improvement.measures and review_standard.evaluation", estimates: *low,
         inputs: [], outputs: [], transitions: [{when: gate_passed, to: "4.2"}]}
      - {id: "4.2", roles: *plans, gate_decided_by: [Verifier], estimates: *low, inputs: [], optional_inputs: [open_issues], outputs: [],
         exit_gate: "learned, by improvement.retrospective, backlog_policy.triage, branch_cleanup.others, review_standard.follow_up and review_standard.changes",
         transitions: [{when: "a wish is left", to: "2.1.2", ends_by: list}, {when: gate_passed, to: END}]}
artifact_layout: {recipes/: {owner: Builder, holds: []}, menus/: {owner: Governance, holds: [menu.yaml]}}
artifact_templates:
  autonomy_matrix:
    role_permissions: {Governance: {allowed_tools: []}, Planner: {allowed_tools: [update_issues]}, Builder: {allowed_tools: []}, Verifier: {allowed_tools: []}}
    file: menu.yaml
  qa_policy:
    file: qa_policy.yaml
    protected_paths: [/governance/*, .github/, AGENTS.md, AGENTS.override.md, CLAUDE.md, CLAUDE.local.md, GEMINI.md, .agents/, .agent/, .claude/, .codex/, .gemini/,
                      .opencode/, opencode.json, opencode.jsonc, .cursor/, .cursorrules, .mcp.json]
    checks: {build_and_types: a, tests: b, lint_and_format: c, secrets: d, security: e, diff_coverage: f, test_audit: g}
    test_audit: {max_mutants: 20, min_killed: 0.8}
    change_size: {max_changed_lines: 300, max_test_lines: 600}
    circuit_breaker: {max_reverts_per_ticket: 2, max_reverts_per_hour: 3}
    needs_human_operator: [protected_paths, change_size, removed_tests]
    switched_off: {}
    min_diff_coverage: 80
    code_paths: [recipes/]
    test_paths: [trials/]
    lockfile_paths: [suppliers.lock]
    record_paths: [sales/]
    append_only_paths: [gate_log.yaml]
    merge_bot_public_key: "A key."
    human_approvers: [the baker]
    bypass_grace_minutes: 10
  review_report: {file: review_report.yaml, findings: [{severity: BLOCKING | MINOR}]}
  tech_spec: {file: tech_spec.yaml, contracts: [{verification_method: by_weight | everything_else}]}
system_prompts:
  shared_runtime_header: |
    ACTIVE_NODE: {{step.id}}
    ROLE_ASSIGNMENT: {{role.name}}
    TASK: {{runtime.task}}
    SITUATION: {{runtime.situation}}
    You may use {{autonomy_matrix.role_permissions[role.role_id].allowed_tools}}. Before a guest can read it: flow_rules.going_public.
  Governance: &simple {template: "{{shared_runtime_header}}\\nEXECUTION PROTOCOL:\\n1. Write the menu (0.1): Ask what it costs.\\n\\nREQUIRED OUTPUTS: all"}
  Planner: *simple
  Builder: *simple
  Verifier: *simple
  Independent_Review: {template: "{{shared_runtime_header}} {{review_standard.conduct}} {{review_standard.areas}} {{review_standard.severity}}"}
"""
RECIPES_RECORD = """
lifecycle: {version: "2.0.0", ref: v2.0.0}
project: {name: Corner bakery, human_operator: The baker}
profile: full
model_map: {L: {model: small}, H: {model: large, effort: high}}
automated_checks: {"2.3.1": make bake, "2.3.2": make taste, "2.3.3": make shelf}
other_machines: [{machine: the second oven, cost: as agreed, sent: recipes/}]
"""


def _given(example, record=None, old='', new='', in_record=False):
    """An example with one text in it, or in its record, exchanged for another."""
    texts = [example, record]
    if old not in texts[in_record]:
        raise ValueError(f"{old!r} is not in the example")
    texts[in_record] = texts[in_record].replace(old, new, 1) if old else texts[in_record]
    return Input("change", tuple(Part(name, text) for name, text in zip(("lifecycle.yaml", "lifecycle-adoption.yaml"), texts) if text is not None))


def fixtures(groups):
    """The fixtures of the checks with these names, and those of `adoption`."""
    recorded = {"adoption": ["lifecycle-adoption.yaml"]}
    broken = (
        ("steps", BAKERY, "gate_decided_by: [Governance]", "gate_decided_by: [Verifier]"),
        ("steps", BAKERY, 'version: "1.0.0"', "version: 1\nversion: 2"),
        ("steps", RECIPES, "deciders_at_least: H", "deciders_at_least: XH"),
        ("flow", BAKERY, 'to: "2.4.2"', 'to: "3.2.1"'),
        ("flow", RECIPES, ", ends_by: wait", ""),
        ("core-rules", BAKERY, 'to: "2.4.1"', 'to: "2.4.2"'),
        ("core-rules", BAKERY, 'CR-08: ""', 'CR-08: "", CR-09: ""'),        # with a part of the rules on merging, it needs them all
        ("core-rules", RECIPES, ', "Somebody else reads it."', ""),
        ("artifacts", BAKERY, "inputs: [tasting.yaml]", "inputs: [wish.yaml]"),
        ("permissions", BAKERY, "write_paths: [tastings/]", "write_paths: [tastings/, menus/]"),
        ("permissions", BAKERY, "budget_share: 0.3", "budget_share: .nan"),
        ("policy", BAKERY, '"3": stop, "4": stop}', '"3": stop}'),
        ("policy", RECIPES, 'on_repeated_overrun: "The baker decides."', 'on_repeated_overrun: ""'),
        ("references", BAKERY, "Start at 2.4.1.", "Start at 2.4.9."),
        ("references", RECIPES, "Go by flow_rules.going_public.", "Go by flow_rules.going_pubic."),
        ("practices", RECIPES, "backlog_policy.triage", "the backlog"),
        ("practices", RECIPES, "ASSUMPTION: ", "GUESS: "),
        ("prompts", RECIPES, "Write the menu (0.1): Ask", "Write the menu (0.9): Ask"),
    )
    adoption = (
        (False, _given(BAKERY, RECORD)),
        (True, _given(BAKERY, RECORD, "ref: v1.0.0", "ref: main", True)),
        (True, _given(BAKERY, RECORD, "The baker", '""', True)),
        (True, Input("change", (Part("lifecycle-adoption.yaml", RECORD),))),
        (True, Input("change", _given(BAKERY).parts, unread=("lifecycle-adoption.yaml",))),
        (False, _given(RECIPES, RECIPES_RECORD)),
        (True, _given(RECIPES, RECIPES_RECORD, '"2.3.3": make shelf', "", True)),
        (True, _given(RECIPES, RECIPES_RECORD, "H: {model: large, effort: high}", "", True)),
    )
    return [
        *[Fixture("lifecycle-definition." + name, False, _given(BAKERY)) for name in groups],
        Fixture("lifecycle-definition.flow", False, _given(BAKERY, None, 'gate: failed, to: "0.1"', 'gate: failed, to: "0.2"')),       # it tries again
        *[Fixture("lifecycle-definition." + name, False, _given(RECIPES)) for name in groups if name not in ("artifacts", "permissions")],
        *[Fixture("lifecycle-definition." + name, True, _given(example, None, old, new)) for name, example, old, new in broken],
        *[Fixture("lifecycle-definition.adoption", finds, given, recorded) for finds, given in adoption],
        Fixture("lifecycle-definition.steps", True, Input("change", (), unread=("lifecycle.yaml",))),
    ]
