"""Controller must not turn unavailable segment feedback into an unrelated YES."""
import importlib.util
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('test_segmented_route',ROOT/'scripts/run-segmented-e2e.py')
route=importlib.util.module_from_spec(spec);spec.loader.exec_module(route)


class SegmentedControllerTests(unittest.TestCase):
    def runner(self):
        run=object.__new__(route.SegmentRun);run.emu=Mock();run.emu.state.return_value={'companion':{},'script':120}
        old=SimpleNamespace(status=1,checkpoint=4)
        run.storage=lambda:SimpleNamespace(slots=(old,),mutation_revision=8,saved_mutation_revision=8)
        payload=bytearray(2384);payload[80+16*4]=6;run.program=lambda slot:bytes(payload)
        run.project=Mock();run.wait_menu=Mock();run.select=Mock();run.press=Mock();run.planning_pending=lambda:False
        run.symbols={'HelixDynamic_Loop':100,'HelixDynamic_NonSegmentLoop':150,'HelixDynamic_RenderStep':200}
        run.require=lambda condition,message:None if condition else self.fail_condition(message)
        run.observed=lambda:{'successor':bytes(128).hex()}
        return run

    @staticmethod
    def fail_condition(message):raise AssertionError(message)

    def test_unsaved_boundary_refuses_before_any_controller_input(self):
        run=self.runner();state=run.storage();state.saved_mutation_revision=7;run.storage=lambda:state
        with self.assertRaisesRegex(AssertionError,'Save this active boundary'):run.next_part()
        run.project.assert_not_called();run.select.assert_not_called();run.press.assert_not_called()

    def test_other_checkpoint_menu_cannot_request_segment(self):
        run=self.runner();run.emu.state.return_value={'companion':{},'script':160}
        with self.assertRaisesRegex(AssertionError,'boundary menu'):run.next_part()
        run.select.assert_not_called();run.press.assert_not_called()

    def test_ready_without_archive_ack_or_unavailable_cannot_advance_confirmation(self):
        for state,ack in ((2,0),(3,1),(6,0)):
            with self.subTest(state=state,ack=ack):
                run=self.runner();control=bytearray(128);struct.pack_into('<I',control,12,state);struct.pack_into('<I',control,120,ack)
                run.observed=lambda:{'successor':control.hex()}
                with self.assertRaisesRegex(AssertionError,'durable archive acknowledgement'):run.next_part()
                run.select.assert_called_once_with(0);run.press.assert_not_called()
                run.wait_menu.assert_called_once_with('Task_HandleMultichoiceInput','segment-next-part-menu')

    def text_runner(self):
        run=object.__new__(route.SegmentRun)
        selected=SimpleNamespace(instance_id='one',serial=1,revision=2,package_sha256='pin',
                                 segment_ordinal=1,checkpoint=11,status=1)
        current=SimpleNamespace(**vars(selected));run.storage=lambda:SimpleNamespace(slots=(current,))
        run.emu=Mock();run.emu.state.return_value={};run.menu=lambda state:False;run.free=lambda state:False
        run.require=lambda condition,message:None if condition else self.fail_condition(message)
        run.press=Mock()
        return run,selected,current

    def test_text_reveal_retries_until_cursor_changes_without_confirming_next_choice(self):
        run,selected,current=self.text_runner()
        def press(*args,**kwargs):
            if run.press.call_count==2:current.checkpoint=12
        run.press.side_effect=press
        run.advance_text_node(selected,0)
        self.assertEqual(run.press.call_count,2)

    def test_text_retry_refuses_an_unrelated_menu(self):
        run,selected,current=self.text_runner();run.menu=lambda state:True
        with self.assertRaisesRegex(AssertionError,'opened a choice'):run.advance_text_node(selected,0)
        run.press.assert_not_called()

    def test_text_retry_refuses_replaced_package(self):
        run,selected,current=self.text_runner();current.package_sha256='other'
        with self.assertRaisesRegex(AssertionError,'accepted identity'):run.advance_text_node(selected,0)
        run.press.assert_not_called()

if __name__=='__main__':unittest.main()
