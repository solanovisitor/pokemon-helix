"""Reach the proof-ROM NOA move menu normally and retain its exact clone source."""
from pathlib import Path
from hashlib import sha256
import argparse
import importlib.util
import json
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
spec=importlib.util.spec_from_file_location('native_ai_source_routes',ROOT/'scripts/run-jev-e2e.py')
routes=importlib.util.module_from_spec(spec);spec.loader.exec_module(routes)


def same_capture_context(before,after):
    # Publication sequence, publication frame and its wire checksum advance
    # during an idle menu. Every gameplay/context/legality field must match.
    publication={'sequence','frame','wire_sha256'}
    return {k:v for k,v in before.items() if k not in publication}=={k:v for k,v in after.items() if k not in publication}


def bind_proof(manifest):
    if (manifest.get('test_only') is not True or manifest.get('exit_code')!=0
            or manifest.get('engine_fixture',{}).get('schema')!='helix-jev-native-player-ai-proof-v1'):
        raise ValueError('Wrong native AI proof build')
    game=Path(manifest['fixture_source_snapshot']).parent/'game'
    if not (game/'data/layouts/layouts.json').is_file():raise ValueError('Exact proof map sources missing')
    routes.e2e_paths.GAME=game


class SourceRun(routes.CoachRun):
    def __init__(self,directory):
        # The proof has fixture_source_snapshot, never a fabricated production
        # jev_source_snapshot alias or edited build manifest.
        routes.base.GenesisRun.__init__(self,directory)
        bind_proof(self.manifest)
        self.report_path=self.directory/'native-ai-source-report.json'
        if self.report_path.exists():
            self.report=json.loads(self.report_path.read_text())
            self.require(self.report['rom_sha256']==self.manifest['rom_sha256'] and self.report['seed']==self.seed,'Source report identity differs')
        self.report.update(suite='jev-native-ai-source',status='partial')

    def unarmed(self):
        observed=json.loads((self.directory/'jev-state.json').read_text())
        self.require(observed['native_ai_request']=='00'*16 and observed['native_ai_view']=='00'*124,
                     'Native AI probe must remain unarmed during ordinary source capture')

    def practice_offer(self):
        state=self.emu.state()
        self.require((state['group'],state['map'])==(2,5),'Practice source seed must be saved in the laboratory')
        self.require(self.record()['duel_wins']>0,'Practice requires a normally completed original duel')
        before=self.record()['raw']
        self.equipment((9,10),'DOWN')
        self.confirm_until(lambda s:self.task(s,'Task_HandleYesNoInput'),'separate practice offer')
        self.checkpoint('native-ai-source-practice-offer');self.press('A',frames=3,settle=180)
        self.confirm_until(lambda s:self.task(s,'Task_HandleMultichoiceInput'),'practice style menu')
        self.checkpoint('native-ai-source-tutor-style');self.press('A',frames=3,settle=60)
        self.confirm_until(lambda s:self.task(s,'Task_HandleYesNoInput'),'practice final confirmation')
        self.press('A',frames=3,settle=180)
        for _ in range(20):
            if self.emu.state()['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'):break
            self.press('A',frames=3,settle=180)
        self.emu.wait(lambda s:s['companion']['battle_input']&~1==self.symbol('HandleInputChooseAction'),description='practice source action menu')
        observed=json.loads((self.directory/'jev-state.json').read_text())
        self.require(observed['practice_view'][1:3]==[2,0],'Expected authenticated local tutor practice')
        self.require(self.record()['raw']==before,'Practice source changed original duel receipt')
        self.report['practice_source']={'style':0,'scope':'Local tutor opponent; player-native-AI probe remains unarmed.'}

    def source(self,founder,stage='continue-duel',label='noa-initial'):
        self.require(re.fullmatch('[a-zA-Z0-9_-]{1,64}',label) is not None,'Invalid source capture label')
        receipt_name='native-ai-capture.json' if label=='noa-initial' else label+'-capture.json'
        for name in (label+'.ss0',label+'-wire.json',receipt_name,'screenshots/'+label+'.png'):
            self.require(not (self.directory/name).exists(),'Source capture already exists; prepare a fresh run')
        if stage!='capture':self.boot_continue()
        self.require(self.emu.state()['helix']['recipe']==founder,'Seed founder differs from explicit --founder')
        self.family();self.unarmed()
        if stage=='continue-duel':self.duel();self.enter_moves()
        elif stage=='continue-practice':self.practice_offer();self.enter_moves()
        snapshot=self.coach_snapshot();self.require(snapshot['status']==1 and snapshot['founder']==founder,'No legal requested founder menu')
        self.unarmed();self.capture_clone(label);self.unarmed()
        wire=json.loads((self.directory/(label+'-wire.json')).read_text())
        from companion.jev_snapshot import decode_snapshot,public_state_hash
        captured=decode_snapshot(bytes.fromhex(wire['hex']))
        self.require(same_capture_context(snapshot,captured),'Public state changed while capturing source')
        receipt=json.loads((self.directory/'native-ai-source.json').read_text())
        self.require(receipt['rom_sha256']==self.manifest['rom_sha256'] and receipt['seed_sha256']==self.seed['sha256'],'Source receipt identity differs')
        self.require(sha256((self.directory/'native-ai-source-observer.lua').read_bytes()).hexdigest()==receipt['observer_sha256'],'Observer changed after preparation')
        receipt.update(founder=founder,source_stage=stage,capture_label=label,practice=self.report.get('practice_source'),snapshot_sha256=sha256((self.directory/(label+'.ss0')).read_bytes()).hexdigest(),
                       wire_hex=wire['hex'],snapshot_wire_sha256=sha256(bytes.fromhex(wire['hex'])).hexdigest(),public_snapshot_sha256=public_state_hash(captured))
        with (self.directory/receipt_name).open('x') as stream:stream.write(json.dumps(receipt,indent=2)+'\n')
        self.report.update(status='passed-state-assertions',visual_review='pending',capture=receipt);self.write_report()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path)
    p.add_argument('stage',choices=('continue-duel','continue-practice','capture'));p.add_argument('--founder',type=int,choices=(1,2),required=True)
    p.add_argument('--label',default='noa-initial',help='Fresh capture basename; existing files are never replaced')
    a=p.parse_args();r=SourceRun(a.directory)
    try:r.source(a.founder,a.stage,a.label)
    finally:r.emu.command('release');r.write_report()
