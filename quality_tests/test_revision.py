from copy import deepcopy
import tempfile
import unittest
from quality_eval.revision import fork_revision
from quality_tests.support import staged


class TestRevision(unittest.TestCase):
    def test_completed_failure_gets_new_unapproved_run_without_changing_parent(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root);session.approve_current('comedy','确认',1,'合成测试',origin='SYNTHETIC_TEST');session.generate_current('comedy')
            parent=session.store.load('eval_comedy')
            fid=session.corpus.report(parent,'comedy',['Q04'],'合成反馈：小芽转眼需要再迟一点。','测试',kind='SYNTHETIC_TEST')
            session.corpus.manual_change(fid,'耳朵先动，眼再晚0.2秒。','测试',kind='SYNTHETIC_TEST')
            p=deepcopy(parent['segments'][0]['director_plan']);p['qc_passed']=False;p['performance']['小芽']['reaction_delay_sec']+=.2
            link=fork_revision(session,fid,parent,p,'测试',kind='SYNTHETIC_TEST')
            child=session.store.load(link['project_id'])
            self.assertEqual(child['state']['state'],'WAIT_USER_APPROVAL')
            self.assertIsNone(child['segments'][0]['approval']);self.assertIsNone(child['segments'][0]['final_prompt'])
            self.assertEqual(session.store.load('eval_comedy'),parent)
            self.assertTrue(all(a['user_confirmed_missing'] for a in child['assets']['assets']))
            from agent_core import DirectorRuntime
            with self.assertRaises(ValueError):DirectorRuntime(session.store,link['project_id']).generate_prompt()
            self.assertEqual(session.corpus.summary(fid)['record']['revised_project_id'],link['project_id'])
