import shutil
import tempfile
import unittest
from pathlib import Path

from bridge.core import BridgeError, LocalCore


class SkillsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)
        self.core = LocalCore(self.root)
        self.proj = self.core.workspaces / 'demo'
        self.proj.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_builtin_skills_include_grill_ponytail_impeccable_and_essential(self):
        items = self.core.list_skills('demo')
        ids = {s['id'] for s in items}
        for req in (
            'grill-me',
            'ponytail',
            'impeccable',
            'tdd-verify',
            'coolify-deploy-debug',
            'security-audit',
            'web-qa-playwright',
        ):
            self.assertIn(req, ids)

    def test_toggle_skill_persists_and_injects_context(self):
        self.core.toggle_skill('demo', 'ponytail', True)
        items = {s['id']: s for s in self.core.list_skills('demo')}
        self.assertTrue(items['ponytail']['enabled'])
        self.assertFalse(items['grill-me']['enabled'])

        ctx = self.core._build_skills_context('demo', 'Improve dashboard layout')
        self.assertIn('Ponytail (/ponytail)', ctx)
        self.assertNotIn('/grill-me', ctx)

        self.core.toggle_skill('demo', 'ponytail', False)
        self.assertEqual(self.core._build_skills_context('demo', 'Improve dashboard layout'), '')

    def test_design_skills_are_global_and_explicit_only(self):
        ids = ('brainstorming', 'taste-skill', 'icons', 'impeccable', 'layout-audit', 'design-workflow')
        self.core.create_project('another')
        for project in ('demo', 'another'):
            items = self.core.list_skills(project)
            for sid in ids:
                with self.subTest(project=project, skill=sid):
                    matches = [item for item in items if item['id'] == sid]
                    self.assertEqual(len(matches), 1)
                    self.assertTrue(matches[0]['manual_only'])
                    self.assertFalse(matches[0]['enabled'])
                    self.assertEqual(matches[0]['slash'], '/' + sid)

        with self.core._db() as db:
            db.execute("INSERT INTO project_skills VALUES ('demo', 'impeccable', 1, 0)")
        self.assertEqual(self.core._build_skills_context('demo', 'Design a page'), '')
        self.assertFalse(next(s for s in self.core.list_skills('demo') if s['id'] == 'impeccable')['enabled'])
        with self.assertRaises(BridgeError):
            self.core.toggle_skill('demo', 'icons', True)
        with self.assertRaises(BridgeError):
            self.core.create_custom_skill('demo', 'icons', 'Example', 'Review icons')
        self.assertFalse((self.proj / '.agents/skills/icons').exists())

    def test_design_workflow_loads_each_skill_without_enabling_it(self):
        individual = self.core._build_skills_context('demo', '/layout-audit Fix my tablet layout')
        self.assertIn('Playwright', individual)
        self.assertIn('Compose', individual)
        self.assertNotIn('(/brainstorming)', individual)

        combined = self.core._build_skills_context('demo', '/design-workflow Update the dashboard')
        for sid in ('brainstorming', 'taste-skill', 'icons', 'impeccable', 'layout-audit', 'design-workflow'):
            self.assertEqual(combined.count(f'(/{sid})]'), 1)
        self.assertIn('USER_QUESTION', combined)
        self.assertIn('explicit approval', combined)
        self.assertEqual(self.core._build_skills_context('demo', 'Update the dashboard'), '')

    def test_inline_slash_command_activates_skill(self):
        ctx = self.core._build_skills_context('demo', '/grill-me design a billing flow')
        self.assertIn('Grill Me (/grill-me)', ctx)

        ctx2 = self.core._build_skills_context('demo', 'Please /ponytail this module')
        self.assertIn('Ponytail (/ponytail)', ctx2)

    def test_goal_is_available_for_each_project_and_only_applies_when_invoked(self):
        self.core.create_project('another')
        for project in ('demo', 'another'):
            with self.subTest(project=project):
                goal = next(skill for skill in self.core.list_skills(project) if skill['id'] == 'goal')
                self.assertEqual(goal['slash'], '/goal')
                self.assertTrue(goal['manual_only'])
                self.assertFalse(goal['enabled'])

        with self.assertRaises(BridgeError):
            self.core.toggle_skill('demo', 'goal', True)
        with self.assertRaises(BridgeError):
            self.core.create_custom_skill('demo', 'Goal', 'Example', 'Custom instructions')
        with self.core._db() as db:
            db.execute("INSERT INTO project_skills VALUES ('demo', 'goal', 1, 0)")
        self.assertEqual(self.core._build_skills_context('demo', 'Fix the dashboard'), '')
        self.assertNotIn('(/goal)', self.core._build_skills_context('demo', '/design-workflow Review the dashboard'))

        skill_file = Path(__file__).resolve().parents[2] / '.agents' / 'skills' / 'goal' / 'SKILL.md'
        instructions = skill_file.read_text(encoding='utf-8').split('\n---\n', 1)[1].strip()
        context = self.core._build_skills_context('demo', '/goal Fix the dashboard and run the regression tests')
        self.assertIn('[Goal (/goal)]: ' + instructions, context)

    def test_design_to_code_is_opt_in_and_points_to_the_full_skill(self):
        skill = Path('.agents/skills/design-to-code')
        source = Path(__file__).resolve().parents[2] / skill
        shutil.copytree(source, self.proj / skill)

        item = next(skill for skill in self.core.list_skills('demo') if skill['id'] == 'design-to-code')
        self.assertEqual(item['slash'], '/design-to-code')
        self.assertFalse(item['enabled'])
        self.assertEqual(self.core._build_skills_context('demo', 'Review this screenshot'), '')

        context = self.core._build_skills_context('demo', '/design-to-code Review this screenshot')
        self.assertIn((skill / 'SKILL.md').as_posix(), context)
        self.assertIn((skill / 'references').as_posix(), context)
        full_skill = (self.proj / skill / 'SKILL.md').read_text(encoding='utf-8')
        self.assertIn('## Run mandatory rendered verification', full_skill)
        self.assertNotIn('## Run mandatory rendered verification', context)
        self.assertTrue((self.proj / skill / 'references/verification.md').is_file())
        self.assertFalse(any(skill['id'] == 'design-to-code' for skill in self.core.list_skills()))

    def test_create_custom_skill_writes_skill_md_and_enables(self):
        res = self.core.create_custom_skill(
            'demo',
            'API Reviewer',
            'Review REST endpoints',
            'Check status codes and pagination.',
        )
        self.assertEqual(res['id'], 'api-reviewer')
        self.assertTrue(res['enabled'])
        skill_md = self.proj / '.agents' / 'skills' / 'api-reviewer' / 'SKILL.md'
        self.assertTrue(skill_md.is_file())
        self.assertIn('Check status codes', skill_md.read_text(encoding='utf-8'))

        items = {s['id']: s for s in self.core.list_skills('demo')}
        self.assertIn('api-reviewer', items)
        self.assertTrue(items['api-reviewer']['enabled'])

        with self.assertRaises(BridgeError):
            self.core.create_custom_skill('demo', '', 'desc', 'instr')


if __name__ == '__main__':
    unittest.main()
