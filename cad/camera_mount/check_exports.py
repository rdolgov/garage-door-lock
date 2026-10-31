"""Cross-check saved STEP, inspector bounds and individual print meshes against source."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import argparse
from build123d import import_step
import trimesh

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
PARTS=('front_jaw','rear_jaw','lip_fit_gauge','pan_arm','pan_tilt_fork','rear_hinge','pod_base','pod_lid','housing_adapter','clip_receiver',
       'pushon_clip','pushon_clip_loose','pushon_clip_tight','fit72_loose','fit72_standard','fit72_tight',
       'fit53_53_0','fit53_52_6','fit53_52_2','clip53_53_0','clip53_52_6','clip53_52_2')
ASSEMBLIES=('mount_assembly','pod_assembly','parts_review','modular_bay','modular_exploded','pushon_assembly','pushon_separated','fit72_review','track53_assembly','fit53_review')

def bounds(shape):
    b=shape.bounding_box()
    return [[float(v) for v in b.min],[float(v) for v in b.max]]

def close(first,second,tol):
    return max(abs(a-b) for rowa,rowb in zip(first,second) for a,b in zip(rowa,rowb))<=tol

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('names',nargs='*',choices=PARTS+ASSEMBLIES)
    args=parser.parse_args()
    names=tuple(args.names) or PARTS+ASSEMBLIES
    rows=[]
    for name in names:
        spec=importlib.util.spec_from_file_location('export_check_'+name,HERE/(name+'.step.py'))
        module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        source=module.gen_step()
        saved=import_step(str(HERE/(name+'.step')))
        fact=json.loads((HERE/'reports'/(name+'-facts.json')).read_text())['tokens'][0]['summary']['bounds']
        source_bounds,step_bounds=bounds(source),bounds(saved)
        inspector_bounds=[fact['min'],fact['max']]
        assert close(source_bounds,step_bounds,1e-5),(name,'STEP/source mismatch',source_bounds,step_bounds)
        # Inspector GLB bounds follow tessellation, not exact analytic arc extrema.
        assert close(source_bounds,inspector_bounds,.04),(name,'inspector/source mismatch',source_bounds,inspector_bounds)
        row={'name':name,'source_step_bounds_match_0p00001mm':True,'inspector_bounds_match_0p04mm':True,'bounds_mm':step_bounds,'step_valid':saved.is_valid}
        assert saved.is_valid,(name,'invalid saved STEP')
        if name in PARTS:
            mesh=trimesh.load(str(HERE/(name+'.stl')),force='mesh')
            assert len(source.solids())==1 and source.volume>0 and abs(source_bounds[0][2])<1e-5,(name,'print orientation/solid')
            assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume>0,(name,'mesh topology')
            assert close(step_bounds,mesh.bounds.tolist(),.04),(name,'mesh bounds')
            row.update({'bed_z_mm':source_bounds[0][2],'stl_watertight':True,'stl_winding_consistent':True,'step_volume_mm3':saved.volume,'stl_volume_mm3':float(mesh.volume),'stl_faces':len(mesh.faces)})
        rows.append(row)
    hashes={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in HERE.iterdir() if path.suffix in ('.step','.py','.stl')}
    report={'ok':True,'models':rows,'sha256':hashes}
    report_name='export-cross-check-selected.json' if args.names else 'export-cross-check.json'
    (HERE/'reports'/report_name).write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'models':len(rows),'watertight_print_meshes':sum(name in PARTS for name in names),'bounds_mm':{row['name']:row['bounds_mm'] for row in rows}}))

if __name__=='__main__':
    main()
