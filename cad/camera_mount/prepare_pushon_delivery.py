"""Package 72 mm fit prototypes and compose local reviews from CAD snapshots."""
from pathlib import Path
import hashlib
import json
import zipfile
from PIL import Image, ImageDraw, ImageFont

HERE=Path(__file__).resolve().parent
REVIEW=HERE/'review'
PRINT_NAMES=('pushon_clip','pushon_clip_loose','pushon_clip_tight','fit72_loose','fit72_standard','fit72_tight','pod_base','pod_lid','housing_adapter')
ASSEMBLIES=('pushon_assembly','pushon_separated','fit72_review')

def latest(prefix):
    return sorted(REVIEW.glob(prefix+'*.png'))[-1]

def font(size):
    path=Path(r'C:\Windows\Fonts\segoeui.ttf')
    return ImageFont.truetype(str(path),size) if path.exists() else ImageFont.load_default()

def main():
    canvas=Image.new('RGB',(2400,1020),'#F1F5FA'); draw=ImageDraw.Draw(canvas)
    panels=[('pushon_assembly_iso_','Housing remains removable with two M4 screws'),
            ('pushon_clip_back_detail_','72 mm track-width prototype; 24 mm reach is provisional')]
    for i,(prefix,title) in enumerate(panels):
        im=Image.open(latest(prefix)).convert('RGB'); im.thumbnail((1200,940))
        canvas.paste(im,(i*1200+(1200-im.width)//2,(940-im.height)//2))
        draw.text((i*1200+24,960),title,font=font(23),fill='#172735')
    overview=REVIEW/'pushon-track72-overview.png'; canvas.save(overview)
    canvas=Image.new('RGB',(1800,950),'#F1F5FA'); draw=ImageDraw.Draw(canvas)
    names=PRINT_NAMES[:6]
    for i,name in enumerate(names):
        im=Image.open(latest(name+'_iso_')).convert('RGB'); im.thumbnail((600,425))
        x=(i%3)*600+(600-im.width)//2; y=(i//3)*475
        canvas.paste(im,(x,y)); draw.text(((i%3)*600+12,y+435),name,font=font(22),fill='#172735')
    contact=REVIEW/'pushon-track72-variants.png'; canvas.save(contact)
    files=[]
    for name in PRINT_NAMES+ASSEMBLIES:
        files += [HERE/(name+'.step.py'),HERE/(name+'.step')]
        if name in PRINT_NAMES:
            files.append(HERE/(name+'.stl'))
        for kind in ('facts','validate'):
            files.append(HERE/'reports'/(name+'-'+kind+'.json'))
        files += [latest(name+'_iso_'),latest(name+'_opposite_')]
    files += [latest('pushon_clip_back_detail_'),overview,contact]
    for name in ('pod_parts.py','modular_parts.py','pushon_parts.py','review_models.py','check_exports.py','prepare_pushon_delivery.py','PUSHON.md','MODULAR.md','BRIEF.md'):
        files.append(HERE/name)
    for name in ('pushon-fit.json','pushon-interface.json','pushon-cli-mates.json','pushon-export-cross-check.json','export-cross-check-selected.json'):
        files.append(HERE/'reports'/name)
    files += [p for p in (HERE/'vendor').iterdir() if p.is_file()]
    files=sorted(set(files)); assert all(p.is_file() for p in files)
    entries={str(Path('camera_mount')/p.relative_to(HERE)).replace('\\','/'):p.read_bytes() for p in files}
    entries['camera_mount/README.md']=(HERE/'PUSHON.md').read_bytes()
    entries['requirements-cad.txt']=(HERE.parent.parent/'requirements-cad.txt').read_bytes()
    entries['delivery-sha256.json']=json.dumps({name:hashlib.sha256(data).hexdigest() for name,data in entries.items()},indent=2).encode()
    destination=HERE.parent.parent/'garage-camera-pushon-track72-v3.zip'
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,data in sorted(entries.items()):
            archive.writestr(name,data)
    with zipfile.ZipFile(destination) as archive:
        assert archive.testzip() is None
    print(json.dumps({'archive':str(destination),'bytes':destination.stat().st_size,'entries':len(entries),'print_stls':len(PRINT_NAMES),'clip_variants':3,'fit_samples':3,'preview':str(overview)}))

if __name__=='__main__':
    main()
