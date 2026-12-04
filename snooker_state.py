"""Fernet encrypted storage; no plaintext tracking files."""
import json
from cryptography.fernet import Fernet, InvalidToken

def new_state():
    return {'schema':1,'prematch':{},'signals':{},'budget':{}}

def load(path,key):
    if not path.exists(): return new_state()
    try: result=json.loads(Fernet(key.encode()).decrypt(path.read_bytes()))
    except (InvalidToken,ValueError,TypeError) as e:
        raise RuntimeError('Encrypted state unavailable: do not overwrite') from e
    if not isinstance(result,dict) or result.get('schema')!=1 or not all(isinstance(result.get(k),dict) for k in ('prematch','signals','budget')):
        raise RuntimeError('Invalid encrypted state schema')
    return result

def save(path,key,state):
    data=Fernet(key.encode()).encrypt(json.dumps(state,separators=(',',':'),sort_keys=True).encode())
    tmp=path.with_suffix('.tmp')
    tmp.write_bytes(data)
    tmp.replace(path)
