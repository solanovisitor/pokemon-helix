"""Summarize exact-engine two-turn preparation observations, never a forecast."""
from __future__ import annotations
from argparse import ArgumentParser, Namespace
import importlib.util
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
_spec=importlib.util.spec_from_file_location('r5_clone',ROOT/'scripts/run-jev-engine-corpus-r5.py')
clone=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(clone)


def analyze(directories,output):
 if output.exists():raise ValueError('New immutable report path required')
 states=[];binding=None;paired_seeds=None
 for directory in directories:
  manifest=json.loads((directory/'manifest.json').read_bytes())
  if manifest['purpose']!='value':raise ValueError('Only declared two-turn value jobs admitted')
  current=(manifest['rom_sha256'],manifest['elf_sha256'])
  if binding not in (None,current) or paired_seeds not in (None,manifest['seeds']):raise ValueError('Mixed builds or seeds')
  binding=current;paired_seeds=manifest['seeds']
  collected=clone.collect(Namespace(directory=directory))
  if not collected['passed']:raise ValueError('Incomplete native observations')
  rows=[]
  for index,job in enumerate(manifest['config']['jobs'],1):
   first,second=job['actions']
   if first['opponent_slot']!=3 or second['self_slot']!=0:raise ValueError('Different declared horizon')
   sample=json.loads((directory/f'sample-{index:04d}.json').read_bytes())
   one,two=sample['observations'];before=one['before'];after=two['after']
   rows.append({'seed':job['seed'],'player_opener_slot':first['self_slot'],'opponent_response_slot':second['opponent_slot'],
    'player_hp_lost':before['self']['hp']-after['self']['hp'],
    'opponent_hp_lost':before['opponent']['hp']-after['opponent']['hp'],
    'player_defense_delta':after['self']['stages'][2]-before['self']['stages'][2],
    'player_accuracy_delta':after['self']['stages'][6]-before['self']['stages'][6],
    'protect_pp_spent':before['self']['pp'][3]-after['self']['pp'][3],
    'harden_pp_spent':before['self']['pp'][2]-after['self']['pp'][2],
    'sample':clone.pin(directory/f'sample-{index:04d}.json')})
  assumptions=sorted({r['opponent_response_slot'] for r in rows});comparisons=[]
  actual={(r['opponent_response_slot'],r['player_opener_slot'],r['seed']) for r in rows}
  expected={(opponent,opener,seed) for opponent in assumptions for opener in range(4) for seed in paired_seeds}
  if actual!=expected or len(rows)!=len(expected):raise ValueError('Missing or duplicate paired alternative')
  for opponent in assumptions:
   group={(r['player_opener_slot'],r['seed']):r for r in rows if r['opponent_response_slot']==opponent}
   comparisons.append({'opponent_response_slot':opponent,
    'harden_vs_attack': [{'seed':seed,'player_hp_saved':group[0,seed]['player_hp_lost']-group[2,seed]['player_hp_lost'],
      'opponent_hp_loss_difference':group[2,seed]['opponent_hp_lost']-group[0,seed]['opponent_hp_lost'],
      'defense_stage_difference':group[2,seed]['player_defense_delta']-group[0,seed]['player_defense_delta']} for seed in paired_seeds],
    'protect_vs_attack':[{'seed':seed,'player_hp_saved':group[0,seed]['player_hp_lost']-group[3,seed]['player_hp_lost'],
      'extra_protect_pp_spent':group[3,seed]['protect_pp_spent']-group[0,seed]['protect_pp_spent']} for seed in paired_seeds]})
  states.append({'family':manifest['scenario_family'],'source':clone.pin(directory/'source.ss0'),
   'manifest':clone.pin(directory/'manifest.json'),'collection':clone.pin(directory/'collection.json'),
   'observations':rows,'paired_comparisons':comparisons})
 report={'schema':'helix-r5-two-turn-value-observations-v1','rom_sha256':binding[0],'elf_sha256':binding[1],
  'seeds':paired_seeds,'horizon_turns':2,'evaluation_only':True,'persistence_evidence':False,'forecast_available':False,
  'method':'All four legal player openers face rival Protect; next turn the player uses Tackle against each stated rival response with the same four initial seeds. HP and stages come only from the native engine.',
  'limitations':['Two turns and four seeds do not estimate win rate or general strategy strength.',
   'Do not mix conditional responses or assign them likelihoods.',
   'Paired initial seeds do not guarantee identical later RNG draws when action branches consume RNG differently; HP differences are observed sequence outcomes, not an isolated causal estimate of the Defense stage.',
   'Harden changes Defense; a rounded HP reduction is an observed result, not guaranteed by the stage increase.',
   'Visual approval is supplied separately; this report only validates native state observations.'],
  'analysis_script':clone.pin(Path(__file__)),'states':states}
 output.parent.mkdir(parents=True,exist_ok=True);clone.write_once(output,report);return report


if __name__=='__main__':
 parser=ArgumentParser(description=__doc__);parser.add_argument('--directories',nargs='+',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
 args=parser.parse_args();analyze(args.directories,args.output);print(args.output)
