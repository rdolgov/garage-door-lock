"""Prepare one exact portrait carrier in an editable native Bambu PLA project.

Uses the checked remaining-mount project as the real native machine/process
template. Geometry changes belong to the CAD generator, not this packager.
This script never connects to a printer, uploads or starts a print.
"""
from datetime import datetime, timezone
import hashlib
import importlib.util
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
TEMPLATE = ROOT / 'print/camera-mount-remaining/camera-mount-remaining-X2D-PLA.3mf'
SOURCE = ROOT / 'cad/camera_mount/portrait_platform.stl'
TARGET = HERE / 'portrait-platform-v2-X2D-PLA.3mf'
CORE = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
PROD = 'http://schemas.microsoft.com/3dmanufacturing/production/2015/06'
RELS = 'http://schemas.openxmlformats.org/package/2006/relationships'
MESH_PATH = '3D/Objects/object_2.model'
OBJECT_ID, PART_ID = '2', '1'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    HERE.mkdir(parents=True, exist_ok=True)
    # Reuse the native serializer and exact STL vertex writer already checked
    # by this project's successful two-part Bambu CLI slice.
    helper_path = ROOT / 'print/camera-mount-remaining/prepare_project.py'
    spec = importlib.util.spec_from_file_location('remaining_native_helpers', helper_path)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    with ZipFile(TEMPLATE) as archive:
        assert archive.testzip() is None
        files = {name: archive.read(name) for name in archive.namelist()
                 if not name.lower().endswith(('.png', '.jpg', '.jpeg', '.gcode', '.bgcode'))
                 and name not in ('Metadata/slice_info.config', 'Metadata/filament_sequence.json')}
    settings = json.loads(files['Metadata/project_settings.config'])
    template_settings = dict(settings)
    assert settings['printer_model'] == 'Bambu Lab X2D'
    assert settings['printer_settings_id'] == 'Bambu Lab X2D 0.4 nozzle'
    assert settings['layer_height'] == '0.2' and settings['wall_loops'] == '5'
    assert settings['sparse_infill_density'] == '40%' and settings['sparse_infill_pattern'] == 'gyroid'
    assert settings['enable_support'] == '1' and settings['support_type'] == 'tree(auto)'
    assert settings['support_on_build_plate_only'] == '1' and settings['brim_type'] == 'auto_brim'
    assert settings['curr_bed_type'] == 'Textured PEI Plate'
    assert all(value == 'PLA' for value in settings['filament_type'])
    assert all(value == '0.4' for value in settings['nozzle_diameter'])
    # Conventional columns respect the open-hole mask without tree branches
    # routing through it. Disable automatic first-support-layer expansion too.
    # Bambu PrintConfig.cpp defines this as expansion of raft OR support base.
    settings.update({'support_type': 'normal(auto)', 'support_style': 'default',
                     'raft_first_layer_expansion': '0', 'support_object_first_layer_gap': '3'})
    files['Metadata/project_settings.config'] = (json.dumps(settings, indent=2)+'\n').encode()

    original_mesh = trimesh.load_mesh(SOURCE, process=False)
    mesh = helper.indexed_mesh(original_mesh)
    centre = mesh.bounds.mean(axis=0)
    translation = np.array([128-centre[0], 128-centre[1], -mesh.bounds[0, 2]])
    native_position = centre + translation
    shutil.copy2(SOURCE, HERE / SOURCE.name)
    files[MESH_PATH] = helper.mesh_xml({'part_id': PART_ID}, mesh, centre)
    # Bambu's ModelVolume::type_from_string recognizes "support_blocker".
    # https://github.com/bambulab/BambuStudio/blob/master/src/libslic3r/Model.cpp
    # Keep automatic trees under the annular lug, but leave its 5 mm bolt
    # passage empty rather than filling it with a removable axial plug.
    blocker = trimesh.creation.cylinder(radius=4.3, height=float(mesh.extents[2]), sections=64)
    blocker.apply_translation([-18.0, 18.0, float(mesh.bounds[:, 2].mean())])
    blocker = helper.indexed_mesh(blocker)
    mesh_root = ET.fromstring(files[MESH_PATH])
    blocker_root = ET.fromstring(helper.mesh_xml({'part_id': '3'}, blocker, centre))
    mesh_root.find(f'{{{CORE}}}resources').append(blocker_root.find(f'{{{CORE}}}resources/{{{CORE}}}object'))
    files[MESH_PATH] = helper.xml_bytes(mesh_root)
    for name in list(files):
        if name.startswith('3D/Objects/') and name != MESH_PATH:
            del files[name]
    model = ET.fromstring(files['3D/3dmodel.model'])
    resources = model.find(f'{{{CORE}}}resources')
    for obj in list(resources):
        if obj.get('id') != OBJECT_ID:
            resources.remove(obj)
    obj = resources.find(f"{{{CORE}}}object[@id='{OBJECT_ID}']")
    obj.set(f'{{{PROD}}}UUID', str(uuid.uuid4()))
    component = obj.find(f'{{{CORE}}}components/{{{CORE}}}component')
    component.set(f'{{{PROD}}}UUID', str(uuid.uuid4()))
    component.set(f'{{{PROD}}}path', '/' + MESH_PATH)
    component.set('objectid', PART_ID)
    ET.SubElement(obj.find(f'{{{CORE}}}components'), f'{{{CORE}}}component', {
        f'{{{PROD}}}path': '/' + MESH_PATH, 'objectid': '3',
        f'{{{PROD}}}UUID': str(uuid.uuid4()), 'transform': helper.transform([0, 0, 0])})
    build = model.find(f'{{{CORE}}}build')
    for item in list(build):
        if item.get('objectid') != OBJECT_ID:
            build.remove(item)
    item = build.find(f"{{{CORE}}}item[@objectid='{OBJECT_ID}']")
    item.set('transform', helper.transform(native_position))
    item.set(f'{{{PROD}}}UUID', str(uuid.uuid4()))
    for metadata in model.findall(f'{{{CORE}}}metadata'):
        key = metadata.get('name')
        if key == 'Title':
            metadata.text = 'Garage camera portrait carrier v2 — open M5 hinge'
        elif key == 'Description':
            metadata.text = 'Portrait camera carrier v2, continuous 5.5 mm M5 passage. Shared-index closed mesh. X2D PLA 0.20 mm.'
        elif key in ('CreationDate', 'ModificationDate'):
            metadata.text = datetime.now(timezone.utc).date().isoformat()
        elif key == 'DesignerUserId':
            metadata.text = ''
    files['3D/3dmodel.model'] = helper.xml_bytes(model)

    config = ET.fromstring(files['Metadata/model_settings.config'])
    for obj in list(config.findall('object')):
        if obj.get('id') != OBJECT_ID:
            config.remove(obj)
    obj = config.find(f"object[@id='{OBJECT_ID}']")
    helper.set_metadata(obj, 'name', SOURCE.name)
    helper.set_metadata(obj, 'extruder', '1')
    obj.find('metadata[@face_count]').set('face_count', str(len(mesh.faces)+len(blocker.faces)))
    part = obj.find('part')
    part.set('id', PART_ID)
    part.set('uuid', str(uuid.uuid4()))
    for key in ('name', 'source_file'):
        helper.set_metadata(part, key, SOURCE.name)
    for axis, value in zip('xyz', centre):
        helper.set_metadata(part, 'source_offset_' + axis, format(float(value), '.17g'))
    part.find('mesh_stat').set('face_count', str(len(mesh.faces)))
    modifier = ET.SubElement(obj, 'part', {'id': '3', 'subtype': 'support_blocker', 'uuid': str(uuid.uuid4())})
    helper.set_metadata(modifier, 'name', 'Keep M5 hinge passage clear — support blocker')
    helper.set_metadata(modifier, 'matrix', '1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1')
    ET.SubElement(modifier, 'mesh_stat', {'face_count': str(len(blocker.faces)), 'edges_fixed': '0',
        'degenerate_facets': '0', 'facets_removed': '0', 'facets_reversed': '0', 'backwards_edges': '0'})
    plate = config.find('plate')
    helper.set_metadata(plate, 'plater_name', 'Portrait carrier v2 — open M5 hinge — PLA')
    for instance in list(plate.findall('model_instance')):
        if instance.find("metadata[@key='object_id']").get('value') != OBJECT_ID:
            plate.remove(instance)
    for metadata in list(plate.findall('metadata')):
        if metadata.get('key') in ('thumbnail_file', 'thumbnail_no_light_file', 'top_file', 'pick_file'):
            plate.remove(metadata)
    assemble = config.find('assemble')
    for item in list(assemble):
        if item.get('object_id') != OBJECT_ID:
            assemble.remove(item)
        elif item.get('instance_id') == '0':
            item.set('transform', helper.transform(native_position))
    files['Metadata/model_settings.config'] = helper.xml_bytes(config)
    for name in ('3D/_rels/3dmodel.model.rels', '_rels/.rels'):
        rels = ET.fromstring(files[name])
        for rel in list(rels):
            target = rel.get('Target', '').lstrip('/')
            if 'thumbnail' in rel.get('Type', '') or (target.startswith('3D/Objects/') and target != MESH_PATH):
                rels.remove(rel)
        files[name] = helper.relationships_bytes(rels)
    files['Metadata/cut_information.xml'] = b'<?xml version="1.0" encoding="utf-8"?><objects/>'
    with ZipFile(TARGET, 'w', ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)

    with ZipFile(TARGET) as archive:
        parsed = ET.fromstring(archive.read(MESH_PATH))
        primary = parsed.find(f'{{{CORE}}}resources/{{{CORE}}}object[@id="{PART_ID}"]')
        vertices = np.array([[float(item.get(axis)) for axis in 'xyz']
                             for item in primary.findall(f'.//{{{CORE}}}vertex')])
        faces = np.array([[int(item.get(axis)) for axis in ('v1', 'v2', 'v3')]
                          for item in primary.findall(f'.//{{{CORE}}}triangle')])
        world = vertices + native_position
        expected = mesh.vertices + translation
        welded = trimesh.Trimesh(vertices=world, faces=faces, process=False)
        checks = {
            'archive_crc_ok': archive.testzip() is None,
            'one_printable_object': len(build) == 1 and len(resources) == 1 and len(config.findall('object')) == 1,
            'one_plate_instance': len(plate.findall('model_instance')) == 1,
            'one_model_part_one_support_blocker': len(obj.findall('part[@subtype="normal_part"]')) == 1 and len(obj.findall('part[@subtype="support_blocker"]')) == 1,
            'support_blocker_is_closed_indexed_mesh': bool(blocker.is_watertight and blocker.is_winding_consistent and blocker.volume > 0),
            'old_mesh_removed': [name for name in archive.namelist() if name.startswith('3D/Objects/')] == [MESH_PATH],
            'native_profile_preserved_except_support_strategy': all(settings[k] == value for k, value in template_settings.items() if k not in ('support_type', 'support_style', 'raft_first_layer_expansion', 'support_object_first_layer_gap')),
            'open_bore_support_strategy': settings['support_type'] == 'normal(auto)' and settings['raft_first_layer_expansion'] == '0' and settings['support_object_first_layer_gap'] == '3',
            'copied_stl_identical': sha(SOURCE) == sha(HERE / SOURCE.name),
            'translation_only_exact_mesh': float(np.max(np.abs(world-expected))) < 1e-8,
            'triangles_unchanged': np.array_equal(faces, mesh.faces),
            'triangle_coordinates_unchanged': np.array_equal(original_mesh.vertices[original_mesh.faces], mesh.vertices[mesh.faces]),
            'raw_indexed_mesh_watertight': bool(welded.is_watertight),
            'watertight_positive_single_body': bool(welded.is_watertight and welded.volume > 0 and welded.body_count == 1),
            'consistent_winding': bool(welded.is_winding_consistent),
            'bed_z_zero': abs(float(welded.bounds[0, 2])) < 1e-6,
            'inside_native_bed': bool(np.all(welded.bounds[0, :2] >= 0) and np.all(welded.bounds[1, :2] <= 256)),
            'inside_native_height': float(welded.bounds[1, 2]) <= float(settings['printable_height']),
            'no_embedded_gcode_or_stale_thumbnails': not any(name.lower().endswith(('.png', '.jpg', '.jpeg', '.gcode', '.bgcode')) for name in archive.namelist()),
            'native_unprefixed_relationships': all(b'<Relationships ' in archive.read(name) and b'<rel:' not in archive.read(name) for name in ('_rels/.rels', '3D/_rels/3dmodel.model.rels')),
        }
    report = {'created_at_utc': datetime.now(timezone.utc).isoformat(),
              'source': str(SOURCE), 'source_sha256': sha(SOURCE), 'project': str(TARGET),
              'project_sha256': sha(TARGET), 'template': str(TEMPLATE), 'template_sha256': sha(TEMPLATE),
              'quantity': 1, 'triangle_count': len(faces), 'size_mm': welded.extents.tolist(),
              'world_bounds_mm': welded.bounds.tolist(), 'source_translation_mm': translation.tolist(),
              'native_build_translation_mm': native_position.tolist(),
              'm5_support_blocker': {'subtype': 'support_blocker', 'radius_mm': 4.3,
                    'source_bounds_mm': blocker.bounds.tolist(), 'world_bounds_mm': (blocker.bounds+translation).tolist(),
                    'schema_source': 'https://github.com/bambulab/BambuStudio/blob/master/src/libslic3r/Model.cpp'},
              'profile': {key: settings.get(key) for key in ('printer_model', 'printer_settings_id', 'print_settings_id', 'nozzle_diameter', 'filament_settings_id', 'filament_type', 'curr_bed_type', 'layer_height', 'wall_loops', 'sparse_infill_density', 'sparse_infill_pattern', 'enable_support', 'support_type', 'support_style', 'raft_first_layer_expansion', 'support_object_first_layer_gap', 'support_on_build_plate_only', 'brim_type')},
              'checks': checks, 'all_checks_passed': all(checks.values()),
              'native_slice_review_pending': True, 'uploaded': False, 'print_started': False}
    (HERE / 'project-qa.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    assert report['all_checks_passed'], checks
    # Refresh compatibility names only after the explicit v2 package passes.
    shutil.copy2(TARGET, HERE / 'portrait-platform-X2D-PLA.3mf')
    shutil.copy2(SOURCE, HERE / 'portrait-platform-v2.stl')
    print(json.dumps({'project': str(TARGET), 'source_sha256': report['source_sha256'],
                      'project_sha256': report['project_sha256'], 'size_mm': report['size_mm'],
                      'all_checks_passed': True}))


if __name__ == '__main__':
    main()
