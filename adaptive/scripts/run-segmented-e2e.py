"""Ordinary-control qualification of finite multi-segment native episodes."""
from __future__ import annotations
import argparse
from dataclasses import asdict
import importlib.util
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
spec=importlib.util.spec_from_file_location('segmented_personalized',ROOT/'scripts/run-personalized-e2e.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)


class SegmentRun(base.PersonalizedRun):
    def __init__(self,directory,language='en'):
        super().__init__(directory,language)
        self.require(self.manifest.get('personalized_gameplay',{}).get('save_storage_version')==5,
                     'Segment qualification requires the exact HCS5 candidate')

    def continue_checkpoint(self,label):
        self.wait_menu('Task_HandleMultichoiceInput',label)
        start=self.symbols['HelixDynamic_NonSegmentLoop']
        end=self.symbols['HelixDynamic_RenderStep']
        self.require(start<=self.emu.state()['script']<end,
                     'Only a nonsegment checkpoint permits Continue project')
        self.select(0)

    def finish_segment(self,slot=0):
        """Follow the qualification episode's first real option, never a page row."""
        initial=self.storage().slots[slot]
        self.require(initial.status==1,'No active episode')
        for _ in range(33):
            current=self.storage().slots[slot]
            self.require(current.segment_ordinal==initial.segment_ordinal,'Unexpected segment replacement')
            if current.status==2:
                self.require(self.free(self.emu.state()),'Completed episode must release field controls')
                self.checkpoint('episode-completed');return
            payload=self.program(slot);op=payload[80+16*current.checkpoint]
            self.require(struct.unpack_from('<H',payload,4)[0]==2
                         and struct.unpack_from('<I',payload,76)[0]==current.segment_ordinal,'Exact QPG2 segment required')
            if op==6:
                # The native event detects an unsaved boundary and returns a save
                # instruction. This is not an END or a gameplay completion.
                for _ in range(8):
                    if self.free(self.emu.state()):break
                    self.require(not self.menu(self.emu.state()),'A boundary menu needs an explicit next-part decision')
                    self.checkpoint('segment-save-required');self.press('A',frames=3,settle=90)
                self.require(self.free(self.emu.state()) and self.storage().slots[slot].status==1,
                             'Boundary must pause the active episode')
                self.checkpoint('segment-boundary-paused');return
            script=self.emu.state()['script']
            if self.symbols['HelixDynamic_NonSegmentLoop']<=script<self.symbols['HelixDynamic_RenderStep']:
                self.continue_checkpoint('segment-checkpoint-continue')
            self.step(slot=slot,row=0,label='segment-'+str(current.segment_ordinal)+'-node-'+str(current.checkpoint))
        raise AssertionError('Segment exceeded its admitted32-node bound')

    def next_part(self,slot=0,site='lab',cancel=False,_pending_attempts=0):
        self.require(_pending_attempts<8,'Next segment stayed pending across eight reentries')
        before=self.storage();old=before.slots[slot]
        self.require(old.status==1 and before.mutation_revision==before.saved_mutation_revision,
                     'Save this active boundary before requesting its next segment')
        party=self.emu.state()['companion'];observed=self.observed()
        self.project(slot,site)
        payload=self.program(slot)
        self.require(payload[80+16*old.checkpoint]==6,'Next part is only available at NEXT_SEGMENT')
        self.wait_menu('Task_HandleMultichoiceInput','segment-next-part-menu')
        self.require(self.symbols['HelixDynamic_Loop']<=self.emu.state()['script']<self.symbols['HelixDynamic_NonSegmentLoop'],
                     'The native segment boundary menu is not open')
        self.select(0);self.emu.advance(180)
        if self.planning_pending():
            self.require(self.storage()==before,'Pending segment changed accepted native history')
            self.pending_reentry('segment-planning-pending')
            return self.next_part(slot,site,cancel,_pending_attempts+1)
        control=bytes.fromhex(self.observed()['successor'])
        self.require(struct.unpack_from('<I',control,12)[0]==2
                     and struct.unpack_from('<I',control,120)[0]==1,
                     'Segment proposal lacks a durable archive acknowledgement; refusing other confirmations')
        self.wait_menu('Task_HandleYesNoInput','segment-next-part-native-cost-review')
        self.press('B' if cancel else 'A',frames=3,settle=120)
        after=self.storage();new=after.slots[slot]
        if cancel:
            self.require(after==before and self.free(self.emu.state()),'Declining a segment changed accepted progress')
        else:
            self.require(new.instance_id==old.instance_id and new.serial==old.serial
                and new.revision==old.revision+1 and new.segment_ordinal==old.segment_ordinal+1
                and new.package_sha256!=old.package_sha256 and new.checkpoint==0
                and new.committed_effects==0 and new.status==1,'Segment approval did not install the exact next ordinal')
            self.require(after.next_serial==before.next_serial and after.slots[1-slot]==before.slots[1-slot]
                and after.archive_count==before.archive_count+1 and after.archive_head!=before.archive_head
                and after.mutation_revision==before.mutation_revision+1,'Segment approval changed unrelated native state')
            from companion.dynamic_history import decode_ring
            events=decode_ring(bytes.fromhex(self.observed()['history'])).events
            tail=[event for event in events if event.kind in (12,13)][-2:]
            self.require([(e.kind,e.segment_ordinal,e.node) for e in tail]==[(12,old.segment_ordinal,old.checkpoint),(13,new.segment_ordinal,0)],
                         'Native seal and acceptance do not identify their exact old/new segments')
        self.require(party==self.emu.state()['companion'] and observed['expedition']==self.observed()['expedition']
                     and observed['station']==self.observed()['station'],'Segment consent executed a gameplay effect')
        self.report.setdefault('segment_transitions',[]).append({'old':asdict(old),'new':asdict(new),
            'cancelled':cancel,'archive_head':after.archive_head,'archive_count':after.archive_count})
        self.checkpoint('segment-declined' if cancel else 'segment-accepted')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path);parser.add_argument('stage',choices=('finish','next'))
    parser.add_argument('--slot',type=int,choices=(0,1),default=0)
    parser.add_argument('--site',choices=('lab','post','training'),default='lab')
    parser.add_argument('--language',choices=('en','pt'),default='en');parser.add_argument('--cancel',action='store_true')
    args=parser.parse_args();run=SegmentRun(args.directory,args.language)
    try:
        if args.stage=='finish':run.finish_segment(args.slot)
        else:run.next_part(args.slot,args.site,args.cancel)
    except BaseException as error:
        run.report.setdefault('diagnostics',[]).append(str(error));run.write_report();raise
    finally:run.emu.command('release')

if __name__=='__main__':main()
