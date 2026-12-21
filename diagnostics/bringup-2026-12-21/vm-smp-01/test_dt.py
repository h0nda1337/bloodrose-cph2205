"""Static checks only. All mutations are private in-memory copies or temporary files here."""
from build_dt import (derive, tree, verify_delta, reference, pinned, MAP, cell, sha, HERE,
                      NAME, P, libfdt, require)
from study import (review, TARGET, cpu_proof, require_qmp)
import json


def run():
    baseline=review()
    before=reference()
    data,metadata=derive(4)
    require(data==pinned(HERE/NAME,TARGET),"Unreproducible 4-core DT")
    temp6,meta6=derive(6)
    require(len(verify_delta(before,temp6,6))==8,"Not a 6-core static tree")
    refused=[]
    def reject(name,fn,*args):
        try:
            fn(*args)
        except ValueError:
            refused.append(name)
        else:
            raise ValueError("Negative case accepted: "+name)
    def change(path,key,val):
        dt=libfdt.Fdt(data)
        dt.setprop(dt.path_offset(path),key,val)
        reject(path+"/"+key, verify_delta,before,bytes(dt.as_bytearray()),4)
    change("/cpus/cpu@2","phandle",cell(0x8003))
    change("/cpus/cpu@2","reg",cell(1))
    change("/cpus/cpu@3","enable-method",b"none\0")
    change(MAP+"/core3","cpu",cell(0x8006))
    change("/memory@40000000","reg",cell(0,0x40000000,3,0))
    change("/chosen/framebuffer@180000000","stride",cell(4096))
    change("/reserved-memory/panel@180000000","reg",cell(1,0x80000001,0,0x9f6000))
    change("/timer","interrupts",cell(1,0x0c,4,1,0xe,4,1,0xb,4,1,0xa,4))
    change("/psci","method",b"smc\0")
    reject("2-vCPU description",verify_delta,before,before,4)
    reject("6-vCPU description",verify_delta,before,temp6,4)
    mock=[{"cpu-index":i,"thread-id":500+i} for i in range(4)]
    require_qmp(mock,4)
    reject("QMP missing CPU",require_qmp,mock[:3],4)
    reject("QMP shared thread",require_qmp,mock[:3]+[mock[3]|{"thread-id":502}],4)
    reject("QMP duplicate CPU",require_qmp,mock[:3]+[mock[3]|{"cpu-index":2}],4)
    previous=(P/"guest-console.log").read_text(errors="replace")
    reject("2 core Linux reported for 4 core experiment",cpu_proof,previous,4)
    return {"reproduced":sha(data),"temporary_six_core_semantic_delta_only":meta6,
            "qmp_tests":"synthetic inputs only", "negative_tests":refused,"new_vm_started":False}


if __name__=="__main__":
    print(json.dumps(run(),indent=2))
