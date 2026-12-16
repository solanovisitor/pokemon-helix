"""Execute the actual compiled-event source routes using bounded script doubles."""
from pathlib import Path
import importlib.util,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1]
def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/f'{name}.py')
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value

class InactiveWiringTests(unittest.TestCase):
    def fragment(self):
        with tempfile.TemporaryDirectory() as directory:
            game=Path(directory)
            for folder in ('src','data/scripts'):(game/folder).mkdir(parents=True)
            for name in ('helix_dynamic.c','helix_dynamic_successor.c'):
                (game/'src'/name).write_text((ROOT/'gameplay/native'/name).read_text())
            (game/'data/scripts/helix_dynamic.inc').write_text((ROOT/'gameplay/native/helix_dynamic.inc').read_text())
            (game/'data/specials.inc').write_text('')
            module('personalized_successor_wiring').wire_successors(game)
            module('personalized_inactive_wiring').wire_inactive(game)
            self.assertIn('HelixHistoryBusy() || HelixSuccessorBusy()', (game/'src/helix_dynamic.c').read_text())
            return (game/'data/scripts/helix_dynamic.inc').read_text()

    def run_route(self,action,answers):
        text=self.fragment();lines=[s.strip() for s in text.splitlines() if s.strip()]
        labels={line.rstrip(':'):index for index,line in enumerate(lines) if line.endswith(':')}
        pos=labels['HelixInactive_Begin'];values={'VAR_0x800A':action,'VAR_RESULT':0};calls=[];answers=iter(answers)
        for _ in range(160):
            line=lines[pos];pos+=1
            if line.endswith(':') or line in ('closemessage','releaseall'):continue
            if line=='end':return calls
            if line.startswith('special '):
                name=line.split()[1];calls.append(name)
                values['VAR_RESULT']=99 if name=='ShowHelixInactiveReviewMenu' else 0 if name=='CancelHelixInactive' else 1
            elif line=='waitstate' or line.startswith('msgbox ') and line.endswith('MSGBOX_YESNO'):
                values['VAR_RESULT']=next(answers)
            elif line.startswith('msgbox '):continue
            elif line.startswith('setvar '):
                key,value=line[7:].split(', ');values[key]=int(value)
            elif line.startswith('goto_if_'):
                op,args=line.split(' ',1);key,value,label=args.split(', ')
                rhs={'NO':0,'YES':1}.get(value,int(value) if value.isdigit() else None)
                match=values[key]==rhs if op=='goto_if_eq' else values[key]!=rhs
                if match:pos=labels[label]
            elif line.startswith('goto '):pos=labels[line[5:]]
            else:self.fail('unhandled actual command: '+line)
        self.fail('script did not terminate')

    def test_park_yes_calls_confirm_once_no_and_cancel_never_do(self):
        yes=self.run_route(1,[1,1]);no=self.run_route(1,[1,0]);failed=self.run_route(1,[0])
        self.assertEqual(yes.count('ConfirmHelixInactive'),1)
        self.assertNotIn('ConfirmHelixInactive',no+failed)
        self.assertIn('CancelHelixInactive',no)

    def test_restore_next_requires_second_verified_review_before_consent(self):
        next_yes=self.run_route(2,[1,1,1,0]);later=self.run_route(2,[1,127])
        self.assertEqual(next_yes.count('BeginHelixInactiveNext'),1)
        self.assertEqual(next_yes.count('BufferHelixInactiveReview'),2)
        self.assertEqual(next_yes.count('ConfirmHelixInactive'),1)
        self.assertNotIn('ConfirmHelixInactive',later)
