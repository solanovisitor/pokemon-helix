"""Real C menu paging: all32 logical choices, localized navigation, no gameplay."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

PURE=r'''
#include <assert.h>
#include <stdint.h>
#include "helix_quest_choice_page.h"
int main(void) {
 unsigned count,page,row,seen;
 for(count=1;count<=32;count++) {
  seen=0;page=0;
  for(;;) {
   struct HqcPage v;uint32_t next=0xffffffff;
   assert(HqcPage(count,page,&v));assert(v.rows<=4 && v.choices>=1);
   assert(HqcSelect(count,page,127,&next)==127 && next==0xffffffff);
   for(row=0;row<v.choices;row++) {
    int id=HqcSelect(count,page,row,&next);assert(id==(int)(v.first+row) && next==page);
    assert(!(seen&(1u<<id)));seen|=1u<<id;
   }
   assert(HqcSelect(count,page,v.rows,&next)==HQC_INVALID);
   if(v.previous!=255) {assert(HqcSelect(count,page,v.previous,&next)==HQC_PAGE_CHANGED);assert(next==page-1);}
   if(v.next==255) break;
   assert(HqcSelect(count,page,v.next,&next)==HQC_PAGE_CHANGED);assert(next==page+1);page=next;
  }
  assert(seen==(count==32 ? 0xffffffff : (1u<<count)-1));
  {struct HqcPage v;assert(!HqcPage(count,page+1,&v));}
 }
 {struct HqcPage v={7,8,9,10,11};uint32_t p=9;
  assert(!HqcPage(0,0,&v) && v.first==7);assert(!HqcPage(33,0,&v));
  assert(!HqcPage(32,0xffffffff,&v));assert(!HqcPage(4,1,&v));assert(!HqcPage(1,0,0));
  assert(HqcSelect(4,0,-1,&p)==HQC_INVALID && p==9);assert(HqcSelect(4,0,0,0)==HQC_INVALID);}
 return 0;
}
'''
ADAPTER_HEAD=r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "helix_quest_choice_page.h"
#include "helix_quest_program.h"
typedef uint8_t u8;typedef uint32_t u32;typedef uint32_t bool32;
#define TRUE 1
#define FALSE 0
#define MULTI_BRINEY_ON_DEWFORD 7
#define DYNAMIC_TEXT(a,b) { (const u8 *)(a), (const u8 *)(b) }
struct MenuAction {const u8 *text;void *function;};
static struct HqpProgram sProgram;
static struct HqpCursor sCursor;
static struct MenuAction sChoices[4];
static uint16_t gSpecialVar_0x800A,gSpecialVar_Result;
static int bound=1;static unsigned shown,menus;
static bool32 CurrentProgramBound(void){return bound;}
static void DrawMultichoiceMenuInternal(u32 a,u32 b,u32 c,u32 d,u32 e,const struct MenuAction *m,u32 count)
{(void)a;(void)b;(void)c;(void)d;(void)e;(void)m;assert(count<=4);shown=count;++menus;}
'''
ADAPTER_CASES=r'''
int main(void) {
 unsigned i;
 struct HqpProgram before;
 sProgram.nodes[0].op=HQP_CHOICE;sProgram.nodes[0].choiceCount=32;
 for(i=0;i<32;i++){sProgram.choices[i].labelOffset=i*2;sProgram.text[i*2]=i+1;}
 before=sProgram;
 assert(DrawHelixDynamicChoicePage(&sProgram.nodes[0],0));assert(shown==3);assert(!strcmp((const char *)sChoices[2].text,"Next$"));
 gSpecialVar_Result=2;ResolveHelixDynamicChoice();assert(gSpecialVar_Result==99 && gSpecialVar_0x800A==1);
 assert(DrawHelixDynamicChoicePage(&sProgram.nodes[0],1));assert(shown==4);assert(!strcmp((const char *)sChoices[2].text,"Anterior$"));
 gSpecialVar_Result=2;ResolveHelixDynamicChoice();assert(gSpecialVar_Result==99 && !gSpecialVar_0x800A);
 gSpecialVar_0x800A=15;assert(DrawHelixDynamicChoicePage(&sProgram.nodes[0],0));assert(shown==3);
 gSpecialVar_Result=1;ResolveHelixDynamicChoice();assert(gSpecialVar_Result==31 && gSpecialVar_0x800A==15);
 assert(!memcmp(&before,&sProgram,sizeof(before)) && sCursor.node==0 && sCursor.status==0);
 gSpecialVar_Result=127;ResolveHelixDynamicChoice();assert(gSpecialVar_Result==127 && gSpecialVar_0x800A==15);
 gSpecialVar_Result=3;ResolveHelixDynamicChoice();assert(gSpecialVar_Result==127);
 gSpecialVar_0x800A=16;assert(!DrawHelixDynamicChoicePage(&sProgram.nodes[0],0));
 gSpecialVar_Result=0;ResolveHelixDynamicChoice();assert(gSpecialVar_Result==127);
 bound=0;gSpecialVar_0x800A=0;gSpecialVar_Result=0;ResolveHelixDynamicChoice();assert(gSpecialVar_Result==127);
 bound=1;sProgram.nodes[0].op=HQP_ACTION;gSpecialVar_Result=0;ResolveHelixDynamicChoice();assert(gSpecialVar_Result==127);
 return 0;
}
'''

class QuestChoicePageTests(unittest.TestCase):
    def compile_run(self,source):
        native=ROOT/'gameplay/native'
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp);(path/'test.c').write_text(source)
            # The program ABI header is shared by this adapter, including legacy layouts.
            command=[shutil.which('cc') or 'cc','-std=c11','-Wall','-Wextra','-Werror','-I'+str(native),str(path/'test.c'),str(native/'helix_quest_choice_page.c'),'-o',str(path/'test')]
            subprocess.run(command,check=True,capture_output=True,text=True);subprocess.run([str(path/'test')],check=True,capture_output=True,text=True)

    def test_every_logical_choice_forward_back_cancel_and_invalid_boundaries(self):self.compile_run(PURE)

    def test_actual_native_adapter_localizes_and_returns_choice31_without_state_effect(self):
        source=(ROOT/'gameplay/native/helix_dynamic.c').read_text()
        adapter=source[source.index('/* VAR_0x800A belongs'):source.index('void ShowHelixDynamicStep(void)')]
        self.compile_run(ADAPTER_HEAD+adapter+ADAPTER_CASES)

    def test_actual_event_navigation_repeats_menu_before_single_logical_input(self):
        lines=[line.strip() for line in (ROOT/'gameplay/native/helix_dynamic.inc').read_text().splitlines() if line.strip()]
        labels={line.rstrip(':'):i for i,line in enumerate(lines) if line.endswith(':')}
        for final_choice in (0,31,127):
            pos=labels['HelixDynamic_Choose'];result=0;inputs=[];shown=0
            resolved=iter((99,99,99,final_choice))
            values={'VAR_0x8006':65535,'VAR_0x8007':0}
            for _ in range(100):
                line=lines[pos];pos+=1
                if line.endswith(':') or line=='waitstate':continue
                if line=='special ShowHelixDynamicStep':
                    self.assertEqual(values['VAR_0x8007'],1)
                    shown+=1
                elif line=='special ResolveHelixDynamicChoice':result=next(resolved)
                elif line=='special AdvanceHelixDynamicStep':
                    inputs.append(values['VAR_0x8006']);break
                elif line.startswith('setvar '):
                    key,value=line[7:].split(', ');values[key]=int(value)
                elif line=='copyvar VAR_0x8006, VAR_RESULT':values['VAR_0x8006']=result
                elif line.startswith('goto_if_eq '):
                    key,value,label=line[11:].split(', ')
                    self.assertEqual(key,'VAR_RESULT')
                    if result==int(value):pos=labels[label]
                elif line.startswith('goto '):pos=labels[line[5:]]
                else:self.fail('Unexpected event command before gameplay input: '+line)
            else:self.fail('Menu event did not terminate')
            self.assertEqual(shown,4)
            self.assertEqual(inputs,[final_choice])

if __name__=='__main__':unittest.main()
