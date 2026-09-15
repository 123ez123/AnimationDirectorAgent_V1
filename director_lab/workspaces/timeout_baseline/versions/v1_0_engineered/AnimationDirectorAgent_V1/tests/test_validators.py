import unittest
from copy import deepcopy
from agent_core.validators import validate_no_bgm, validate_prompt_constraints, validate_duration, validate_schema, validate_timeline
from tests.support import plan


class TestValidators(unittest.TestCase):
    def test_no_bgm_required(self):
        validate_no_bgm(plan()['audio'])
        with self.assertRaises(ValueError):
            validate_no_bgm({'bgm': 'optional'})

    def test_prompt_forbids_bgm(self):
        validate_prompt_constraints(['禁止 BGM；禁止配乐；禁止背景音乐。'])
        with self.assertRaises(ValueError):
            validate_prompt_constraints(['禁止配乐'])

    def test_duration(self):
        for limit in [15, 30]:
            validate_duration(limit, limit)
            with self.assertRaises(ValueError):
                validate_duration(limit + 1, limit)

    def test_non_finite_and_bool_duration(self):
        for duration in [float('nan'), float('inf'), -1, 0, True, '12']:
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                validate_duration(duration, 30)

    def test_music_cannot_hide_in_audio(self):
        for channel in ['ambience', 'sfx']:
            for music in ['紧张背景音乐', '轻轻的旋律', 'background music', 'orchestral score']:
                audio = deepcopy(plan()['audio'])
                audio[channel] = [music]
                with self.subTest(channel=channel, music=music), self.assertRaises(ValueError):
                    validate_no_bgm(audio)

    def test_extra_audio_channel_rejected(self):
        audio = plan()['audio']
        audio['music'] = ['无']
        with self.assertRaises(ValueError):
            validate_no_bgm(audio)

    def test_dialogue_about_music_is_not_generated_music(self):
        audio = plan()['audio']
        audio['dialogue'] = ['小林：这里没有音乐。']
        validate_no_bgm(audio)

    def test_empty_motivation_schema_rejected(self):
        p = plan()
        p['shots'][0]['motivation'] = '  '
        with self.assertRaises(ValueError):
            validate_schema('director_plan', p)

    def test_extra_plan_field_rejected(self):
        p = plan()
        p['auto_approve'] = True
        with self.assertRaises(ValueError):
            validate_schema('director_plan', p)

    def test_timeline_errors(self):
        for mutation in ['gap', 'overlap', 'reverse', 'duplicate', 'short']:
            p = plan()
            if mutation == 'gap': p['shots'][1]['start_sec'] += 1
            if mutation == 'overlap': p['shots'][1]['start_sec'] -= 1
            if mutation == 'reverse': p['shots'][0]['end_sec'] = 0
            if mutation == 'duplicate': p['shots'][1]['shot_id'] = 'C1'
            if mutation == 'short': p['shots'][1]['end_sec'] = 11
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                validate_timeline(p['shots'], 12)
