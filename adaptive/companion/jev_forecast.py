"""Local fixed-format native forecast display service; no inference or emulator."""
from __future__ import annotations
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import struct

from .jev_coach import EngineCorpusIndex
from .jev_snapshot import decode_snapshot, public_state_hash, legal_candidates
from .jev_benchmark import load_verified_corpus

MAGIC=0x3143464A
LEASE_MAGIC=0x314C4346
REQUEST_SIZE=256
REPLY_SIZE=96
DESCRIPTOR=(MAGIC,1,256,96,16,56,252,92,48,50,52,0,0,0,0,0)
WIRE_LIMIT=1024


def fnv(raw):
    value=2166136261
    for byte in raw:value=((value^byte)*16777619)&0xffffffff
    return value


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':')).encode()


def verified_engine(build_manifest):
    path=Path(build_manifest).resolve()
    manifest=json.loads(path.read_bytes())
    for name,key in (('pokeemerald.gba','rom_sha256'),('pokeemerald.elf','elf_sha256')):
        artifact=Path(manifest['artifacts'][name]['path'])
        if sha256(artifact.read_bytes()).hexdigest()!=manifest[key]:raise ValueError('Forecast build artifact changed')
    source=path.parent.parent/'game'
    configs={str(p.relative_to(source)):sha256(p.read_bytes()).hexdigest() for p in sorted((source/'include/config').glob('*.h'))}
    if not configs:raise ValueError('Retained exact battle configuration missing')
    return {'rom_sha256':manifest['rom_sha256'],'elf_sha256':manifest['elf_sha256'],
            'source_sha256':manifest['source_identity_sha256'],
            'battle_config_sha256':sha256(json.dumps(configs,sort_keys=True).encode()).hexdigest()}


def load_index(paths,engine):
    # Every displayed sample retains ROM/ELF, source state, instrumentation and
    # raw endpoint/trace/image evidence; schema labels alone are insufficient.
    if len(paths)>8:raise ValueError('Too many retained engine corpora')
    for path in paths:
        manifest,raw,samples=load_verified_corpus(Path(path).parent)
        if Path(path).resolve()!=Path(path).parent.resolve()/'engine-corpus.json':
            raise ValueError('Use the retained collected corpus filename')
        if any(getattr(samples[0].engine,key)!=value for key,value in engine.items()):
            raise ValueError('Forecast corpus belongs to another engine')
    return EngineCorpusIndex(paths,engine)


def decode_request(raw):
    if type(raw) is not bytes or len(raw)!=REQUEST_SIZE:raise ValueError('Forecast request length')
    sequence,magic,version,size=struct.unpack_from('<IIHH',raw)
    if not sequence or sequence&1 or struct.unpack_from('<I',raw,252)[0]!=sequence or (magic,version,size)!=(MAGIC,1,REQUEST_SIZE):
        raise ValueError('Forecast request ABI or sequence')
    values=struct.unpack_from('<9I',raw,12)
    names=('request_id','published_frame','deadline_frame','battle_epoch','revision','state_hash','snapshot_sequence','session_tag','adapter_epoch')
    request=dict(zip(names,values))
    own,opponent,status,reserved=struct.unpack_from('<4H',raw,48)
    snapshot=decode_snapshot(raw[56:252])
    if (not request['request_id'] or not request['session_tag'] or not request['adapter_epoch']
            or not request['published_frame']<request['deadline_frame']<=request['published_frame']+30
            or status!=1 or reserved or snapshot['status']!=1 or own>=4 or opponent>=4
            or not snapshot['legal_mask']&(1<<own) or not snapshot['opponent_legal_mask']&(1<<opponent)
            or any(request[key]!=snapshot[key] for key in ('battle_epoch','revision','state_hash'))
            or request['snapshot_sequence']!=snapshot['sequence']
            or not snapshot['frame']<=request['published_frame']<=snapshot['frame']+2):
        raise ValueError('Forecast request context or legal action mismatch')
    return request|{'sequence':sequence,'self_slot':own,'opponent_slot':opponent,'snapshot':snapshot,
                    'request_sha256':sha256(raw).hexdigest()}


def encode_reply(request,index):
    raw=bytearray(REPLY_SIZE)
    struct.pack_into('<IIHH',raw,0,2,MAGIC,1,REPLY_SIZE)
    struct.pack_into('<8I',raw,12,*(request[k] for k in ('request_id','battle_epoch','revision','state_hash','snapshot_sequence','deadline_frame','session_tag','adapter_epoch')))
    struct.pack_into('<4H',raw,44,request['self_slot'],request['opponent_slot'],2,0)
    struct.pack_into('<I',raw,92,2)
    snapshot=request['snapshot']
    if not index.lookup(snapshot)['available']:return bytes(raw)
    key=(public_state_hash(snapshot),sha256(canonical(legal_candidates(snapshot))).hexdigest())
    entries=index.entries.get(key,[])
    if len(entries)!=1:return bytes(raw)
    report=next((r for r in entries[0]['conditions'] if r['action_id']==f'move:{request["self_slot"]}'
                 and r['opponent_action_assumption']==f'move:{request["opponent_slot"]}'),None)
    if report is None or not 1<=report['sample_size']<=256:return bytes(raw)
    count=[report['outcomes'][name]['count'] for name in ('neither','self_faints','opponent_faints','both_faint')]
    losses=[]
    for who,name in ((0,'self'),(1,'opponent')):
        minimum,maximum=report['hp_after_observed_range'][name]
        hp=snapshot['battlers'][who]['hp']
        if not 0<=minimum<=maximum<=hp:return bytes(raw)
        losses += [hp-maximum,hp-minimum]
    if sum(count)!=report['sample_size']:return bytes(raw)
    struct.pack_into('<10H',raw,48,1,report['sample_size'],*count,*losses)
    raw[68:84]=sha256(canonical({'corpus':entries[0]['corpus_sha256'],'conditional_report':report})).digest()[:16]
    return bytes(raw)


class ForecastServer:
    def __init__(self,build,index):
        if not re.fullmatch('[a-f0-9]{64}',build):raise ValueError('Forecast build identity')
        self.build,self.index=build,index
        self.active=None
        self.clear()
    def clear(self):
        self.transport=self.last_frame=self.last_sequence=None
        self.last_digest=None
        self.last_request=None
        self.delivered=set()
    def ingest(self,line):
        if type(line) is not bytes or not 0<len(line)<=WIRE_LIMIT or not line.endswith(b'\n') or b'\n' in line[:-1]:
            raise ValueError('Forecast wire framing')
        p=line[:-1].decode('ascii').split('|')
        if (len(p) not in (6,7) or p[0]!='JFC1' or p[1] not in ('REQUEST','IDLE') or p[2]!=self.build
                or not re.fullmatch('[a-f0-9]{32}',p[3]) or not re.fullmatch('[0-9]{1,10}',p[4])
                or not re.fullmatch('[0-9]{1,10}',p[5]) or p[1]=='IDLE' and len(p)!=6
                or p[1]=='REQUEST' and (len(p)!=7 or not re.fullmatch('[a-f0-9]{512}',p[6]))):
            raise ValueError('Forecast wire identity')
        epoch,frame=int(p[4]),int(p[5]);transport=(p[3],epoch)
        if (not 0<epoch<=0xffffffff or not 0<=frame<=0xffffffff or self.transport not in (None,transport)
                or self.last_frame is not None and frame<=self.last_frame):raise ValueError('Forecast transport rollback')
        self.transport,self.last_frame=transport,frame
        if p[1]=='IDLE':self.last_request=None;return None
        request=decode_request(bytes.fromhex(p[6]))
        if request['session_tag']!=fnv(p[3].encode()) or request['adapter_epoch']!=epoch:
            raise ValueError('Forecast native lease mismatch')
        if self.last_sequence is not None and (request['sequence']<self.last_sequence or
                request['sequence']==self.last_sequence and request['request_sha256']!=self.last_digest):
            raise ValueError('Forecast request sequence rollback or reused identity')
        self.last_sequence=request['sequence'];self.last_digest=request['request_sha256'];self.last_request=request
        identity=request['request_sha256']
        if identity in self.delivered:return None
        if len(self.delivered)>=128:raise ValueError('Forecast connection request bound')
        self.delivered.add(identity)
        reply=encode_reply(request,self.index)
        return f'JFC1|RESULT|{self.build}|{p[3]}|{epoch}|{reply.hex()}\n'.encode()
    async def connection(self,reader,writer):
        if self.active is not None:writer.close();await writer.wait_closed();return
        self.active=writer;self.clear()
        try:
            while True:
                line=await asyncio.wait_for(reader.readline(),1)
                if not line:break
                response=self.ingest(line)
                if response:writer.write(response);await asyncio.wait_for(writer.drain(),.25)
        except (TimeoutError,ValueError,UnicodeError,ConnectionError,asyncio.LimitOverrunError):pass
        finally:
            self.clear();self.active=None;writer.close()
            try:await writer.wait_closed()
            except ConnectionError:pass


async def run(args):
    engine=verified_engine(args.build_manifest)
    index=load_index(args.engine_corpus,engine)
    handler=ForecastServer(engine['rom_sha256'],index)
    server=await asyncio.start_server(handler.connection,'127.0.0.1',args.port,limit=WIRE_LIMIT)
    print(f'Native sampled forecast: loopback {args.port}; {len(args.engine_corpus)} retained corpora; no inference',flush=True)
    async with server:await server.serve_forever()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-manifest',required=True,type=Path)
    parser.add_argument('--engine-corpus',action='append',type=Path,default=[])
    parser.add_argument('--port',type=int,default=8794)
    args=parser.parse_args()
    if not 1024<=args.port<=65535:raise ValueError('Forecast loopback port')
    asyncio.run(run(args))


if __name__=='__main__':main()
