"""Joint NPC/quest candidate generation over one reviewed native template.

Candidates are data, never game facts or installation authority. Fixture is the
zero-provider default. The optional Deep Agents adapter has one approved-context
tool and cannot mutate the game, accepted content, saves or private canon.
"""
from __future__ import annotations

from hashlib import sha256
from functools import lru_cache
import json
from pathlib import Path
import re
import time
import textwrap
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from game_agents.expansion_contract import validate_expansion, require
from game_agents.public_lore import validate_public_value
from genetics.batches import BatchQueue
from genetics.adventure_package import publish
from genetics.primers import canonical, digest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT/'data/expansions/helix-quiet-garden-v1.json'
GENERATOR_VERSION = 'helix-npc-quest-generator-v7'
LEGACY_GENERATOR_VERSION = 'helix-npc-quest-generator-v2'
PREVIOUS_GENERATOR_VERSION = 'helix-npc-quest-generator-v3'
# Frozen before the V19 cache-policy change; fixture examples repeat modulo 32.
# Only this reviewed V3 producer is readable, never a caller-supplied digest.
PREVIOUS_TEMPLATE_SHA256 = 'fab69779f6e33ac398440e931d1188c860ba02cffd10097584e0a4cb91251add'
PREVIOUS_PRODUCER_SHA256 = (
    '7603418fd4c24ead50e31449be2064a867baf9127c6cbd08a069330c197cf904',
    '1a4f0981aad9d24e011fdd25c443ac708333123953b5f614a0cc2e2d2298f4bb',
    '406a6a135feb6dd2c5daa2b3b05ce5e94855dbd4216d803accdfce0da7cb12ff',
    '695b75fbb88adbcad72a7095d0ee4dbda9ea488519617e0a0b322a465d06273f',
    '97934ac28b29b7e22172bc7a3ff775d0dda7c603001610652cb322888a238eeb',
    '45322b361791aef8cf0b2a5b16cc1d3082d5841072122b982c385e136861c400',
    '44450af8711444aca0f3be3b4e909ce2f5a6cd5a05a46577223696198f4b9006',
    '59091621524c03faeddaeac1cffb89828c01d0eeb394a024d286ab0c9d4219b9',
    '4fe8781affefcb32b88cb159c2dd7db319e0f34d077c2d0e174a8a612cc39b59',
    'a7852236e505907c11bdace96ac52c7d509b84b1d495a6f7f1690056e2435b5f',
    'f175bf5dfa9d561d76328857d300400c7defeb6c0031d6d5f5a02a89ce229441',
    'a9da4f0d904a43a724b84e82c40c48e37b7367b48a9c63fdeca8140694e11759',
    '3d8c46b75a008e91b5a598dbe106316f1bcec59bbbc9d79aac841f4d21f27763',
    '34676a569ba4c6ae6fc27892b00446fe5c18e194523121978afdc5be35ad0534',
    '5364a2ac85d058f04704e8b7425202ae401cd6fba655746148f3db78ce0b9f60',
    'a2c9be0aaf197ddb4b386b74b58fa02b5fa440be3548a66494dcda787b4973e0',
    'fe8222a471be9510e30af83657d9f4b0d520e5d3c85182b56d640aa6f700831a',
    '5eb5ee11c26ebb4308a9943e24cea2b958c568491fbf8179ea687bbc2c717c8a',
    '3b2983b483e8847b6864275500b7334e2fe51bd5ed692638a58c6e91ad46ae01',
    'df7d5911579f68d0326ae7d70599ada274088e2abd509617cf9e9023c3b8f639',
    '29f61155d2c88e7add219d1d17275f234e6848cf20ef6b4dcf03d3afe71d8e0e',
    '029c4baef3aa6e11b099a83e51a6067c20ab4fc802a3c1542965fa3d2fa23543',
    '4a83ff772a35c6409d3cb1cc7d039592fc397d62775832d7cb77112f81805ae6',
    '00056ede0765f2068af3038a938d56b166e3aa1662c886d76b3f74c99070ad37',
    'a8bd26edceaf618b0e6aa18197b8eced177fe2c0426cbf0c90d7d89b469da06b',
    '6970b3bf3bac73a237126e0578787215286d0a367792c8b48829176e3950090b',
    '5570488ad91ffc781c067a27ef812a95dd68535425bdc59c1534c6f6d2ba2c90',
    '031b95863a38c80351aa3c5023c7e009a55037e86215f7d232a792a7b6790281',
    '7fafd2e44508a724a89bcc82c53ecf3a7f9a6c8e9dde22c0ab9c971f01a17601',
    '698a65e594d13e2ec6661145b4f1b32abfc2c972d1c9169c04f0490b4add1227',
    'b3d9e768018ace591b7d8286b63e28e06dad4fab3c1994bcac4ad89ee3007f44',
    'c1b99fdca286f1f50f9190c4f013046bd4674fbecdaff9939ead18b5813f768c',
)
ACCENT_PREDECESSOR_VERSION = 'helix-npc-quest-generator-v4'
# Frozen V4 requests before the V19b native charmap extension.
ACCENT_PREDECESSOR_TEMPLATE_SHA256 = 'fab69779f6e33ac398440e931d1188c860ba02cffd10097584e0a4cb91251add'
ACCENT_PREDECESSOR_PRODUCER_SHA256 = (
    'bf7b83f700fca150a60342abd90124409e7345c09fa098dd0b1ffd3b726a63de',
    'b786463b1c7bac787ba53ef609a597e104358c2a7dab86f07fd4b1dc69a6f1f3',
    'caa0996d7daff83e35eb344338b76412a01a43426783ce41ab3e8b0e52a069dd',
    'bbeae4cfd0d2840637746d2db8d0084860f860a5f09aeb218c3e61839c9c787d',
    '25ee8120a194f85a9dd4ae286fcbae993b0823aa58d21b72d56779c9070487a6',
    '38d17e69daf1e80463e4ab2021358afbd636c2d9ad14e89b975986d908ec1d46',
    '27239e47107b789d14f3366d24a67f3773ed39b6ff40382911735ee4c5d8de82',
    'c17b1019a6cd63030bfc03841b0e28c2551f8b21bd467dfd17b713533135e03f',
    'c65291ead53b13d1e9e12ae7b1d15f7e2b7124de3bbd50692d388a2376f4ffbd',
    'e1b9b0360038b33d30e3464d59276e50bd18440346f263edad0932193cd3b91b',
    '42f024b913bdad059ca4932a94c9ec9cb643231eee432342de8ac2d0e42ee9f7',
    '4ba0ae87525b4335d85a5208778fea25c78ad06e38d45f6f8d9e80924a240cb7',
    '03e537c0fa706643fa8c1b600ed52dae36279e546460e650f31a34a20e552f66',
    'ed221e1b5e7faed29c82f60938af6d23d635aa8f6ed884e38eafa30073d51722',
    'd37c8b10c438cc32126e49ef558ff36b860a0ca5388e9c1365b1911a32658abe',
    'b14f2df3c7694b00f04355e807531fa2492ed37e1542ce3e608645669fc624a9',
    'dbc719aa99122d591cbfc0eb6e2efe4921f1450aedd86d54cf1729871897f354',
    '74acf6104ced7f7dab2ad831e27b54c379f6f585ce3ab47b0f3f0db26555e322',
    '6a0d5eaa68e9460e6da283777d4456a2b3c54375f3b13fc4a1d576f62c40c37f',
    'f340f615b1c8d696cafc0b544c4a35019beca5b1e61719d689e2dc4ef2acb492',
    'd6a85ea10e994483b655927822fc66d4ebe82aebc3d2f5d18af44295713c5ffc',
    '81e42c9f97e75abed838ba0224d61fbbb6d13b787c9700878c31569d7a6bf1a1',
    'ff712cb20a1833cffa3c1d5b61296f75c2f4fb42b90cfef5aea683a8b6399197',
    'b33de4509cf2afeb96c13e588b7176aa220661efed19ea74dfb327343d76c116',
    '3eb1c750b0c44e34eee906ff3800ef88a356a224fafa6e9eb6b0362c8a6a8229',
    '941258d95dabd479fc06f19baa5a7509be9097d5e7b31c77a2d995578578166e',
    '0216e2f5d9c66940101de544cf19040a702e4f25f7196f732d3d6e5f379120ce',
    'ff061495766125d1d02c31450c5a136f9f2a1ec7747d28f5612018f079f3fba8',
    'e2dd11b3b7abfdff6cf4c351b5eea2f0cdeb987234c0073c5444bb325467baa5',
    'c4369681f8c0cd54503ce9f369085ba49c968eea67877e5ab969e6996d68cac0',
    '353695931fc304ea9bc6ce35b4d7b53ca07c793b9aaf9bcf4c2b9a7e57760f30',
    '7924562222f2211f8690a515dfc57f132a619a042924278d9df5de094dc03329',
)
LOCALIZATION_PREDECESSOR_VERSION = 'helix-npc-quest-generator-v5'
# Frozen before the saved-language lookup hooks. V5 already admitted NFC accents.
LOCALIZATION_PREDECESSOR_TEMPLATE_SHA256 = 'fab69779f6e33ac398440e931d1188c860ba02cffd10097584e0a4cb91251add'
LOCALIZATION_PREDECESSOR_PRODUCER_SHA256 = (
    '645ceb0ef6e278247194d46ffedca6101c23ac8b0c1e1d7eadd40f36558245c4',
    '42ac73787a5713149197011e9e46e736dad508364bc206c554923b3e7a689487',
    'efc7eee996c097f44caccd90094c265086791788606029f33cca7f4ae3449168',
    'dc96ffcf001362bb7c00f0e813187864eaa20301eb1f6ea2bdc620ed978e5682',
    'c38f526dc17a6da54722ade007b52f7624d48e98336b2ca9da6a5d58066cb275',
    '5e3824fd6bd094309529c6e8b307c89d393fde10fad35be3d569a07deab798fb',
    'cce4e545b46ba82f82931a6c52bcfed112d08238f81725cd368589609ae94bb1',
    'b662922f89ed5f025854eff067ba6124492a6ba3bf604e75c91dcd08e815cdf3',
    '46e07e888f99d4c0244720f32e313224a6a357665945d8683612d4c81a109c76',
    '7e288c4b1925ed87af4eee7d35668f398c75b256b6a2ae6b4fb5cc9106a61be2',
    '74a964541b908bc70127c3b91ce54fe8517f5cb0c82b607f09be72a64ea49973',
    '622fbdcf6b4d915ce7bd5cb4cb5571f71a8db9f3ae52e34c25a72e3f54ef8d80',
    'c1d3dafbc4bc089c491ee04a78931580ca9b7baa41b35a6eecd733904f362691',
    'e9c1fc36ae8711e8b26ef7b76c90d58252bf0ee3466fc207737406826174eb6c',
    '61b98343c8a0f1c8c26d7d3d6a43f12be8f53c4fe09dd361fd3ef2f786a951f8',
    'e6250efa02430e0781851215ed3e71e6fbc219e150ff9431087a1c51da1ea28b',
    '866e7065557e87ef22a5c367bf61098a011f996c9916d7317a200bd7009c82e4',
    'f252bcfa497a684507e3b67de34ecf8698ced0f9c113e6fdef855a2d148ebe36',
    'a041af92bc5caf5dbd23477f175cbd55618f556797001ecee5a765ba88ce61ff',
    '1d13cf1551d20b5da12ff0bdd760dc3ed7c8b4d672fb3e98fd06279862b7ab92',
    'fdf541747b4f1fcd2c5cf3063684f4033dca91c93da2cf36ce3f4ac9804c20ee',
    'e50840c647b029851c45a9092eaa9f22a1edb8ba1385482e180dcc9200127e6c',
    '17e8cf80e5ee11840868ce4720c4c13527ff512f7a44fb12ee7641acb4bc8cdc',
    'df52adee8e7a4171c708de817d7b12f58030763c10d5ef5f41517642126f4904',
    '72bde9942d3e7b2bee0e1427c62e1a8819cd4ad764f185e5fe09fe36469964c6',
    'b39e6aab62550fc995c279b7535ac647e4c1866a17d278ca1a28ed1815edfa27',
    'd025a44ecd379b7f05200ac7f2aa7b86abea436c5c4ff18f4d22e523f7d191f6',
    '2bbe794712a1560a1db4bbfa08df4197f4ac987650f86967c577f2a8a24aa16b',
    '6bb93e2e0f5dcfded1c20d5eb74bcdbc4ec54cde10ad1ec3bd959d4bd9a60b7c',
    'ea06323dec2bc4739ace56a7f10476808da82caa13186099e7763aa754b7bd4b',
    '42bd0d6439edc68a2cb03d0eb67ac315a759f67018cc84e95b8b34205da57ccc',
    '19aab36fdb997d48511207e3a1844efeb0c28efa7d53719d78bb7fad918c94b2',
)
UI_COPY_PREDECESSOR_VERSION = 'helix-npc-quest-generator-v6'
# Exact V6 producer with the reviewed 391-entry table, frozen before V19h copy.
# Completed candidates retain accented bytes; unfinished work never migrates.
UI_COPY_PREDECESSOR_TEMPLATE_SHA256 = 'fab69779f6e33ac398440e931d1188c860ba02cffd10097584e0a4cb91251add'
UI_COPY_PREDECESSOR_PRODUCER_SHA256 = (
    '4d3de9fa06bd41815748c50c9cb507e218456d58cdf20dcec41417f5b8ec546b',
    'a9176cb1b3858e1a8e224e1bee51e3c3d8aee785666538774f1e4c3b963fb189',
    'be53f12de794c04c4c2995903fc5e76eda4a952c2c1861fe216ebd99c4a69cfa',
    '37b683ba174cc19664057ffb4c73e706a5b5ff19db1da1cf62cf4ae9ff9d58b0',
    '943764e9f613e6910d57549e2a98d59d07dcdb6b3671ae46fcf716d441bd1d68',
    'c504b9444c31ab157134829ce85014403422bd6c4e4252646edea131aaaf3859',
    'bfab9690f1a6ad86c2cc862588e1747929d3fb347ff3ac3019c4f5027f936e73',
    'c13e1913ea425738defdf5ebfacddc5544f85b78dd02b3a0e84b491425597990',
    'e15b0c73117779b648c90e654a878a137cf0f3c079e5354fb321911641cfbf64',
    'fc6e8740a00fb8cbac7ae70c57303c21d910f207891627e52f62398adf0f9fa3',
    'fa3bc198bd88783899cc75f779b395ba9b7634e68843e77b4798ee3193f0590b',
    '03e6430d814a19439bcb243f8fa1dbfaad3255d24bf0dbfcddd8391a1928c0bf',
    '371988cf838c5bef3e5cc52508341c18c5bdb7d783780ba7b301565b7c970058',
    '786e7a0ba1b5f9578d75ab3cfed155962b2409c1d161499bd56d66451043e09d',
    '2b545924ae00894cc5b509a82f7b510596de8cf9d8f4c19ceea06b4300ad7895',
    '72bed69f4f3b6dfc01587fd39d3834fc4056d6a5c277d4f688bd7b178f395874',
    'd5e31727e7649715fc825585a8bef5945a281a24ba9521695c014ec5f727d6e2',
    '8860c349e48aab244ddfc23fae629dc38e844129bf433f74ce0eb79e98be1a7e',
    '6e88570411d6b74081939d87099cfdc99ecf8bf25bbda41bc1e4359ac0f5155c',
    '3cbbc795d066e70dd1245820fb43eea9d94df1d1195909654367eab9294841a2',
    'c979dae660fea7a5d8e29179ad1683004ef73f5a1a348f35b56ec65c437569cd',
    '0aa2526626fc5e5f65b639a44ba8ec9f4b24f047b0bd781d5af8ba71adb3b7f7',
    '8e73b5269c92de002ae9a2d4cc1e20ade4579a565dde9bed5a5aa813f18e574b',
    '3b470e53982d84001e51361f91945b9fca505472d9a96c1e82dfc1dd1d218594',
    '6aa43d83b25dff260ae7d71e1dcd7c47339375831e879eeaf4c4d0b72c44027c',
    '50cfe41fa5a77b7a3f3ef263b34806a185fc8353a2d44a6eeb02d6cc5b594da9',
    '056fed9b89b19371a9f3a26f57242546a72f27833ef8cef1d92b5a09a5f7e63e',
    'a90000f2033b4ca76429779b662dc315785f57bab61703c046161094383b66df',
    '5affd2205687147a3a08455b31e5c32eb1111f4fa6be7c176cf4625602410f22',
    'ca92d877a4b3e3bd05304ecb433bdf00c3a38e8534bf02ae92e455d33e827996',
    '62489f6b47d6cbdc4412ffb5ce1c1f46c45923297c05e0598743cdc190ee33da',
    '52fd21dad01c133d479a9867746fa166af5c66c475b8ee8070ec5b61757c3072',
)
MAX_OUTPUT_BYTES = 32768
PORTUGUESE_GLYPHS = frozenset('ÀÁÂÇÉÊÃÓÔÚàáãçéêÕóôúõÍâí')
CONTEXT_CONSTRAINTS = (
    'Draft only; no past player actions.', 'Keep facts conditional on their evidence action.',
    'Only caretaker, observer and guide roles; no rewards or births.',
    'NAUTIL uses accepted paddle feet; FERRO uses accepted long legs.',
    'No invented powers, genes, art, personal data or private canon.',
    'Costs of both screens must remain explicit.',
)

@lru_cache(maxsize=1)
def _native_widths():
    font=(ROOT/'game/src/fonts.c').read_text()
    widths=[int(value) for value in re.findall(r'\d+',re.search(r'gFontNormalLatinGlyphWidths\[\] = \{(.*?)\};',font,re.S)[1])]
    chars={}
    for line in (ROOT/'game/charmap.txt').read_text().splitlines():
        match=re.match(r"'(.+)'\s*=\s*([0-9A-F]{2})\b",line)
        if match:chars[match[1].replace(r"\'","'")]=int(match[2],16)
    constants = {name: int(code, 16) for name, code in re.findall(
        r'^#define\s+(CHAR_\w+)\s+0x([0-9A-Fa-f]+)\b',
        (ROOT/'game/include/constants/characters.h').read_text(), re.M)}
    helper = (ROOT/'game/src/helix_font.c').read_text().split('const u16 *HelixLatinGlyph', 1)[0]
    aliases = {constants[name]: constants[base] for name, base in re.findall(
        r'case\s+(CHAR_\w+):\s*return\s+(CHAR_\w+);', helper)}
    return {char:widths[aliases.get(code, code)] for char,code in chars.items() if len(char)==1}


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True,
                              revalidate_instances='always')

    @model_validator(mode='before')
    @classmethod
    def public_content(cls, value):
        validate_public_value(value.model_dump() if isinstance(value, BaseModel) else value)
        return value

class Copy(Strict):
    en: str = Field(min_length=1, max_length=95)
    pt: str = Field(min_length=1, max_length=95)

    @model_validator(mode='after')
    def bounded_native_copy(self):
        for text in (self.en,self.pt):
            require(unicodedata.normalize('NFC', text) == text, 'native copy must use composed NFC characters')
            require(all(c == '\n' or 32 <= ord(c) < 127 or c in PORTUGUESE_GLYPHS for c in text),
                    'reviewed native Latin copy only')
            require(not any(c in text for c in '{}$\\'), 'text may not contain native controls or code')
            lines=text.split('\n')
            require(len(lines)<=3 and all(1<=len(line)<=32 for line in lines), 'native line/page budget')
            widths=_native_widths()
            require(all(all(c in widths for c in line) and sum(widths[c] for c in line)<=200 for line in lines), 'native font-width budget')
        return self

class Npc(Strict):
    role: Literal['guide','caretaker','observer']
    name: str = Field(pattern=r'^[A-Z][A-Z ]{1,9}$')
    motivation: Copy
    concern: Copy
    greeting: Copy
    after_bed_screen: Copy
    after_mouth_screen: Copy

class Statement(Strict):
    id: Literal['wet_leaves','channel_shape','wind_guess','water_guess','flow_test']
    kind: Literal['clue','hypothesis','confirmed_fact']
    evidence: Literal['inspect_bed','inspect_mouth','never_confirmed','observe']
    text: Copy

class DraftNarrative(Strict):
    title: Copy
    npcs: list[Npc] = Field(min_length=3,max_length=3)
    statements: list[Statement] = Field(min_length=5,max_length=5)
    bed_tradeoff: Copy
    mouth_tradeoff: Copy

    @model_validator(mode='after')
    def references(self):
        require({n.role for n in self.npcs} == {'guide','caretaker','observer'}, 'one NPC per reviewed role')
        require(len({n.name for n in self.npcs}) == 3, 'NPC names must differ')
        expected={'wet_leaves':('clue','inspect_bed'),'channel_shape':('clue','inspect_mouth'),
                  'wind_guess':('hypothesis','never_confirmed'),'water_guess':('hypothesis','never_confirmed'),
                  'flow_test':('confirmed_fact','observe')}
        require({s.id:(s.kind,s.evidence) for s in self.statements}==expected, 'clue/hypothesis/fact evidence mismatch')
        return self


class NpcVoice(Strict):
    role: Literal['guide','caretaker','observer']
    name: str = Field(pattern=r'^[A-Z][A-Z ]{1,9}$')
    motivation: Copy
    greeting: Copy

class JointProposal(Strict):
    """Small live result fits the adapter's per-response token budget."""
    title: Copy
    npcs: list[NpcVoice] = Field(min_length=3,max_length=3)

    @model_validator(mode='after')
    def unique_roles(self):
        require({npc.role for npc in self.npcs}=={'guide','caretaker','observer'},'one NPC per role')
        require(len({npc.name for npc in self.npcs})==3,'different NPC names required')
        return self


def _request_base(seed, mode, model, generator):
    require(type(seed) is int and 0<=seed<2**32, 'seed must be an unsigned 32-bit integer')
    require(mode in {'fixture','deepagents'}, 'unsupported generator mode')
    require((mode=='fixture' and model=='none') or (mode=='deepagents' and isinstance(model,str) and re.fullmatch(r'[A-Za-z0-9_.:/-]{1,160}',model) and model!='none'), 'explicit live model required')
    template=json.loads(TEMPLATE.read_text());validate_expansion(template)
    return {'schema_version':1,'generator':generator,'seed':seed,'mode':mode,'model':model,
            'template_sha256':digest(template),'template':'helix-quiet-garden-v1',
            'runtime_action':'none','private_context':'none',
            'max_agent_invocations':0 if mode=='fixture' else 1,
            'max_provider_invocations':0 if mode=='fixture' else 4,
            'max_output_tokens_per_call':0 if mode=='fixture' else 1200}


def _producer_fingerprint(seed, template_sha256):
    # Custom validators are not represented by JSON Schema. Bind their actual
    # source as well; only this digest, never local policy text, leaves the host.
    dependencies = ('game_agents/npc_quest_generator.py', 'game_agents/public_lore.py',
                    'companion/openrouter_policy.py',
                    'game_agents/expansion_contract.py', 'game_agents/deepagents_adapter.py',
                    'game/src/fonts.c', 'game/charmap.txt', 'game/src/helix_font.c',
                    'game/include/helix_font.h', 'game/include/constants/characters.h',
                    'game/src/text.c', 'game/src/helix_locale.c',
                    'game/include/helix_locale.h', 'game/src/helix_ui_locale.c',
                    'game/include/helix_ui_locale.h')
    return digest({'system_prompt': SYSTEM_PROMPT,
                   'proposal_schema': JointProposal.model_json_schema(),
                   'narrative_schema': DraftNarrative.model_json_schema(),
                   'context_constraints': list(CONTEXT_CONSTRAINTS),
                   'fixture_example': fixture_narrative(seed),
                   'template_sha256': template_sha256, 'max_output_bytes': MAX_OUTPUT_BYTES,
                   'dependencies': {name: sha256((ROOT/name).read_bytes()).hexdigest()
                                    for name in dependencies}})


def request(seed:int, *, mode='fixture', model='none'):
    """New work binds the complete local producer; recognized V2-V6 is read-only."""
    value = _request_base(seed, mode, model, GENERATOR_VERSION)
    value['producer_sha256'] = _producer_fingerprint(seed, value['template_sha256'])
    return value


def _legacy_message(version):
    number = str(version).rsplit('-', 1)[-1]
    return f'legacy {number} requests are read-only; create a new v7 queue'


def _validate_request(req, *, allow_legacy=False):
    require(isinstance(req, dict), 'request must be an object')
    version = req.get('generator')
    legacy = version in {LEGACY_GENERATOR_VERSION, PREVIOUS_GENERATOR_VERSION,
                         ACCENT_PREDECESSOR_VERSION, LOCALIZATION_PREDECESSOR_VERSION,
                         UI_COPY_PREDECESSOR_VERSION}
    require(not legacy or allow_legacy, _legacy_message(version))
    require({'seed', 'mode', 'model'} <= req.keys(), 'incomplete request')
    expected = (_request_base(req['seed'], req['mode'], req['model'], version)
                if legacy else request(req['seed'], mode=req['mode'], model=req['model']))
    if version == PREVIOUS_GENERATOR_VERSION:
        require(expected['template_sha256'] == PREVIOUS_TEMPLATE_SHA256, 'historical template drift')
        expected['producer_sha256'] = PREVIOUS_PRODUCER_SHA256[req['seed'] % 32]
    elif version == ACCENT_PREDECESSOR_VERSION:
        require(expected['template_sha256'] == ACCENT_PREDECESSOR_TEMPLATE_SHA256, 'historical template drift')
        expected['producer_sha256'] = ACCENT_PREDECESSOR_PRODUCER_SHA256[req['seed'] % 32]
    elif version == LOCALIZATION_PREDECESSOR_VERSION:
        require(expected['template_sha256'] == LOCALIZATION_PREDECESSOR_TEMPLATE_SHA256, 'historical template drift')
        expected['producer_sha256'] = LOCALIZATION_PREDECESSOR_PRODUCER_SHA256[req['seed'] % 32]
    elif version == UI_COPY_PREDECESSOR_VERSION:
        require(expected['template_sha256'] == UI_COPY_PREDECESSOR_TEMPLATE_SHA256, 'historical template drift')
        expected['producer_sha256'] = UI_COPY_PREDECESSOR_PRODUCER_SHA256[req['seed'] % 32]
    require(req == expected, 'request input drift')
    return legacy


def copy(en,pt):
    def wrap(text):return '\n'.join('\n'.join(textwrap.wrap(line,width=32)) for line in text.split('\n'))
    return {'en':wrap(en),'pt':wrap(pt)}


def fixture_narrative(seed):
    """Deterministic authored combinations, without pretending they are inference."""
    names=[('LIA','TOM','IVO'),('NINA','RUI','ANA'),('INES','CAIO','EVA'),('BIA','LEO','ADA')][seed%4]
    caretakers=[copy('Keep the seedlings safe.','Cuidar das mudas.'),copy('Keep the bed easy to reach.','Manter facil chegar ao canteiro.')]
    observers=[copy('Watch the water carry leaves.','Ver a agua levar folhas.'),copy('Keep a clear view of the bed.','Manter a vista do canteiro.')]
    npcs=[
        dict(role='caretaker',name=names[0],motivation=caretakers[(seed//4)%2],concern=copy('Leaves pile up by the roots.','Folhas se juntam nas raizes.'),greeting=copy('Wet leaves reach this bed.\nCan we compare both edges?','Folhas molhadas chegam aqui.\nVamos comparar as duas beiras?'),after_bed_screen=copy('The access stays simple.\nThe screen hides the water.','O acesso continua simples.\nA tela cobre a vista da agua.'),after_mouth_screen=copy('The bed stays in view.\nWe walk around the screen.','O canteiro continua a vista.\nContornamos a tela.')),
        dict(role='observer',name=names[1],motivation=observers[(seed//8)%2],concern=copy('A screen can hide drifting leaves.','Uma tela pode esconder folhas.'),greeting=copy('I want to compare the water.\nFirst inspect both edges.','Quero comparar a agua.\nVeja primeiro as duas beiras.'),after_bed_screen=copy('Visitors reach the bed easily.\nMy clear water view is gone.','E facil chegar ao canteiro.\nPerdi a vista da agua.'),after_mouth_screen=copy('I can still watch the bed.\nThe mouth takes a detour.','Ainda posso ver o canteiro.\nA entrada pede um desvio.')),
        dict(role='guide',name=names[2],motivation=copy('Keep a safe way home.','Manter um caminho de volta.'),concern=copy('Visitors need a clear return.','Visitantes precisam voltar.'),greeting=copy('Explore when you wish.\nI can guide you back.','Explore quando quiser.\nPosso guiar sua volta.'),after_bed_screen=copy('The return path stays open.','O caminho de volta fica livre.'),after_mouth_screen=copy('Go around the support.\nThe return path stays open.','Contorne o suporte.\nO caminho de volta fica livre.')),
    ]
    statements=[
        dict(id='wet_leaves',kind='clue',evidence='inspect_bed',text=copy('Wet leaves line the bed.\nTheir cause is still unknown.','Folhas molhadas na borda.\nA causa ainda e desconhecida.')),
        dict(id='channel_shape',kind='clue',evidence='inspect_mouth',text=copy('The channel reaches the bed.\nIts shape alone proves no flow.','O canal chega ao canteiro.\nSo a forma nao prova corrente.')),
        dict(id='wind_guess',kind='hypothesis',evidence='never_confirmed',text=copy('Maybe wind brought the leaves.','Talvez o vento trouxe as folhas.')),
        dict(id='water_guess',kind='hypothesis',evidence='never_confirmed',text=copy('Maybe water brought the leaves.','Talvez a agua trouxe as folhas.')),
        dict(id='flow_test',kind='confirmed_fact',evidence='observe',text=copy('This test leaf follows water.\nIt does not explain older leaves.','A folha do teste segue a agua.\nNao explica as folhas antigas.')),
    ]
    titles=[copy('The leaf and the channel','A folha e o canal'),copy('Two views of one garden','Duas vistas do jardim')]
    return DraftNarrative.model_validate(dict(title=titles[(seed//16)%2],npcs=npcs,statements=statements,
        bed_tradeoff=copy('Easy access; hidden water view.','Acesso facil; agua fora de vista.'),
        mouth_tradeoff=copy('Clear view; walk around a screen.','Vista livre; contorne a tela.'))).model_dump()


def approved_context(req):
    _validate_request(req)
    return {'request':req,'template':json.loads(TEMPLATE.read_text()),'example':fixture_narrative(req['seed']),
            'constraints':list(CONTEXT_CONSTRAINTS)}

SYSTEM_PROMPT = ('Generate one joint NPC and quest narrative draft for the supplied reviewed garden template. '
                 'Use only approved context. Output the exact structured schema. NPC interests must differ. '
                 'Keep clues, unconfirmed hypotheses and test-confirmed facts separate. Never claim a player acted. '
                 'The two tradeoffs and effects are fixed by the template. No new abilities, rewards, births, '
                 'quests, native code or map mutations. EN/PT native Latin text in composed NFC form; '
                 'use correct Portuguese accents from ÀÁÂÇÉÊÃÓÔÚàáãçéêÕóôúõÍâí, plus plain ASCII. '
                 'At most 32 characters per line, '
                 'three lines per message. This is an uninstalled candidate requiring narrative and native review.')


def assemble(req,narrative):
    _validate_request(req)
    narrative=DraftNarrative.model_validate(narrative).model_dump()
    template=json.loads(TEMPLATE.read_text())
    candidate={'schema_version':1,'kind':'helix-npc-quest-candidate','status':'draft','runtime_action':'none',
               'candidate_id':digest(req)[:24],'request':req,'narrative':narrative,
               'npc_bindings':{'guide':'return_target','caretaker':'lia','observer':'tom'},
               'quest_nodes':template['nodes'],'map_contract':template,
               'budget':{'maps':1,'npcs':3,'quest_nodes':7,'resolutions':2,'provider_invocations':req['max_provider_invocations'],
                         'agent_invocations':req['max_agent_invocations'],'max_output_tokens_per_call':req['max_output_tokens_per_call'],
                         'max_output_bytes':MAX_OUTPUT_BYTES},
               'review_required':['narrative_semantics','native_encoding','explicit_content_version','compiled_rom_mgba']}
    validate_candidate(candidate)
    return candidate


def validate_candidate(candidate):
    require(set(candidate)=={'schema_version','kind','status','runtime_action','candidate_id','request','narrative','npc_bindings','quest_nodes','map_contract','budget','review_required'}, 'unknown candidate fields')
    require(candidate['schema_version']==1 and candidate['kind']=='helix-npc-quest-candidate' and candidate['status']=='draft' and candidate['runtime_action']=='none', 'candidate has no release authority')
    req=candidate['request']
    legacy = _validate_request(req, allow_legacy=True)
    require(candidate['candidate_id']==digest(req)[:24], 'candidate/request identity mismatch')
    if legacy and req['generator'] not in {LOCALIZATION_PREDECESSOR_VERSION, UI_COPY_PREDECESSOR_VERSION}:
        require(json.dumps(candidate['narrative'], ensure_ascii=False).isascii(),
                'historical native copy must remain ASCII')
    DraftNarrative.model_validate(candidate['narrative'])
    template=json.loads(TEMPLATE.read_text())
    require(candidate['map_contract']==template and candidate['quest_nodes']==template['nodes'], 'unreviewed native map/quest topology or effects')
    validate_expansion(candidate['map_contract'])
    require(candidate['npc_bindings']=={'guide':'return_target','caretaker':'lia','observer':'tom'}, 'NPC connection mismatch')
    require(candidate['budget']=={'maps':1,'npcs':3,'quest_nodes':7,'resolutions':2,'provider_invocations':req['max_provider_invocations'],
                                  'agent_invocations':req['max_agent_invocations'],'max_output_tokens_per_call':req['max_output_tokens_per_call'],
                                  'max_output_bytes':MAX_OUTPUT_BYTES}, 'budget changed')
    require(candidate['review_required']==['narrative_semantics','native_encoding','explicit_content_version','compiled_rom_mgba'], 'review gates changed')
    require(len(canonical(candidate))<=MAX_OUTPUT_BYTES,'candidate byte budget exceeded')
    return digest(candidate)


def _publish(path,blob):
    # Same durable writer as accepted package staging: complete temp+fsync,
    # atomic no-replace link, fsync directory. Crash never exposes partial JSON.
    publish(path,blob)


class NpcQuestQueue(BatchQueue):
    """One joint job per directory; BatchQueue owns fenced leases and unknowns."""
    def __init__(self,path):super().__init__(path,max_workers=1)

    def plan(self,req):
        if _validate_request(req, allow_legacy=True):
            rows=self.db.execute('SELECT * FROM jobs').fetchall()
            require(len(rows)==1 and rows[0]['status']=='complete'
                    and rows[0]['id']==digest(req) and json.loads(rows[0]['payload'])==req,
                    _legacy_message(req['generator']))
            self._verify_result(rows[0], rows[0]['result_sha256'])
            return rows[0]['id']
        approved_context(req)
        identity=digest(req)
        with self.transaction():
            rows=self.db.execute('SELECT id,payload FROM jobs').fetchall()
            require(not rows or (len(rows)==1 and rows[0]['id']==identity and json.loads(rows[0]['payload'])==req),'new request needs a new queue')
            self.db.execute('INSERT OR IGNORE INTO jobs(id,adventure_id,owner_id,stage,payload,payload_sha256) VALUES(?,?,?,?,?,?)',(identity,identity,identity,'npc-quest',canonical(req).decode(),identity))
        return identity

    def claim(self,worker,*,stage=None,lease_seconds=900,now=None):
        # Refuse stale/legacy pending work before BatchQueue changes leases or
        # attempts, including callers which use the queue API directly.
        for row in self.db.execute("SELECT payload FROM jobs WHERE status!='complete'"):
            _validate_request(json.loads(row['payload']))
        return super().claim(worker,stage=stage,lease_seconds=lease_seconds,now=now)

    def begin_external(self,identity,token,request_sha256,*,now=None):
        now=self._time(now)
        with self.transaction():
            row=self._owned(identity,token,now)
            req=json.loads(row['payload'])
            require(req['mode']=='deepagents','fixture has zero provider budget')
            require(request_sha256==digest(approved_context(req)),'external approved-context digest mismatch')
            if row['status']=='running':return {'should_invoke':False,'status':'outcome_unknown'}
            spent=self.db.execute("SELECT COUNT(*) FROM events WHERE kind='external_started'").fetchone()[0]
            require(spent==0,'external invocation budget exhausted; no automatic retry')
            self.db.execute("UPDATE jobs SET status='running',request_sha256=? WHERE id=?",(request_sha256,identity))
            self._event(identity,'external_started',{'request_sha256':request_sha256},now)
            return {'should_invoke':True,'status':'outcome_unknown'}

    def _verify_result(self,row,result_sha256):
        req=json.loads(row['payload'])
        require(digest(req)==row['payload_sha256']==row['id'], 'frozen request checksum mismatch')
        legacy=_validate_request(req,allow_legacy=True)
        require(not legacy or row['status']=='complete', _legacy_message(req['generator']))
        blob=(self.path/'results'/(result_sha256+'.json')).read_bytes()
        data=json.loads(blob)
        require(sha256(blob).hexdigest()==result_sha256 and validate_candidate(data)==result_sha256,'candidate checksum mismatch')
        require(data['request']==json.loads(row['payload']),'candidate belongs to another request')
        return data

    def run(self,*,key=None):
        rows=self.db.execute('SELECT * FROM jobs').fetchall()
        require(len(rows)==1,'plan one joint NPC/quest request first')
        row=rows[0]
        if row['status']=='complete':
            return self._verify_result(row,row['result_sha256'])
        initial_req=json.loads(row['payload'])
        _validate_request(initial_req)
        if initial_req['mode']=='fixture':require(key is None,'fixture does not accept a credential')
        else:require(isinstance(key,str) and bool(key),'explicit provider credential required')
        claim=self.claim('npc-quest-worker',lease_seconds=180)
        require(claim is not None,'job active or external outcome unknown; explicit reconciliation required')
        req=claim['payload']
        if req['mode']=='fixture':
            require(key is None,'fixture does not accept a credential')
            narrative=fixture_narrative(req['seed'])
        else:
            require(isinstance(key,str) and bool(key),'explicit provider credential required')
            from game_agents.deepagents_adapter import invoke_candidate
            context=approved_context(req)
            grant=self.begin_external(claim['job_id'],claim['token'],digest(context))
            require(grant['should_invoke'],'external outcome is unknown')
            proposal=JointProposal.model_validate(invoke_candidate(context=context,schema=JointProposal,system_prompt=SYSTEM_PROMPT,model=req['model'],key=key)).model_dump()
            narrative=fixture_narrative(req['seed'])
            narrative['title']=proposal['title']
            for voice in proposal['npcs']:
                npc=next(npc for npc in narrative['npcs'] if npc['role']==voice['role'])
                npc.update(voice)
            narrative=DraftNarrative.model_validate(narrative).model_dump()
        candidate=assemble(req,narrative)
        checksum=validate_candidate(candidate)
        _publish(self.path/'results'/(checksum+'.json'),canonical(candidate))
        self.complete(claim['job_id'],claim['token'],checksum)
        return candidate


def export_candidate(candidate,directory):
    checksum=validate_candidate(candidate)
    directory=Path(directory)
    manifest={'schema_version':1,'status':'draft','runtime_action':'none','candidate_sha256':checksum,'candidate_id':candidate['candidate_id'],'generator':candidate['request']['generator']}
    if (directory/'manifest.json').exists():
        require(json.loads((directory/'manifest.json').read_bytes())==manifest,'immutable manifest conflict')
    _publish(directory/'candidate.json',canonical(candidate))
    _publish(directory/'manifest.json',canonical(manifest))
    return manifest
