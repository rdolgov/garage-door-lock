"""Package the checked local CAD and assemble contact sheets from CAD snapshots."""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile
from PIL import Image, ImageDraw

HERE=Path(__file__).resolve().parent
REVIEW=HERE/'review'
PARTS=('front_jaw','rear_jaw','lip_fit_gauge','pan_arm','pan_tilt_fork','rear_hinge','pod_base','pod_lid')

def latest(prefix):
    return sorted(REVIEW.glob(prefix+'*.png'))[-1]

def contact(suffix):
    w,h=600,490
    canvas=Image.new('RGB',(w*4,h*2),'#F1F5FA')
    draw=ImageDraw.Draw(canvas)
    for i,name in enumerate(PARTS):
        im=Image.open(latest(name+'_'+suffix+'_')).convert('RGB')
        im.thumbnail((w,h-35))
        x=(i%4)*w+(w-im.width)//2
        y=(i//4)*h
        canvas.paste(im,(x,y))
        draw.text(((i%4)*w+15,y+h-26),name+' / '+suffix,fill='#172735')
    path=REVIEW/('review-contact-'+suffix+'.png')
    canvas.save(path)
    return path

def main():
    contact('iso'); contact('bottom')
    canvas=Image.new('RGB',(2400,950),'#F1F5FA')
    draw=ImageDraw.Draw(canvas)
    for i,(prefix,label) in enumerate((('mount_assembly_iso_','Clamp and pivot — nominal flat-lip reference'),('camera-track-mount-front_','Camera front — dimension-based electronics envelopes'))):
        im=Image.open(latest(prefix)).convert('RGB'); im.thumbnail((1200,900))
        canvas.paste(im,(i*1200+(1200-im.width)//2,(900-im.height)//2))
        draw.text((i*1200+30,920),label,fill='#172735')
    canvas.save(REVIEW/'camera-track-mount-overview.png')
    # Summary of CLI checks already run; no redundant geometry rerun for documentation.
    (HERE/'reports'/'cli-mates.json').write_text(json.dumps({
        'arm_to_jaw':{'tool':'inspect align','moving':'#o1.1.3.1.f2','target':'#o1.1.1.f7','axis':'y','translation_mm':[0,0,0],'normal_dot':-1},
        'hinge_frame':{'tool':'inspect frame','selector':'#rear_pitch_hinge','translation_mm':[29,66,21.4],'local_x':[1,0,0],'local_y':[0,0,1],'local_z':[0,-1,0]}
    },indent=2))
    snapshots=[REVIEW/'camera-track-mount-overview.png',REVIEW/'review-contact-iso.png',REVIEW/'review-contact-bottom.png']
    for name in PARTS:
        snapshots += [latest(name+'_iso_'),latest(name+'_bottom_')]
    for name in ('mount_assembly','pod_assembly','parts_review'):
        snapshots += [latest(name+'_iso_'),latest(name+'_opposite_')]
    snapshots += [latest('camera-track-mount-front_')]
    files=[p for p in HERE.iterdir() if p.is_file() and (p.suffix in ('.py','.step') or p.name in ('README.md','BRIEF.md'))]
    files += [HERE/(name+'.stl') for name in PARTS]
    files += [p for folder in ('vendor','reports') for p in (HERE/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    files += snapshots
    files=sorted(set(files))
    manifest={str(p.relative_to(HERE)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    manifest_path=HERE/'delivery-sha256.json'
    manifest_path.write_text(json.dumps(manifest,indent=2))
    files.append(manifest_path)
    destination=HERE.parent.parent/'garage-camera-track-mount-v1.zip'
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path,Path('camera_mount')/path.relative_to(HERE))
        archive.write(HERE.parent.parent/'requirements-cad.txt','requirements-cad.txt')
    with zipfile.ZipFile(destination) as archive:
        assert archive.testzip() is None
        count=len(archive.infolist())
    print(json.dumps({'archive':str(destination),'files':count,'bytes':destination.stat().st_size,'print_stls':len(PARTS),'overview':str(REVIEW/'camera-track-mount-overview.png')}))

if __name__=='__main__':
    main()
