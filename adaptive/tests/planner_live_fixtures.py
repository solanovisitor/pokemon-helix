"""Injected exact endpoint metadata; rates here are fictional test data."""
from dataclasses import replace
from contextlib import contextmanager
import json
import socket
from unittest.mock import patch
from companion.planner_live import PlannerLiveConfig

def config(**updates):
    return replace(PlannerLiveConfig('planner-test','test/explicit-model','injected-provider',
        32768,'1','2',3,'0.6'),**updates)

class Response:
    status_code=200
    def __init__(self,value):
        self.value=value;self.content=json.dumps(value).encode()
    def json(self):return self.value

class Http:
    def __init__(self,configuration=None):
        c=configuration or config()
        self.catalog={'data':{'id':c.model,'architecture':{'input_modalities':['text'],'output_modalities':['text']},
            'endpoints':[{'tag':c.provider,'context_length':32768,'status':0,
                'pricing':{'prompt':'0.000001','completion':'0.000002','request':'0','image':'0'}}]}}
        self.calls=[];self.closed=False;self.hook=lambda:None
    def get(self,url,**kwargs):
        self.calls.append(url);self.hook();return Response(self.catalog)
    def close(self):self.closed=True

@contextmanager
def deny_external_network():
    """Permit explicit loopback protocol tests; deny every external socket/DNS."""
    connect,connect_ex,resolve=socket.socket.connect,socket.socket.connect_ex,socket.getaddrinfo
    def allowed(address):
        if not isinstance(address,tuple) or address[0] not in ('127.0.0.1','::1','localhost'):
            raise AssertionError('external network forbidden in qualification tests')
    def checked_connect(sock,address):
        allowed(address);return connect(sock,address)
    def checked_connect_ex(sock,address):
        allowed(address);return connect_ex(sock,address)
    def checked_resolve(host,*args,**kwargs):
        allowed((host,0));return resolve(host,*args,**kwargs)
    with patch.object(socket.socket,'connect',new=checked_connect),patch.object(socket.socket,'connect_ex',new=checked_connect_ex),\
            patch.object(socket,'getaddrinfo',new=checked_resolve):
        yield
