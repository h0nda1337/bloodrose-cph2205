"""Provide only missing user-zero directories in the newly mounted RAM guest.

Motorola vold (b53d676bf074530c5e458ebc3e370836483ed57a1de53f3f6588d7bf19256a63)
at 0x34320, 0x344e0, 0x347f4, 0x34880 prepares the per-user trees.
vold_prepare_subdirs (407a1e074bfafd23e69993588115839635720f6d14d307dd91b697dde6f1be8f)
at 0x11e9c and 0x12004 prepares the apexdata parent and active module directories.
Do not seed role, permission, credential or package files.
"""
from hashlib import sha256

ANCHOR=b'    restorecon /data/misc_ce\n'
ROOTS=(
    ('system/dropbox','0700 system system'),
    ('system_ce','0770 system system encryption=None'),
    ('system_de/0','0770 system system'),
    ('system_ce/0','0770 system system'),
)
PER_USER=(
    ('','01771 system misc'),
    ('/apexdata','0711 root root'),
    ('/apexdata/com.android.permission','0771 root system'),
)
DIRS=ROOTS+tuple(('misc_'+scope+'/0'+tail,attrs) for scope in ('de','ce') for tail,attrs in PER_USER)

def recipe():
    return ''.join(f'    mkdir /data/{name} {spec}\n    restorecon /data/{name}\n'
                   for name,spec in DIRS).encode('ascii')

def install(rc):
    if (rc.count(ANCHOR)!=1 or rc.count(b'    start installd\n')!=1 or
        not rc.index(ANCHOR)<rc.index(b'    mount none /data/misc_de /data_mirror/misc_de/null bind rec')<rc.index(b'    start installd\n') or
        any(b'mkdir /data/'+name.encode()+b' ' in rc for name,_ in DIRS)):
        raise ValueError('Unexpected user initialization')
    return rc.replace(ANCHOR,ANCHOR+recipe())
