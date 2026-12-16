"""Bounded offline Plan004 corpus + real-C campaign with reproducible metrics."""
from pathlib import Path
import argparse,json,sys
from hashlib import sha256
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.program_acceptance_support import host_metrics,native_campaign

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();output=args.output.resolve()
    if output.exists() and any(output.iterdir()):raise SystemExit('Use a new empty output directory; retained metrics are immutable.')
    output.mkdir(parents=True,exist_ok=True)
    with patch('socket.socket.connect',side_effect=AssertionError('External network forbidden in fixture acceptance')):
        corpus=host_metrics(output/'host');campaign=native_campaign(output/'native')
    sources=('scripts/run-program-acceptance.py','tests/program_acceptance_support.py',
             'tests/test_program_acceptance_campaign.py','tests/test_quest_program_acceptance_corpus.py',
             'tests/test_quest_program_director_backend.py','companion/quest_program_director_backend.py',
             'companion/quest_program_service.py','companion/quest_program_runtime.py','companion/project_preferences.py',
             'game_agents/quest_program.py','game_agents/quest_program_composition.py','uv.lock')
    result={'schema_version':1,'mode':'offline_sdk_and_host_compiled_C','host_corpus':corpus,'native_campaign':campaign,
        'host_source_sha256':{name:sha256((ROOT/name).read_bytes()).hexdigest() for name in sources},
        'limitations':['No emulator or physical flash acceptance','Native capability handlers are deterministic doubles in the campaign',
                       'No external provider quality or spending measurement','64 completions do not imply 64 distinct or ROM-played quests']}
    (output/'metrics.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    print(json.dumps({'metrics':str(output/'metrics.json'),'paired_contexts':corpus['paired_contexts'],
        'graphs':len(corpus['composed_graphs']),'followup_pairs':len(corpus['mechanically_distinct_followup_pairs']),
        'interpreter_interactions':campaign['interpreter_interactions'],'completed_instances':campaign['completed_instances']}))
if __name__=='__main__':main()
