"""Export the block-14 split for the portrait scene classifier."""

import argparse
import importlib.util
from pathlib import Path

import flatbuffers
import numpy as np
import onnx
from onnx2tf import convert, __version__ as converter_version

BOUNDARY = '/features/features.14/Add_output_0'


def rename_boundary(graph):
    for node in graph.graph.node:
        for names in (node.input, node.output):
            for index, name in enumerate(names):
                if name == BOUNDARY:
                    names[index] = 'encoded'
    for item in (*graph.graph.input, *graph.graph.output, *graph.graph.value_info):
        if item.name == BOUNDARY:
            item.name = 'encoded'


def export(onnx_model, target, name):
    onnx.checker.check_model(onnx_model, full_check=True)
    path = target / f'{name}.onnx'
    staging = target / name
    onnx.save(onnx_model, path)
    convert(input_onnx_file_path=str(path), output_folder_path=str(staging),
            copy_onnx_input_output_names_to_tflite=True, not_use_onnxsim=True,
            tflite_backend='flatbuffer_direct', non_verbose=True)
    return staging / f'{name}_float32.tflite'


def fp16_tag(path):
    schema_path = path.with_name('schema_generated.py')
    spec = importlib.util.spec_from_file_location('tflite_schema', schema_path)
    schema = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(schema)
    model = schema.ModelT.InitFromObj(schema.Model.GetRootAsModel(path.read_bytes()))
    buffer = schema.BufferT()
    buffer.data = np.frombuffer(b'fp16accfp16', dtype=np.uint8)
    entry = schema.MetadataT()
    entry.name = b'reduced_precision_support'
    entry.buffer = len(model.buffers)
    model.buffers.append(buffer)
    model.metadata = [item for item in (model.metadata or []) if item.name != entry.name] + [entry]
    builder = flatbuffers.Builder(path.stat().st_size + 1024)
    builder.Finish(model.Pack(builder), file_identifier=b'TFL3')
    return builder.Output()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if converter_version != '2.6.0':
        raise ValueError('Use the verified onnx2tf 2.6.0 conversion environment.')
    graph = onnx.shape_inference.infer_shapes(onnx.load(args.reference))
    encoder = onnx.utils.Extractor(graph).extract_model(['images'], [BOUNDARY])
    head = onnx.utils.Extractor(graph).extract_model([BOUNDARY], ['logits', 'baseline_logits'])
    if {node.name for node in encoder.graph.node} & {node.name for node in head.graph.node}:
        raise ValueError('The selected cut did not isolate the encoder.')
    rename_boundary(encoder)
    rename_boundary(head)
    for item in (*encoder.graph.input, *encoder.graph.output, *encoder.graph.value_info):
        dims = item.type.tensor_type.shape.dim
        if len(dims) == 4 and dims[0].dim_value == 3:
            dims[0].dim_value = 1
    args.output.mkdir(parents=True, exist_ok=False)
    prefix = export(encoder, args.output, 'encoder-block14')
    suffix = export(head, args.output, 'head-block14')
    (args.output / 'encoder-block14-fp16.tflite').write_bytes(fp16_tag(prefix))
    (args.output / 'head-block14.tflite').write_bytes(suffix.read_bytes())


if __name__ == '__main__':
    main()
