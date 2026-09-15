from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4
from PIL import Image
from quality_eval.review import make_review,validate_review
from quality_tests.support import staged,filled_review


class TestReview(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.session=staged(self.tmp.name);self.doc=self.session.store.load('eval_comedy')
    def test_blank_is_unreviewed_not_passed(self):
        review=make_review(self.doc,'comedy');validate_review(review,self.doc)
        self.assertTrue(all(c['status']=='UNREVIEWED' and c['score'] is None for c in review['checks']))
        self.assertEqual(review['verdict'],'PENDING')
    def test_human_review_evidence_required(self):
        review=filled_review(self.doc);review['checks'][0]['evidence']=''
        with self.assertRaises(ValueError):validate_review(review,self.doc)
    def test_invalid_reference_rejected(self):
        review=filled_review(self.doc);review['checks'][0]['evidence_refs']=['/shots/888/action']
        with self.assertRaises(ValueError):validate_review(review,self.doc)
    def test_duplicate_item_cannot_replace_missing_item(self):
        review=filled_review(self.doc);review['checks'][-1]=deepcopy(review['checks'][0])
        with self.assertRaises(ValueError):validate_review(review,self.doc)
    def test_self_review_cannot_claim_human_pass(self):
        for kind in ['DIRECTOR_SELF_REVIEW','SYNTHETIC_TEST']:
            review=filled_review(self.doc,kind=kind);review['verdict']='EXCELLENT'
            with self.assertRaises(ValueError):validate_review(review,self.doc)
    def test_na_camera_techniques_not_penalized(self):
        review=filled_review(self.doc)
        for check in review['checks']:
            if check['criterion_id'] in {'Q08','Q09'}:
                check.update({'status':'NOT_APPLICABLE','score':None,'evidence':'本段没有 POV 或非常规机位，客观观察服务尴尬，不能为了打勾添加机位。','evidence_refs':[]})
        validate_review(review,self.doc)
    def test_na_must_have_reason(self):
        review=filled_review(self.doc);review['checks'][7].update({'status':'NOT_APPLICABLE','score':None,'evidence':''})
        with self.assertRaises(ValueError):validate_review(review,self.doc)
    def test_overall_judgment_cannot_be_na(self):
        review=filled_review(self.doc);review['checks'][-1].update({'status':'NOT_APPLICABLE','score':None,'evidence':'不能做判断'})
        with self.assertRaises(ValueError):validate_review(review,self.doc)
    def test_stale_review_rejected_after_revised_plan(self):
        review=filled_review(self.doc);p=deepcopy(self.doc['segments'][0]['director_plan']);p['qc_passed']=False;p['timing'].append('最后一声后眼神晚一点明白，仍保留总时长。')
        self.session.submit_plan('comedy',p,user_change='最后多留一点明白的时间');self.session.qc('comedy')
        with self.assertRaises(ValueError):validate_review(review,self.session.store.load('eval_comedy'))
    def test_review_records_cannot_be_overwritten(self):
        review=filled_review(self.doc);self.session.reviews.save(review,self.doc)
        with self.assertRaises(ValueError):self.session.reviews.save(review,self.doc)
    def test_no_actual_artifact_no_video_quality_claim(self):
        with self.assertRaises(ValueError):make_review(self.doc,'comedy','GENERATED_VIDEO')
        path=Path(self.tmp.name)/'fake.mp4';path.write_text('不是视频')
        with self.assertRaises(ValueError):make_review(self.doc,'comedy','GENERATED_VIDEO',str(path))
    def test_text_cannot_be_video_artifact(self):
        path=Path(self.tmp.name)/'notes.txt';path.write_text('好像很自然')
        with self.assertRaises(ValueError):make_review(self.doc,'comedy','GENERATED_VIDEO',str(path))
    def test_animatic_image_bound_to_content_hash(self):
        path=Path(self.tmp.name)/'frame.png';Image.new('RGB',(8,8),'blue').save(path)
        review=make_review(self.doc,'comedy','ANIMATIC',str(path));validate_review(review,self.doc)
        Image.new('RGB',(8,8),'red').save(path)
        with self.assertRaises(ValueError):validate_review(review,self.doc)
    def test_saved_human_problem_enters_failure_corpus(self):
        review=filled_review(self.doc);review['verdict']='NEEDS_REVISION'
        review['checks'][1].update({'score':1,'evidence':'合成测试：表情还有情绪标签感。','revision_request':'给嘴角从撑笑到僵住的过程。'})
        result=self.session.save_human_review(review)
        self.assertIsNotNone(result['failure_id'])
        record=self.session.corpus.summary(result['failure_id'])
        self.assertEqual(record['record']['criterion_ids'],['Q02'])
        self.assertIn('僵住',record['record']['human_change'])
        self.assertEqual(self.session.store.load('eval_comedy'),self.doc)
    def test_assigning_a_human_does_not_mean_evaluation_completed(self):
        review=make_review(self.doc,'comedy');review['reviewer_kind']='HUMAN';review['reviewer']='待评审的测试审核者'
        self.session.reviews.save(review,self.doc)
        ledger=self.session.ledger('comedy')
        self.assertEqual(ledger['human_quality_verdict'],'UNREVIEWED')
        self.assertEqual(ledger['completed_current_human_review_count'],0)
        self.assertFalse(ledger['real_video_evaluated'])
