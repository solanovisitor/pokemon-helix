"""Loopback-only microphone panel. Raw audio never leaves via the browser."""
from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
import json
import secrets

from .protocol import ProtocolError
from .voice import VoiceController


PAGE_PT = r'''<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Helix · Conversa</title>
<style>body{background:#11162a;color:#eeedf5;font:18px monospace;max-width:650px;margin:7vh auto;padding:20px}
h1{color:#b89be3}button,input{font:inherit;padding:12px;margin:5px;background:#fff;color:#211b34;border:3px solid #5B358B}
button:disabled{opacity:.4}#status{color:#c4efd3}#mic{color:#ffcf81}#reply{min-height:70px;background:#1b2440;padding:20px}</style>
<h1>POKÉMON HELIX</h1><p>Conversa com o personagem no jogo</p>
<p id="mode">__MODE__</p><p>Abra a conversa na ROM. Segure o botão para falar por até 3 segundos.
O microfone só é aberto enquanto você fala. A resposta também aparece no jogo.</p>
<p id="status" role="status">Aguardando personagem…</p><p id="mic" role="status">Microfone desligado</p>
<button id="talk" disabled>Segure para falar</button><button id="cancel">Cancelar áudio</button>
<form id="typed"><input id="words" maxlength="400" placeholder="Ou escreva sua pergunta" aria-label="Sua pergunta">
<button id="send" disabled>Enviar</button></form><div id="reply"></div>
<script>
const token='__TOKEN__', status=document.querySelector('#status'), mic=document.querySelector('#mic');
const talk=document.querySelector('#talk'), send=document.querySelector('#send'), words=document.querySelector('#words');
const phases={waiting:'Aguardando',transcribing:'Transcrevendo',dialogue:'Preparando resposta',text_fallback:'Resposta em texto',awaiting_rom:'Enviando ao jogo',text_only:'Somente texto',synthesizing:'Preparando voz',playing:'Falando',complete:'Concluído'};
let state={}, capture=null, opening=false;
async function api(path, data){const r=await fetch(path,{method:data?'POST':'GET',headers:{'X-Helix-Token':token,'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined});if(!r.ok)throw Error('Conversa indisponível ou encerrada');return r.json()}
function wav(chunks, rate){let count=chunks.reduce((n,c)=>n+c.length,0), source=new Float32Array(count), offset=0;
for(const c of chunks){source.set(c,offset);offset+=c.length}let n=Math.min(48000,Math.floor(count*16000/rate));
if(!n)throw Error('Nenhum áudio capturado');let b=new ArrayBuffer(44+n*2),v=new DataView(b),p=0;
const str=s=>{for(const c of s)v.setUint8(p++,c.charCodeAt(0))};str('RIFF');v.setUint32(4,36+n*2,true);p=8;str('WAVEfmt ');
v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,16000,true);v.setUint32(28,32000,true);
v.setUint16(32,2,true);v.setUint16(34,16,true);p=36;str('data');v.setUint32(40,n*2,true);
for(let i=0;i<n;i++){const value=Math.max(-1,Math.min(1,source[Math.min(count-1,Math.floor(i*rate/16000))]));v.setInt16(44+i*2,value*(value<0?32768:32767),true)}
let binary='';for(const byte of new Uint8Array(b))binary+=String.fromCharCode(byte);return btoa(binary)}
async function stopCapture(submit){const c=capture;capture=null;opening=false;if(!c)return;
clearTimeout(c.timer);c.stream.getTracks().forEach(t=>t.stop());c.processor.disconnect();c.source.disconnect();await c.context.close();
mic.textContent='Microfone desligado';if(submit&&state.turn===c.turn){try{await api('/input',{turn:c.turn,audio:wav(c.chunks,c.rate)})}catch(e){status.textContent=e.message}}}
talk.onpointerdown=async e=>{e.preventDefault();if(capture||opening||!state.microphone_allowed||!state.turn||state.phase!=='waiting')return;
opening=true;const turn=state.turn;talk.setPointerCapture(e.pointerId);
try{const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true},video:false});
if(!opening||!state.microphone_allowed||turn!==state.turn){stream.getTracks().forEach(t=>t.stop());return}
const context=new AudioContext(),source=context.createMediaStreamSource(stream),processor=context.createScriptProcessor(4096,1,1);
const c={turn,stream,context,source,processor,chunks:[],rate:context.sampleRate};capture=c;opening=false;
processor.onaudioprocess=e=>{if(capture===c)c.chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)))};
source.connect(processor);processor.connect(context.destination);mic.textContent='● Microfone ligado';c.timer=setTimeout(()=>stopCapture(true),2900)
}catch(e){opening=false;mic.textContent='Microfone indisponível; use o texto'}};
talk.onpointerup=()=>stopCapture(true);talk.onpointercancel=()=>stopCapture(false);
document.querySelector('#cancel').onclick=async()=>{await stopCapture(false);if(state.turn)await api('/cancel',{turn:state.turn})};
document.querySelector('#typed').onsubmit=async e=>{e.preventDefault();if(!words.value.trim()||!state.turn)return;try{await api('/input',{turn:state.turn,text:words.value});words.value=''}catch(e){status.textContent=e.message}};
async function refresh(){try{const next=await api('/state');if(next.language&&next.language!==document.documentElement.lang){await stopCapture(false);location.reload();return}if(!next.microphone_allowed||state.turn!==next.turn||next.phase!=='waiting')await stopCapture(false);state=next;
const ready=state.active&&state.phase==='waiting'&&state.remaining>0;talk.disabled=!ready||!state.microphone_allowed;send.disabled=!ready;
if(!state.microphone_allowed)mic.textContent='Microfone desativado nas configurações; texto disponível';
status.textContent=state.active?'Personagem '+state.npc+' · '+(phases[state.phase]||phases.waiting)+' · '+state.remaining+' turnos restantes':'Aguardando personagem…';
document.querySelector('#reply').textContent=state.text||''}catch(e){await stopCapture(false);talk.disabled=send.disabled=true;status.textContent=e.message}}
setInterval(refresh,200);refresh();document.addEventListener('visibilitychange',()=>{if(document.hidden)stopCapture(false)});
addEventListener('pagehide',()=>{opening=false;if(capture)capture.stream.getTracks().forEach(t=>t.stop())});
</script></html>'''

# Same capture code and consent gates in both languages; only authored UI strings
# differ. A changed preference reloads this local page after stopping capture.
PAGE = PAGE_PT
for portuguese, english in (
    ('lang="pt-BR"', 'lang="en-US"'), ('Helix · Conversa', 'Helix · Conversation'),
    ('Conversa com o personagem no jogo', 'Talk with the character in your game'),
    ('Abra a conversa na ROM. Segure o botão para falar por até 3 segundos.', 'Start a conversation in the game. Hold the button to speak for up to 3 seconds.'),
    ('O microfone só é aberto enquanto você fala. A resposta também aparece no jogo.', 'The microphone is only open while you speak. The reply also appears in the game.'),
    ('Aguardando personagem…', 'Waiting for a character…'),
    ('Microfone desligado', 'Microphone off'), ('Segure para falar', 'Hold to speak'),
    ('Cancelar áudio', 'Cancel audio'), ('Ou escreva sua pergunta', 'Or type your question'),
    ('Sua pergunta', 'Your question'), ('Enviar', 'Send'),
    ('Conversa indisponível ou encerrada', 'Conversation unavailable or closed'),
    ('Nenhum áudio capturado', 'No audio recorded'), ('● Microfone ligado', '● Microphone on'),
    ('Microfone indisponível; use o texto', 'Microphone unavailable; use text'),
    ('Microfone desativado nas configurações; texto disponível', 'Microphone disabled in settings; text is available'),
    ('Personagem ', 'Character '), (' turnos restantes', ' turns left'),
    ('Aguardando', 'Waiting'), ('Transcrevendo', 'Transcribing'), ('Preparando resposta', 'Preparing reply'),
    ('Resposta em texto', 'Text reply'), ('Enviando ao jogo', 'Sending to game'), ('Somente texto', 'Text only'),
    ('Preparando voz', 'Preparing speech'), ('Falando', 'Speaking'), ('Concluído', 'Done'),
):
    PAGE = PAGE.replace(portuguese, english)


class VoicePanel:
    def __init__(self, controller: VoiceController, *, mode: str, port: int,
                 allow_microphone: bool | Callable[[], bool] = False,
                 language: str | Callable[[], str] = "en-US"):
        self.controller, self.mode, self.port = controller, mode, port
        self.allow_microphone = allow_microphone
        self.language = language
        self.token = secrets.token_hex(24)
        self.clients = 0

    def microphone_allowed(self) -> bool:
        try:
            allowed = self.allow_microphone() if callable(self.allow_microphone) else self.allow_microphone
            return allowed is True
        except Exception:
            return False

    def selected_language(self) -> str:
        try:
            language = self.language() if callable(self.language) else self.language
            return "pt-BR" if language == "pt-BR" else "en-US"
        except Exception:
            return "en-US"

    async def handle(self, reader, writer):
        if self.clients >= 4:
            writer.close()
            return
        self.clients += 1
        code, content_type, body = 400, "application/json", b'{"error":"request rejected"}'
        try:
            header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
            if len(header) > 8192:
                raise ProtocolError("header too large")
            lines = header.decode("ascii").split("\r\n")
            method, path, version = lines[0].split(" ")
            headers = {}
            for line in lines[1:]:
                if not line:
                    continue
                key, value = line.split(":", 1)
                key = key.lower()
                if key in headers:
                    raise ProtocolError("duplicate header")
                headers[key] = value.strip()
            origin = f"http://127.0.0.1:{self.port}"
            if headers.get("host") != f"127.0.0.1:{self.port}" or headers.get("origin", origin) != origin:
                raise ProtocolError("local panel origin required")
            if version != "HTTP/1.1" or "transfer-encoding" in headers:
                raise ProtocolError("unsupported HTTP framing")
            length = int(headers.get("content-length", "0"))
            if not 0 <= length <= 129000:
                raise ProtocolError("body too large")
            if method == "GET" and path == "/":
                portuguese = self.selected_language() == "pt-BR"
                if portuguese:
                    mode = ("Modo fixture: transcrição de exemplo e tom de teste; sem serviços externos."
                            if self.mode == "fixture" else "Modo live: áudio → Voa; fala aceita → ElevenLabs. Retenção conforme provedores revisados.")
                else:
                    mode = ("Fixture mode: sample transcript and test tone; no external services."
                            if self.mode == "fixture" else "Live mode: audio → Voa; accepted reply → ElevenLabs. Retention follows the reviewed providers.")
                body = (PAGE_PT if portuguese else PAGE).replace("__TOKEN__", self.token).replace("__MODE__", mode).encode()
                code, content_type = 200, "text/html; charset=utf-8"
            else:
                if not secrets.compare_digest(headers.get("x-helix-token", ""), self.token):
                    raise ProtocolError("panel token required")
                if method == "GET" and path == "/state":
                    result = {**self.controller.state(), "microphone_allowed": self.microphone_allowed(),
                              "language": self.selected_language()}
                elif method == "POST" and path in {"/input", "/cancel"}:
                    data = json.loads(await asyncio.wait_for(reader.readexactly(length), 2))
                    if not isinstance(data, dict) or not isinstance(data.get("turn"), str):
                        raise ProtocolError("turn required")
                    if path == "/cancel":
                        if set(data) != {"turn"} or data["turn"] != self.controller.state()["turn"]:
                            raise ProtocolError("voice turn expired")
                        self.controller.cancel()
                    elif set(data) == {"turn", "audio"}:
                        if not self.microphone_allowed():
                            raise ProtocolError("microphone is disabled")
                        self.controller.submit(data["turn"], audio=base64.b64decode(data["audio"], validate=True))
                    elif set(data) == {"turn", "text"}:
                        self.controller.submit(data["turn"], text=data["text"])
                    else:
                        raise ProtocolError("unsupported voice payload")
                    result = {"ok": True}
                else:
                    raise ProtocolError("unsupported panel operation")
                code, body = 200, json.dumps(result).encode()
        except Exception:
            pass  # Never reflect captured text, audio, tokens or upstream exceptions.
        try:
            writer.write(f"HTTP/1.1 {code} {'OK' if code == 200 else 'Bad Request'}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n".encode() + body)
            await writer.drain()
        finally:
            self.clients -= 1
            writer.close()
            await writer.wait_closed()

    async def serve(self):
        server = await asyncio.start_server(self.handle, "127.0.0.1", self.port, limit=8192)
        async with server:
            await server.serve_forever()
