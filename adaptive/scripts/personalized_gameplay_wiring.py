"""Reviewed event-site wiring for isolated personalized gameplay candidates."""
from pathlib import Path


def wire_resume_sites(game: Path):
    sites = {
        'helix_content_expansion.inc': (
            ('HelixContentExpansion_EventScript_Station::', 'lockall'),
            ('HelixContentExpansion_EventScript_Device::', 'lockall')),
        'helix_expedition.inc': (
            ('HelixExpedition_EventScript_Station::', 'lockall'),
            ('HelixExpedition_EventScript_Shelter::', 'lock'),
            ('HelixExpedition_EventScript_Exposure::', 'lock')),
    }
    for file, labels in sites.items():
        path=game/'data/scripts'/file
        text=path.read_text()
        for label, lock in labels:
            anchor=label+'\n\t'+lock+'\n'
            if text.count(anchor)!=1: raise ValueError('Equipment entry point differs: '+label)
            text=text.replace(anchor,anchor+'\tcall HelixDynamic_OfferResume\n')
        path.write_text(text)
    with (game/'data/specials.inc').open('a') as stream:
        for name in ('GetHelixDynamicActive','ShowHelixDynamicSlots','BufferHelixDynamicResume'):
            stream.write('\n\tdef_special '+name+'\n')
