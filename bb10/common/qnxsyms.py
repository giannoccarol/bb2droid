#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""List the dynamic symbols (defined and undefined) and, with --rel, the relocations of a QNX ARM
ELF file. Reads the dynamic segment, so it also works on files without section headers (such as
libraries copied out of a BB10 boot image).

Usage: qnxsyms.py <elf> [--rel]

One line per symbol: index, value, size, DEF or UND, type, name. The builds of the bb10/
components use it for an optional check that everything a program imports is exported by the
phone's stock libc.so.3 (kept outside the repository; default local/stock/libc.so.3, overridden
with BB2DROID_STOCK_LIBC, skipped when the file is absent)."""
import struct, sys
if len(sys.argv) < 2 or sys.argv[1].startswith('-'):
    sys.exit(__doc__)
D=open(sys.argv[1],'rb').read()
u32=lambda o: struct.unpack_from('<I',D,o)[0]; u16=lambda o: struct.unpack_from('<H',D,o)[0]
phoff,phes,phnum=u32(28),u16(42),u16(44)
loads=[];dyn=None
for i in range(phnum):
    t,off,va,pa,fsz,msz,fl,al=struct.unpack_from('<8I',D,phoff+i*phes)
    if t==1: loads.append((va,off,fsz))
    if t==2: dyn=off
def v2o(v):
    for va,off,fsz in loads:
        if va<=v<va+fsz: return off+v-va
dt={}
o=dyn
while True:
    tag,val=struct.unpack_from('<II',D,o);o+=8
    if tag==0:break
    if tag!=1: dt[tag]=val
st,sy=dt[5],dt[6]
def name(i):
    n=u32(v2o(sy)+16*i); o=v2o(st+n); return D[o:D.find(b'\0',o)].decode()
for i in range((st-sy)//16):
    n,val,sz,info,oth,shndx=struct.unpack_from('<IIIBBH',D,v2o(sy)+16*i)
    print('%3d %08x %5d %s %s %s'%(i,val,sz,'UND' if shndx==0 else 'DEF',{0:'NOTYPE',1:'OBJECT',2:'FUNC'}.get(info&15,str(info&15)),name(i)))
if '--rel' in sys.argv:
    for tr,ts in ((0x11,0x12),(0x17,2)):
        if tr in dt:
            for k in range(dt[ts]//8):
                ro,ri=struct.unpack_from('<II',D,v2o(dt[tr])+8*k)
                print('rel %08x type %d %s'%(ro,ri&0xff,name(ri>>8) if ri>>8 else '[%08x]'%u32(v2o(ro))))
