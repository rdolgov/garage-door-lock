"""Focused local package for the three 53 mm-region fit trials."""
from pathlib import Path
import hashlib
import json
import zipfile
from PIL import Image,ImageDraw,ImageFont

HERE=Path(__file__).resolve().parent
REVIEW=HERE/'review'
SAMPLES=('fit53_53_0','fit53_52_6','fit53_52_2')
CLIPS=('clip53_53_0','clip53_52_6','clip53_52_2')
ASSEMBLIES=('track53_assembly','fit53_review')

def latest(prefix):
    return sorted(REVIEW.glob(prefix+'*.png'))[-1]

def main():
    canvas=Image.new('RGB',(1800,540),'#F1F5FA'); draw=ImageDraw.Draw(canvas)
    path=Path(r'C:\Windows\Fonts\segoeui.ttf')
    font=ImageFont.truetype(str(path),26) if path.exists() else ImageFont.load_default()
    for i,(name,opening) in enumerate(zip(SAMPLES,('53.0 mm','52.6 mm','52.2 mm'))):
        im=Image.open(latest(name+'_iso_')).convert('RGB'); im.thumbnail((600,450))
        canvas.paste(im,(600*i+(600-im.width)//2,(450-im.height)//2))
        draw.text((600*i+25,480),opening+' grip opening',font=font,fill='#172735')
    preview=REVIEW/'fit53-options.png'; canvas.save(preview)
    sheet=Image.new('RGB',(2000,840),'#F1F5FA'); sheet_draw=ImageDraw.Draw(sheet)
    for i,name in enumerate(SAMPLES+CLIPS+ASSEMBLIES):
        im=Image.open(latest(name+'_iso_')).convert('RGB'); im.thumbnail((500,375))
        x=(i%4)*500+(500-im.width)//2; y=(i//4)*420
        sheet.paste(im,(x,y)); sheet_draw.text(((i%4)*500+10,y+385),name,font=font,fill='#172735')
    review_sheet=REVIEW/'fit53-all-models.png'; sheet.save(review_sheet)
    files=[]
    for name in SAMPLES+CLIPS+ASSEMBLIES:
        files += [HERE/(name+'.step.py'),HERE/(name+'.step')]
        if name not in ASSEMBLIES:
            files.append(HERE/(name+'.stl'))
        for kind in ('facts','validate'):
            files.append(HERE/'reports'/(name+'-'+kind+'.json'))
        files += [latest(name+'_iso_'),latest(name+'_opposite_')]
    for name in ('pod_parts.py','modular_parts.py','pushon_parts.py','review_models.py','check_exports.py','prepare_fit53_delivery.py','FIT53.md','MODULAR.md','BRIEF.md'):
        files.append(HERE/name)
    for name in ('track53-fit.json','track53-export-check.json'):
        files.append(HERE/'reports'/name)
    files += [preview,review_sheet,HERE/'vendor/README.md',HERE/'vendor/dimensions.json']
    assert all(p.is_file() for p in files),'missing required file'
    entries={str(Path('camera_mount')/p.relative_to(HERE)).replace('\\','/'):p.read_bytes() for p in sorted(set(files))}
    entries['camera_mount/README.md']=(HERE/'FIT53.md').read_bytes()
    entries['requirements-cad.txt']=(HERE.parent.parent/'requirements-cad.txt').read_bytes()
    entries['delivery-sha256.json']=json.dumps({name:hashlib.sha256(data).hexdigest() for name,data in entries.items()},indent=2).encode()
    destination=HERE.parent.parent/'garage-track53-fit-prints-v4.zip'
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,data in sorted(entries.items()):
            archive.writestr(name,data)
    with zipfile.ZipFile(destination) as archive:
        assert archive.testzip() is None
    print(json.dumps({'archive':str(destination),'bytes':destination.stat().st_size,'fit_samples':3,'matching_clips':3,'preview':str(preview)}))

if __name__=='__main__':
    main()
