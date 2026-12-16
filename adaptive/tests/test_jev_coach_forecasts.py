"""Synthetic corpus matching/UI-data checks; engine execution remains separate."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parent))
from test_jev_snapshot import wire, rehash
from test_jev_coach import BUILD, line
from companion.jev_coach import Coach, EngineCorpusIndex, parser
from companion.jev_snapshot import decode_snapshot, legal_candidates, public_state_hash, KNOWLEDGE_POLICY

ENGINE = {'rom_sha256': BUILD, 'elf_sha256': '2' * 64, 'source_sha256': '3' * 64}


def engine_corpus():
    snapshot = decode_snapshot(wire())
    candidates = legal_candidates(snapshot)
    context = {'session_id': 'test-session', 'save_branch_id': 'test-clone',
               'encounter_id': 'nautil-opening', 'scenario_family_id': 'nautil-fresh',
               'turn': snapshot['turn'], 'snapshot_sha256': '5' * 64,
               'public_state_sha256': public_state_hash(snapshot),
               'candidate_set_sha256': sha256(json.dumps(candidates, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
               'knowledge_policy': KNOWLEDGE_POLICY, 'legal_action_ids': [c['id'] for c in candidates]}
    samples = []
    for seed in (11, 22):
        samples.append({'engine': ENGINE | {'battle_config_sha256': '4' * 64, 'emulator_version': 'synthetic-test'},
                        'context': context, 'action_id': 'move:2', 'opponent_action_id': 'move:0',
                        'seed': seed, 'complete_turn': True, 'evidence_sha256': '8' * 64,
                        'self_hp_before': 20, 'self_hp_after': 15, 'self_max_hp': 20,
                        'opponent_hp_before': 20, 'opponent_hp_after': 0 if seed == 11 else 10, 'opponent_max_hp': 20})
    return {'schema_version': 'helix-jev-engine-corpus-v1', 'split': 'development',
            'samples': samples, 'forecasts': [{'fake_probability': 900}], 'evidence_inspection': 'synthetic fixture'}


class CoachForecastTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.coaches = []

    def tearDown(self):
        for coach in self.coaches:
            coach.service.close()
        self.temp.cleanup()

    def write(self, corpus=None, name='engine-corpus.json'):
        path = self.root / name
        path.write_text(json.dumps(corpus or engine_corpus()))
        return path

    def coach(self, paths=()):
        obj = Coach(BUILD, 'test-branch', self.root / ('coach-' + str(len(self.coaches))),
                    engine_corpora=paths, engine_identity=ENGINE)
        self.coaches.append(obj)
        return obj

    def test_exact_match_recomputes_conditions_from_samples(self):
        coach = self.coach([self.write()])
        coach.ingest(line())
        report = coach.view()['forecast']
        self.assertTrue(report['available'])
        self.assertEqual(report['method'], 'sampled_exact_engine')
        self.assertEqual(report['probability_status'], 'estimated_conditional_frequency')
        condition = report['conditions'][0]
        self.assertEqual(condition['action_id'], 'move:2')
        self.assertEqual(condition['opponent_action_assumption'], 'move:0')
        self.assertEqual(condition['sample_size'], 2)
        self.assertEqual(condition['seeds'], [11, 22])
        self.assertEqual(condition['outcomes']['opponent_faints']['frequency'], .5)
        self.assertEqual(condition['outcomes']['neither']['frequency'], .5)
        self.assertEqual(condition['opponent_name_en'], 'Tackle')
        self.assertEqual(condition['action_name_pt'], 'Confusão')
        self.assertNotIn('fake_probability', json.dumps(report))
        self.assertFalse(report['policy_uses_forecast'])

    def test_rom_elf_and_source_each_must_match(self):
        for key in ENGINE:
            corpus = engine_corpus()
            for sample in corpus['samples']:
                sample['engine'][key] = '9' * 64
            index = EngineCorpusIndex([self.write(corpus, key + '.json')], ENGINE)
            self.assertFalse(index.lookup(decode_snapshot(wire()))['available'])

    def test_exact_public_state_and_candidates_each_must_match(self):
        for key in ('public_state_sha256', 'candidate_set_sha256'):
            corpus = engine_corpus()
            for sample in corpus['samples']:
                sample['context'][key] = '9' * 64
            index = EngineCorpusIndex([self.write(corpus, key + '.json')], ENGINE)
            self.assertFalse(index.lookup(decode_snapshot(wire()))['available'])

    def test_changed_hp_or_pp_hides_previous_condition(self):
        index = EngineCorpusIndex([self.write()], ENGINE)
        for mode in ('hp', 'pp'):
            raw = wire()
            if mode == 'hp':
                struct.pack_into('<H', raw, 66, 19)
            else:
                raw[90] = 0
                raw[50] = raw[114] = 11
            rehash(raw)
            self.assertFalse(index.lookup(decode_snapshot(raw))['available'])

    def test_changed_session_and_frame_are_not_tactical_state(self):
        index = EngineCorpusIndex([self.write()], ENGINE)
        raw = wire()
        struct.pack_into('<I', raw, 12, 9)
        struct.pack_into('<I', raw, 20, 300)
        self.assertTrue(index.lookup(decode_snapshot(raw))['available'])

    def test_missing_and_ambiguous_samples_stay_unavailable(self):
        self.assertFalse(EngineCorpusIndex([], None).lookup(decode_snapshot(wire()))['available'])
        first = self.write()
        second_corpus = engine_corpus()
        for sample in second_corpus['samples']:
            sample['context']['snapshot_sha256'] = '9' * 64
        second = self.write(second_corpus, 'other.json')
        self.assertFalse(EngineCorpusIndex([first, second], ENGINE).lookup(decode_snapshot(wire()))['available'])
        self.assertTrue(EngineCorpusIndex([first, first], ENGINE).lookup(decode_snapshot(wire()))['available'])

    def test_wrong_policy_and_legal_set_cannot_match_by_hash_alone(self):
        for change in ({'knowledge_policy': 'secret-policy'}, {'legal_action_ids': ['move:2']}):
            corpus = engine_corpus()
            for sample in corpus['samples']:
                sample['context'].update(change)
            self.assertFalse(EngineCorpusIndex([self.write(corpus)], ENGINE).lookup(decode_snapshot(wire()))['available'])

    def test_expired_state_and_confusion_clear_forecast(self):
        coach = self.coach([self.write()])
        coach.ingest(line())
        coach.received -= 1
        self.assertFalse(coach.view()['available'])
        self.assertIsNone(coach.snapshot)
        raw = wire()
        raw[176] = 1
        rehash(raw)
        self.assertFalse(coach.engine_corpus.lookup(decode_snapshot(raw))['available'])

    def test_seeds_and_clone_context_never_enter_decision_request(self):
        coach = self.coach([self.write()])
        coach.ingest(line())
        payload = json.dumps(coach.request.provider_payload('fixture'))
        for field in ('seed', 'seeds', 'evidence_sha256', 'reference_snapshot_sha256', 'test-clone', 'native_opponent_choice'):
            self.assertNotIn('"' + field + '"', payload)
        self.assertIn('shares REVA', payload)
        self.assertIn('remain', (Path(__file__).parents[1] / 'companion/jev_coach.html').read_text())

    def test_malformed_nonfinite_duplicate_or_partial_samples_refused(self):
        for mode in ('partial', 'duplicate', 'extra'):
            corpus = engine_corpus()
            if mode == 'partial':
                corpus['samples'][0]['complete_turn'] = False
            elif mode == 'duplicate':
                corpus['samples'].append(deepcopy(corpus['samples'][0]))
            else:
                corpus['samples'][0]['rng_future'] = 123
            with self.assertRaises(ValueError):
                EngineCorpusIndex([self.write(corpus)], ENGINE)
        path = self.write()
        path.write_text(path.read_text().replace('900', 'NaN'))
        with self.assertRaises(ValueError):
            EngineCorpusIndex([path], ENGINE)

    def test_explicit_cli_option_and_build_binding_required(self):
        args = parser().parse_args(['--build-manifest', 'b.json', '--save-branch', 'test', '--output', 'out',
                                    '--engine-corpus', 'a.json', '--engine-corpus', 'b.json'])
        self.assertEqual(args.engine_corpus, [Path('a.json'), Path('b.json')])
        with self.assertRaises(ValueError):
            EngineCorpusIndex([self.write()], None)
        with self.assertRaises(ValueError):
            Coach(BUILD, 'test', self.root / 'bad', engine_identity=ENGINE | {'rom_sha256': '9' * 64})


if __name__ == '__main__':
    unittest.main()

class CoachDOMTests(unittest.TestCase):
    def test_render_actual_view_forecasts_languages_and_expiration(self):
        import shutil
        import subprocess
        node = shutil.which('node')
        if node is None:
            self.skipTest('Node required for browser DOM contract')
        root = Path(__file__).resolve().parents[1]
        source = (root / 'companion/jev_coach.html').read_text().split('<script>', 1)[1].split('</script>', 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            corpus = path / 'engine.json'
            corpus.write_text(json.dumps(engine_corpus()))
            coach = Coach(BUILD, 'test', path / 'coach', engine_corpora=[corpus], engine_identity=ENGINE)
            try:
                coach.ingest(line())
                view = coach.view()
            finally:
                coach.service.close()
            fixture = r'''
const assert=require('assert');
class Element {
 constructor(){this.children=[];this.hidden=false;this.value='';this.selected=false;this._text=''}
 set textContent(v){this._text=v;this.children=[]}
 get textContent(){return this._text+this.children.map(e=>e.textContent).join('')}
 append(e){this.children.push(e)}
 replaceChildren(){this.children=[];this._text=''}
}
const elements={};
const document={documentElement:{lang:'en'},getElementById:(id)=>elements[id]??=(new Element()),createElement:()=>new Element()};
const setInterval=()=>{},fetch=()=>new Promise(()=>{});
'''
            checks = r'''
render(state);lastState=state;
assert.equal(elements.actions.children.length,4);
assert(elements.actions.textContent.includes('Confusion'));
assert.equal(elements.advice.textContent,'Confusion');
assert.equal(elements.forecastPanel.hidden,false);
assert.equal(elements.forecastRows.children.length,1);
assert(elements.forecastRows.textContent.includes('50.0%'));
assert(elements.seeds.textContent.includes('11, 22'));
assert(elements.tutorial.textContent.includes('openly shares'));
elements.lang.onclick();
assert(elements.actions.textContent.includes('Confusão'));
assert.equal(elements.advice.textContent,'Confusão');
assert(elements.forecast.textContent.includes('mesma ROM'));
render({available:false});
assert.equal(elements.actions.children.length,0);
assert.equal(elements.forecastPanel.hidden,true);
assert.equal(elements.forecastRows.children.length,0);
assert(elements.advice.textContent.includes('vencido'));
const replay={available:true,source:'fixture',exercise_id:'practice:tutor',exercise_name_en:'Tutor',exercise_name_pt:'Tutor',explanation_en:'Paired samples, uncertainty remains.',explanation_pt:'Amostras pareadas, há incerteza.',manual_access_en:'Talk to NOA.',manual_access_pt:'Fale com NOA.'};
render({available:false,replay});
assert.equal(elements.replayDetails.hidden,false);assert(elements.replayAdvice.textContent.includes('incerteza'));
elements.replayDetails.onclick();assert.equal(elements.replayAccess.hidden,false);
render({available:false,replay});assert.equal(elements.replayAccess.hidden,false);
render({available:false});assert.equal(elements.replayDetails.hidden,true);assert.equal(elements.replayAccess.hidden,true);

'''
            script = path / 'dom-test.js'
            script.write_text(fixture + source + '\nconst state=' + json.dumps(view) + ';\n' + checks)
            result = subprocess.run([node,str(script)],capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

class CoachStartupEvidenceTests(unittest.TestCase):
    def test_cli_rejects_changed_retained_evidence_before_service_or_sockets(self):
        import asyncio
        from unittest.mock import patch,AsyncMock
        from companion.jev_coach import run
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            manifest={'rom_sha256':'','elf_sha256':'','source_identity_sha256':'3'*64,'artifacts':{}}
            for name,key in (('pokeemerald.gba','rom_sha256'),('pokeemerald.elf','elf_sha256')):
                path=root/name;path.write_bytes(name.encode());manifest[key]=sha256(path.read_bytes()).hexdigest()
                manifest['artifacts'][name]={'path':str(path)}
            build=root/'build.json';build.write_text(json.dumps(manifest))
            args=parser().parse_args(['--build-manifest',str(build),'--save-branch','proof','--output',str(root/'out'),
                                      '--engine-corpus',str(root/'engine-corpus.json')])
            with patch('companion.jev_forecast.verified_engine',return_value=ENGINE), \
                 patch('companion.jev_forecast.load_index',side_effect=ValueError('native evidence changed')) as verifier, \
                 patch('companion.jev_coach.Coach') as coach, \
                 patch('asyncio.start_server',new_callable=AsyncMock) as sockets:
                with self.assertRaisesRegex(ValueError,'native evidence changed'):asyncio.run(run(args))
                verifier.assert_called_once_with(args.engine_corpus,ENGINE)
                coach.assert_not_called();sockets.assert_not_called()
