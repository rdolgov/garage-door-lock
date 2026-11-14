"""Export an ONNX scene bundle to FP32 LiteRT; validation/deployment is separate.

Run in the isolated onnx2tf 2.6.0 conversion environment. No quantized or
half-precision output is selected. The existing model and output directory
are never overwritten. Full paired decisions and Pi replay remain required.
"""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import sys


def save(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError('Preserve previous conversion artifacts')
    source = args.model.read_bytes()
    bundle = json.loads(source)
    if bundle.get('schema_version') != 3 or bundle.get('runtime', 'onnxruntime-cpu') != 'onnxruntime-cpu':
        raise ValueError('Expected an original schema-3 ONNX scene bundle')
    raw = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(raw).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Reference ONNX checksum mismatch')
    import onnx
    import onnx2tf
    from onnx2tf import convert
    if onnx2tf.__version__ != '2.6.0':
        raise ValueError('Use the validated onnx2tf 2.6.0 conversion environment')
    graph = onnx.load_from_string(raw)
    onnx.checker.check_model(graph, full_check=True)
    if [o.name for o in graph.graph.output] != ['logits', 'baseline_logits']:
        raise ValueError('Expected the calibrated dual-output scene graph')
    args.output.mkdir(parents=True)
    reference = args.output/'reference.onnx'
    reference.write_bytes(raw)
    original = args.output/'network.onnx'
    original.write_bytes(raw)
    convert(input_onnx_file_path=str(original), output_folder_path=str(args.output/'converted'),
            copy_onnx_input_output_names_to_tflite=True, not_use_onnxsim=True,
            tflite_backend='flatbuffer_direct', non_verbose=True)
    if reference.read_bytes() != raw or args.model.read_bytes() != source:
        raise ValueError('Converter changed the reference ONNX')
    converted = (args.output/'converted/network_float32.tflite').read_bytes()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
    from litert_scene import Float32LiteSession
    runtime = Float32LiteSession(converted)
    if [o.name for o in runtime.get_outputs()] != ['logits', 'baseline_logits']:
        raise ValueError('Converted outputs differ from the calibrated graph')
    bundle.pop('onnx_base64')
    bundle.update(runtime='litert-fp32', model_id=bundle['model_id']+'-fp32',
                  tflite_sha256=sha256(converted).hexdigest(),
                  tflite_base64=base64.b64encode(converted).decode('ascii'))
    save(args.output/'model.json', bundle)
    save(args.output/'conversion-report.json', {
        'source_model_sha256':sha256(source).hexdigest(), 'reference_onnx_sha256':sha256(raw).hexdigest(),
        'converter_working_onnx_sha256':sha256(original.read_bytes()).hexdigest(),
        'tflite_sha256':bundle['tflite_sha256'], 'onnx2tf_version':onnx2tf.__version__,
        'source_sha256':sha256(Path(__file__).read_bytes()).hexdigest(),
        'input_dtype':'float32', 'threads':2, 'quantized_or_half_tensors':False,
        'comparison_and_deployment_verified':False})
    print('Exported FP32 bundle; paired regression and strict Pi replay are still required.')


if __name__ == '__main__':
    main()
