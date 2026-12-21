"""The graphics bridge is the only role replaced relative to the chosen control."""
from pathlib import Path
from hashlib import sha256
import json
HERE = Path(__file__).resolve().parent
BOX = HERE/'private-01'
OLD = '137ca3ec388eddfb79d275bcc399f160dc71881fd113c34666bb3c285e6c9b99'
NEW = '046e6c9d2cfdf59ec1afa132f8fcd5d6501a8871feaace92e94c588f6ad40021'
PROOF = '2e263923ab9884c6ef7a6e994de0d997328a8de9e86e7b73aa6d63dd4b93f2be'
SIZE = 7057408

def pin(path, digest):
    if path.resolve(strict=True)!=path or not path.is_file() or path.stat().st_nlink!=1:
        raise ValueError('Missing or linked input')
    data = path.read_bytes()
    if sha256(data).hexdigest()!=digest:
        raise ValueError('Incorrect private volume pin for '+path.name)
    return data

def select(previous):
    role = previous[-1]
    if (tuple(v.name for v in previous)!=('system','system-ext','product','graphics','private-graphics')
        or role.sha!=OLD or role.size!=5775360 or role.witness!='surfaceflinger'):
        raise ValueError('Expected previous callback control')
    r = json.loads(pin(BOX/'verification.json',PROOF))
    if (r['baseline_sha256']!=OLD or r['image_sha256']!=NEW or r['image_bytes']!=SIZE
        or r['image']!=role.path.name or r['system_sha256']!=previous[0].sha
        or not (r['verified'] and r['comparison']['verified'] and r['guest_only'])
        or set(r['changes'])!={'client32.so','client64.so'} or len(r['server_methods'])!=60):
        raise ValueError('Wrong private overlay')
    img = BOX/r['image']
    if len(pin(img,NEW))!=SIZE:
        raise ValueError('Private overlay size')
    return (*previous[:-1], type(role)(role.name,img,SIZE,NEW,role.witness))
