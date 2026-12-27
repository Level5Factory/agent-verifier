"""Planted faults for the roadmap's probe: each must be caught, and the roadmap as it stands must pass."""
import copy
import json
import os
import shutil

import check_roadmap as cr

DOC = cr.load()


def tree(tmp_path, doc=DOC):
    root = tmp_path / 'r'
    (root / 'docs' / 'roadmap').mkdir(parents=True)
    shutil.copy(os.path.join(cr.ROOT, 'docs', 'ROADMAP.md'), root / 'docs' / 'ROADMAP.md')
    (root / 'docs' / 'roadmap' / 'packages.json').write_text(json.dumps(doc), encoding='utf-8')
    return str(root)


def test_the_roadmap_as_it_stands_holds_together():
    assert cr.problems(DOC) == [] and cr.check_file(cr.ROOT, DOC) == []


def test_a_need_that_names_no_package_is_caught():
    doc = copy.deepcopy(DOC)
    doc['packages'][2]['needs'].append('V99')
    assert any('needs V99, which is no package' in p for p in cr.problems(doc))


def test_a_cycle_of_needs_is_caught():
    doc = copy.deepcopy(DOC)
    doc['packages'][0]['needs'].append('V2')  # planted: V1 needs V2, and V2 needs V1
    doc['packages'][1]['needs'].append('V1')
    assert any(p.startswith('a cycle of needs') for p in cr.problems(doc))


def test_a_goal_that_no_package_covers_is_caught():
    doc = copy.deepcopy(DOC)
    doc['goals']['Q0'] = 'a goal planted with no package'
    assert 'the goal Q0 is covered by no package' in cr.problems(doc)


def test_a_package_without_its_test_or_with_a_wrong_size_is_caught():
    doc = copy.deepcopy(DOC)
    del doc['packages'][4]['tests']
    doc['packages'][5]['size'] = 'XL'
    found = cr.problems(doc)
    assert 'V5 has no tests' in found and any('V6 has the size' in p for p in found)


def test_a_stale_table_is_caught_and_write_mends_it(tmp_path):
    doc = copy.deepcopy(DOC)
    doc['packages'][6]['title'] = 'A title changed in the packages only'
    root = tree(tmp_path, doc)
    assert any('the packages table differs' in p for p in cr.check_file(root, doc))
    cr.write(root, doc)
    assert cr.check_file(root, doc) == []


def test_an_issue_under_another_title_and_a_missing_epic_are_caught():
    issues = {cr.number(p['id']): {'title': cr.issue_title(p)} for p in DOC['packages']}
    issues[3] = {'title': 'Something else'}
    found = cr.check_github(DOC, 'o/r', lambda repo, n: issues.get(n))
    assert found == ["issue #3 is titled 'Something else', not %r" % cr.issue_title(DOC['packages'][2]),
                     'issue #32 is not the epic, the roadmap']


def test_every_issue_in_place_passes():
    issues = {cr.number(p['id']): {'title': cr.issue_title(p)} for p in DOC['packages']}
    issues[DOC['epic']] = {'title': 'The roadmap: the work packages V1 to V31'}
    assert cr.check_github(DOC, 'o/r', lambda repo, n: issues.get(n)) == []
