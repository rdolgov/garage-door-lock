"""Create a focused modular-bay bundle without the superseded track jaws."""
from pathlib import Path
import hashlib
import json
import zipfile
from PIL import Image, ImageDraw, ImageFont

HERE=Path(__file__).resolve().parent
REVIEW=HERE/'review'
NAMES=('pod_base','pod_lid','housing_adapter','clip_receiver','modular_bay','modular_exploded')
PRINT_NAMES=NAMES[:4]

def latest(prefix):
    return sorted(REVIEW.glob(prefix+'*.png'))[-1]

def main():
    canvas=Image.new('RGB',(2400,1020),'#F1F5FA')
    draw=ImageDraw.Draw(canvas)
    font_path=Path(r'C:\Windows\Fonts\segoeui.ttf')
    font=ImageFont.truetype(str(font_path),25) if font_path.exists() else ImageFont.load_default()
    for i,(name,title) in enumerate((('modular_bay','Closed housing: two external M4 screws'),('modular_exploded','Separate cover, housing, adapter and clip receiver'))):
        im=Image.open(latest(name+'_iso_')).convert('RGB'); im.thumbnail((1200,940))
        canvas.paste(im,(i*1200+(1200-im.width)//2,(940-im.height)//2))
        draw.text((i*1200+30,960),title,font=font,fill='#172735')
    preview=REVIEW/'modular-housing-overview.png'
    canvas.save(preview)
    files=[]
    for name in NAMES:
        files += [HERE/(name+'.step.py'),HERE/(name+'.step')]
        if name in PRINT_NAMES:
            files.append(HERE/(name+'.stl'))
        for kind in ('facts','validate'):
            files.append(HERE/'reports'/(name+'-'+kind+'.json'))
        files += [latest(name+'_iso_'),latest(name+'_opposite_')]
    for name in ('pod_parts.py','modular_parts.py','review_models.py','check_exports.py','verify_modular_mates.py','prepare_modular_delivery.py','MODULAR.md','BRIEF.md'):
        files.append(HERE/name)
    for name in ('modular-fit.json','modular-pod-fit.json','modular-cli-mates.json','export-cross-check-selected.json'):
        files.append(HERE/'reports'/name)
    files += [p for p in (HERE/'vendor').iterdir() if p.is_file()]
    files.append(preview)
    files=sorted(set(files))
    assert all(p.is_file() for p in files),'missing required CAD/report file'
    entries={str(Path('camera_mount')/p.relative_to(HERE)).replace('\\','/'):p.read_bytes() for p in files}
    entries['camera_mount/README.md']=(HERE/'MODULAR.md').read_bytes()
    entries['requirements-cad.txt']=(HERE.parent.parent/'requirements-cad.txt').read_bytes()
    hashes={name:hashlib.sha256(data).hexdigest() for name,data in entries.items()}
    entries['delivery-sha256.json']=json.dumps(hashes,indent=2).encode()
    destination=HERE.parent.parent/'garage-camera-modular-bay-v2.zip'
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,data in sorted(entries.items()):
            archive.writestr(name,data)
    with zipfile.ZipFile(destination) as archive:
        assert archive.testzip() is None
    print(json.dumps({'archive':str(destination),'bytes':destination.stat().st_size,'entries':len(entries),'print_stls':len(PRINT_NAMES),'preview':str(preview)}))

if __name__=='__main__':
    main()
