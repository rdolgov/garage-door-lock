"""Build the two remaining mount parts as a local, editable X2D PLA project.

Preserves the previously reviewed native Bambu machine/PLA configuration,
resolves the installed real 0.20 mm process, and changes no CAD geometry.
Does not slice, upload, connect to a printer, or start a print.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import uuid
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
import trimesh

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
TEMPLATE = ROOT/'print'/'camera-fit-b14'/'camera-fit-b14-X2D-PLA.3mf'
PROCESS_DIR = Path(r'C:\Users\roman\AppData\Roaming\BambuStudio\system\BBL\process')
NATIVE_PROCESS = '0.20mm Standard @BBL X2D'
TARGET = HERE/'camera-mount-remaining-X2D-PLA.3mf'
CORE = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
PROD = 'http://schemas.microsoft.com/3dmanufacturing/production/2015/06'
RELS = 'http://schemas.openxmlformats.org/package/2006/relationships'
ET.register_namespace('', CORE)
ET.register_namespace('p', PROD)
ET.register_namespace('rel', RELS)
PARTS = [
    {'name': 'nexigo_arm.stl', 'object_id': '2', 'part_id': '1',
     'mesh_path': '3D/Objects/object_2.model', 'translation': [83.5, 150.5, 0.0]},
    {'name': 'nexigo_clip50.stl', 'object_id': '4', 'part_id': '3',
     'mesh_path': '3D/Objects/object_1.model', 'translation': [128.0, 194.5, 0.0]},
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def xml_bytes(root):
    ET.indent(root, space=' ')
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


def relationships_bytes(root):
    # Bambu's Expat callback compares the literal name "Relationship" rather
    # than normalizing namespace prefixes. A rel:Relationship is valid OPC XML
    # but is ignored by that importer. Keep its native default-namespace form.
    for element in root.iter():
        element.tag = element.tag.rsplit('}', 1)[-1]
    root.set('xmlns', RELS)
    return xml_bytes(root)


def transform(translation):
    return '1 0 0 0 1 0 0 0 1 '+' '.join(format(float(v), '.15g') for v in translation)


def native_process(name, chain=None):
    chain = [] if chain is None else chain
    path = PROCESS_DIR/(name+'.json')
    if path in chain:
        raise RuntimeError('Native process inheritance cycle')
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('include'):
        raise RuntimeError('Unexpected process includes; resolve explicitly before packaging')
    if data.get('inherits'):
        settings, sources = native_process(data['inherits'], chain+[path])
    else:
        settings, sources = {}, []
    excluded = {'type', 'name', 'inherits', 'from', 'setting_id', 'instantiation',
                'description', 'compatible_printers', 'compatible_printers_condition'}
    settings.update({k: v for k, v in data.items() if k not in excluded})
    sources.append({'path': str(path), 'sha256': sha(path)})
    return settings, sources


def indexed_mesh(mesh):
    """Share exact STL vertex coordinates so native 3MF topology is closed.

    STL repeats vertices per triangle. A 3MF must share their indices; testing
    a repaired/welded copy would miss disconnected exported triangles.
    """
    vertices, inverse = np.unique(mesh.vertices, axis=0, return_inverse=True)
    result = trimesh.Trimesh(vertices=vertices, faces=inverse[mesh.faces], process=False)
    if not (result.is_watertight and result.is_winding_consistent
            and result.volume > 0 and result.body_count == 1):
        raise ValueError('Printable mesh must have one closed, positive indexed body')
    if not np.array_equal(result.vertices[result.faces], mesh.vertices[mesh.faces]):
        raise ValueError('Indexing changed triangle geometry')
    return result


def mesh_xml(part, mesh, centre):
    mesh = indexed_mesh(mesh)
    model = ET.Element(f'{{{CORE}}}model', {'unit': 'millimeter',
                       '{http://www.w3.org/XML/1998/namespace}lang': 'en-US',
                       'requiredextensions': 'p'})
    ET.SubElement(model, f'{{{CORE}}}metadata', {'name': 'BambuStudio:3mfVersion'}).text = '1'
    resources = ET.SubElement(model, f'{{{CORE}}}resources')
    obj = ET.SubElement(resources, f'{{{CORE}}}object', {'id': part['part_id'],
                        f'{{{PROD}}}UUID': str(uuid.uuid4()), 'type': 'model'})
    body = ET.SubElement(obj, f'{{{CORE}}}mesh')
    vertices = ET.SubElement(body, f'{{{CORE}}}vertices')
    for v in mesh.vertices-centre:
        ET.SubElement(vertices, f'{{{CORE}}}vertex',
                      {axis: format(float(value), '.17g') for axis, value in zip('xyz', v)})
    triangles = ET.SubElement(body, f'{{{CORE}}}triangles')
    for face in mesh.faces:
        ET.SubElement(triangles, f'{{{CORE}}}triangle',
                      {f'v{i+1}': str(int(index)) for i, index in enumerate(face)})
    return xml_bytes(model)


def set_metadata(parent, key, value):
    element = parent.find(f"metadata[@key='{key}']")
    if element is None:
        element = ET.SubElement(parent, 'metadata', {'key': key})
    element.set('value', str(value))


def main():
    HERE.mkdir(parents=True, exist_ok=True)
    with ZipFile(TEMPLATE) as package:
        assert package.testzip() is None
        files = {name: package.read(name) for name in package.namelist()
                 if not name.lower().endswith(('.png', '.jpg', '.jpeg', '.gcode', '.bgcode'))}
    settings = json.loads(files['Metadata/project_settings.config'])
    before_filament = {k: v for k, v in settings.items() if k.startswith('filament_')}
    process, process_sources = native_process(NATIVE_PROCESS)
    settings.update(process)
    settings.update({'print_settings_id': NATIVE_PROCESS, 'wall_loops': '5',
                     'sparse_infill_density': '40%', 'sparse_infill_pattern': 'gyroid',
                     'enable_support': '1', 'support_type': 'tree(auto)',
                     'support_on_build_plate_only': '1', 'brim_type': 'auto_brim',
                     'curr_bed_type': 'Textured PEI Plate', 'print_sequence': 'by layer'})
    assert settings['printer_model'] == 'Bambu Lab X2D'
    assert settings['printer_settings_id'] == 'Bambu Lab X2D 0.4 nozzle'
    assert all(v == '0.4' for v in settings['nozzle_diameter'])
    assert all(v == 'PLA' for v in settings['filament_type'])
    assert {k: v for k, v in settings.items() if k.startswith('filament_')} == before_filament
    files['Metadata/project_settings.config'] = (json.dumps(settings, indent=2)+'\n').encode()
    main_model = ET.fromstring(files['3D/3dmodel.model'])
    for m in main_model.findall(f'{{{CORE}}}metadata'):
        if m.get('name') in ('CreationDate', 'ModificationDate'):
            m.text = datetime.now(timezone.utc).date().isoformat()
        elif m.get('name') == 'Title':
            m.text = 'Garage camera remaining parts: 50 mm clip and side arm'
        elif m.get('name') == 'Description':
            m.text = 'Two separate PLA parts; X2D 0.4; native 0.20 mm base, 5 walls, 40% gyroid, bed-only auto supports.'
        elif m.get('name') == 'DesignerUserId':
            m.text = ''
    model_settings = ET.fromstring(files['Metadata/model_settings.config'])
    plate = model_settings.find('plate')
    set_metadata(plate, 'plater_name', '50 mm clip + side arm — PLA')
    for item in list(plate.findall('metadata')):
        if item.get('key') in ('thumbnail_file', 'thumbnail_no_light_file', 'top_file', 'pick_file'):
            plate.remove(item)
    records = []
    for part in PARTS:
        source = ROOT/'cad'/'camera_mount'/part['name']
        copy = HERE/part['name']
        shutil.copy2(source, copy)
        mesh = indexed_mesh(trimesh.load_mesh(source, process=False))
        centre = mesh.bounds.mean(axis=0)
        pos = np.asarray(part['translation'])+centre
        files[part['mesh_path']] = mesh_xml(part, mesh, centre)
        obj = main_model.find(f"{{{CORE}}}resources/{{{CORE}}}object[@id='{part['object_id']}']")
        obj.set(f'{{{PROD}}}UUID', str(uuid.uuid4()))
        obj.find(f'{{{CORE}}}components/{{{CORE}}}component').set(f'{{{PROD}}}UUID', str(uuid.uuid4()))
        item = main_model.find(f"{{{CORE}}}build/{{{CORE}}}item[@objectid='{part['object_id']}']")
        item.set('transform', transform(pos))
        item.set(f'{{{PROD}}}UUID', str(uuid.uuid4()))
        config = model_settings.find(f"object[@id='{part['object_id']}']")
        set_metadata(config, 'name', part['name'])
        set_metadata(config, 'extruder', '1')
        config.find('metadata[@face_count]').set('face_count', str(len(mesh.faces)))
        volume = config.find('part')
        volume.set('uuid', str(uuid.uuid4()))
        for key in ('name', 'source_file'):
            set_metadata(volume, key, part['name'])
        for axis, value in zip('xyz', centre):
            set_metadata(volume, 'source_offset_'+axis, format(float(value), '.17g'))
        volume.find('mesh_stat').set('face_count', str(len(mesh.faces)))
        assemble = model_settings.find(f"assemble/assemble_item[@object_id='{part['object_id']}'][@instance_id='0']")
        assemble.set('transform', transform(pos))
        records.append({'source': str(source), 'copied_stl': str(copy),
                        'name': part['name'], 'quantity': 1, 'sha256': sha(source),
                        'object_id': part['object_id'], 'mesh_path': part['mesh_path'],
                        'source_centre_mm': centre.tolist(),
                        'source_translation_mm': part['translation'],
                        'native_build_translation_mm': pos.tolist(),
                        'expected_world_bounds_mm': (mesh.bounds+part['translation']).tolist(),
                        'triangle_count': len(mesh.faces)})
    files['3D/3dmodel.model'] = xml_bytes(main_model)
    files['Metadata/model_settings.config'] = xml_bytes(model_settings)
    relationships = ET.fromstring(files['_rels/.rels'])
    for relationship in list(relationships):
        if 'thumbnail' in relationship.get('Type', ''):
            relationships.remove(relationship)
    files['_rels/.rels'] = relationships_bytes(relationships)
    files['Metadata/cut_information.xml'] = b'<?xml version="1.0" encoding="utf-8"?><objects/>'
    with ZipFile(TARGET, 'w', ZIP_DEFLATED) as package:
        for name, data in files.items():
            package.writestr(name, data)
    checks = {}
    with ZipFile(TARGET) as package:
        checks['archive_crc_ok'] = package.testzip() is None
        for record, part in zip(records, PARTS):
            source = indexed_mesh(trimesh.load_mesh(record['source'], process=False))
            model = ET.fromstring(package.read(part['mesh_path']))
            v = np.asarray([[float(e.get(a)) for a in 'xyz'] for e in model.findall(f'.//{{{CORE}}}vertex')])
            f = np.asarray([[int(e.get(a)) for a in ('v1', 'v2', 'v3')] for e in model.findall(f'.//{{{CORE}}}triangle')])
            world = v+np.asarray(record['native_build_translation_mm'])
            expected = source.vertices+np.asarray(part['translation'])
            welded = trimesh.Trimesh(vertices=world, faces=f, process=False)
            bounds = welded.bounds
            delta = float(np.max(np.abs(world-expected)))
            part_checks = {'copy_is_byte_identical': sha(record['source']) == sha(record['copied_stl']),
                           'mesh_matches_source_translation_only': delta < 1e-8,
                           'triangles_unchanged': np.array_equal(f, source.faces),
                           'watertight_positive': bool(welded.is_watertight and welded.volume > 0),
                           'winding_consistent': bool(welded.is_winding_consistent),
                           'one_body': int(welded.body_count) == 1,
                           'bed_z_zero': abs(float(bounds[0, 2])) < 1e-5,
                           'inside_256mm_bed': bool(np.all(bounds[0, :2] >= 0) and np.all(bounds[1, :2] <= 256)),
                           'height_inside_machine': float(bounds[1, 2]) <= 256}
            record.update({'world_bounds_mm': bounds.tolist(), 'size_mm': welded.extents.tolist(),
                           'max_world_vertex_delta_mm': delta, 'checks': part_checks,
                           'all_checks_passed': all(part_checks.values())})
        a, b = (np.asarray(r['world_bounds_mm']) for r in records)
        separation = float(np.linalg.norm(np.maximum(np.maximum(a[0]-b[1], b[0]-a[1]), 0)))
        checks.update({'exactly_two_printable_models': len(main_model.findall(f'{{{CORE}}}build/{{{CORE}}}item')) == 2,
                       'native_unprefixed_relationship_names': b'<Relationships ' in package.read('_rels/.rels') and b'<Relationship ' in package.read('_rels/.rels') and b'<rel:' not in package.read('_rels/.rels'),
                       'both_model_checks_pass': all(r['all_checks_passed'] for r in records),
                       'separate_bodies_with_brim_room': separation > 20,
                       'no_stale_thumbnails': not any(n.lower().endswith(('.png', '.jpg', '.jpeg')) for n in package.namelist()),
                       'no_embedded_gcode': not any('gcode' in n.lower() for n in package.namelist()),
                       'real_X2D_0p4_PLA_profile': True,
                       'native_0p20_process_5walls_40percent_gyroid': settings['layer_height'] == '0.2' and settings['wall_loops'] == '5' and settings['sparse_infill_density'] == '40%' and settings['sparse_infill_pattern'] == 'gyroid',
                       'auto_bed_only_supports': settings['enable_support'] == '1' and settings['support_type'] == 'tree(auto)' and settings['support_on_build_plate_only'] == '1'})
    report = {'created_at_utc': datetime.now(timezone.utc).isoformat(), 'project': str(TARGET),
              'project_sha256': sha(TARGET), 'template': str(TEMPLATE), 'template_sha256': sha(TEMPLATE),
              'native_process_source_chain': process_sources, 'parts': records,
              'minimum_separate_bbox_distance_mm': separation,
              'profile': {k: settings.get(k) for k in ('printer_model', 'printer_settings_id', 'print_settings_id', 'nozzle_diameter', 'filament_settings_id', 'filament_type', 'curr_bed_type', 'layer_height', 'initial_layer_print_height', 'wall_loops', 'sparse_infill_density', 'sparse_infill_pattern', 'enable_support', 'support_type', 'support_on_build_plate_only', 'support_threshold_angle', 'support_top_z_distance', 'brim_type', 'brim_width')},
              'checks': checks, 'all_checks_passed': all(checks.values()),
              'limitations': ['Editable native project; not yet opened/saved/sliced in Bambu Studio for this revision.',
                              'Support placement, print time/material and physical grip/strength remain to be checked.',
                              'Stale thumbnails intentionally removed; native UI can regenerate them on save.'],
              'uploaded': False, 'print_started': False}
    (HERE/'project-qa.json').write_text(json.dumps(report, indent=2)+'\n')
    assert report['all_checks_passed'], checks
    print(json.dumps({'project': str(TARGET), 'sha256': report['project_sha256'],
                      'parts': [r['name'] for r in records], 'checks_passed': True,
                      'bbox_separation_mm': separation, 'native_slice_review_pending': True}))


if __name__ == '__main__':
    main()
