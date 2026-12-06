"""Controlled native visual calibration options and managed comparison entry point."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


def split_options(request, enabled, resolve_input):
    program = request.get('program', {})
    if not isinstance(program, dict):
        raise ValueError('program must be an object')
    ops = {key: value for key, value in program.items() if key != 'render'}
    if 'render' not in program:
        return ops, None
    options = program['render']
    if not enabled:
        raise ValueError('Visual calibration requires the configured Windows PowerPoint host')
    if not isinstance(options, dict) or set(options) - {'slides', 'width_px', 'comparison'}:
        raise ValueError('Use slides, width_px and comparison for native rendering')
    slides = options.get('slides')
    if slides is not None and (not isinstance(slides, list) or not 1 <= len(slides) <= 20
                               or any(type(i) is not int or not 1 <= i <= 20 for i in slides)
                               or len(set(slides)) != len(slides)):
        raise ValueError('slides must list unique one-based slide numbers up to 20')
    width = options.get('width_px', 1600)
    if type(width) is not int or not 320 <= width <= 8192:
        raise ValueError('width_px must be an integer in 320..8192')
    parsed = {'slides': slides, 'width_px': width}
    if 'comparison' in options:
        compare = options['comparison']
        fields = {'reference_path', 'reference_sha256', 'slide', 'alignment', 'regions', 'overlay_alpha', 'difference_gain'}
        if not isinstance(compare, dict) or set(compare) - fields or not {'reference_path', 'reference_sha256'} <= set(compare):
            raise ValueError('comparison requires a snapshot image path and its exact SHA-256')
        reference = resolve_input(compare['reference_path'])
        if reference.suffix.lower() not in {'.png', '.jpg', '.jpeg'} or not reference.is_file() or reference.stat().st_size > 64 * 1024**2:
            raise ValueError('Expected a bounded PNG or JPEG reference inside the source snapshot')
        sha = compare['reference_sha256']
        if not isinstance(sha, str) or not re.fullmatch('[a-f0-9]{64}', sha) or hashlib.sha256(reference.read_bytes()).hexdigest() != sha:
            raise ValueError('Reference SHA-256 differs from the registered author reference')
        slide = compare.get('slide', slides[0] if slides else 1)
        if type(slide) is not int or not 1 <= slide <= 20 or (slides is not None and slide not in slides):
            raise ValueError('comparison.slide must be a rendered one-based slide')
        parsed['comparison'] = {**compare, 'source': str(reference), 'slide': slide}
    return ops, parsed


def local_operations(program):
    """Keep calibration edits inside existing native objects and their native properties."""
    drawing = 'http://schemas.openxmlformats.org/drawingml/2006/main'
    presentation = 'http://schemas.openxmlformats.org/presentationml/2006/main'
    for operation in program['operations']:
        target = operation.get('target', {})
        if 'shape_id' not in target or operation['op'] not in {'set', 'text', 'math_text', 'insert', 'replace', 'delete'}:
            raise ValueError('Visual calibration requires a local operation on an existing stable shape_id')
        if operation['op'] in {'text', 'math_text'}:
            if target.get('path', '') not in ('', '.', 'p:txBody', '/p:txBody'):
                raise ValueError('Native text edits must address the existing shape or its p:txBody')
            continue
        path = target.get('path', '').lstrip('/')
        tokens = [s.split('[')[0] for s in path.split('/')]
        if tokens[0] not in {'p:spPr', 'p:grpSpPr', 'p:xfrm', 'p:txBody', 'p:nvCxnSpPr'} or any(t in {'a:blip', 'a:blipFill', 'a:extLst', 'p:extLst', 'p:cNvPr'} for t in tokens):
            raise ValueError('A visual calibration path must address native geometry, text, styling or connector properties')
        if tokens[0] == 'p:nvCxnSpPr' and (len(tokens) < 3 or tokens[1] != 'p:cNvCxnSpPr'):
            raise ValueError('Only local connector endpoint properties can change')
        if any(k.startswith(('r:', 'xmlns')) or k.startswith('{') for k in operation.get('attrs', {})):
            raise ValueError('Media references and namespace changes are outside native calibration')
        if 'xml' in operation:
            fragment = ET.fromstring(operation['xml'])
            for node in fragment.iter():
                if (not isinstance(node.tag, str) or not node.tag.startswith(('{'+drawing+'}', '{'+presentation+'}'))
                    or node.tag.rsplit('}', 1)[-1] in {'sp', 'grpSp', 'cxnSp', 'graphicFrame', 'pic', 'blip', 'blipFill', 'oleObj', 'extLst', 'cNvPr'}
                    or any(k.startswith('{') and not (k == '{http://www.w3.org/XML/1998/namespace}space'
                            and node.tag == '{'+drawing+'}t' and v in {'default', 'preserve'})
                           for k, v in node.attrib.items())):
                    raise ValueError('Calibration fragments must preserve editable native shapes and cannot embed pictures')


def comparison_python(config):
    """Resolve the trusted managed interpreter without an activation process."""
    value = config.get('toolchain', {}).get('python_prefix')
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError('Visual comparison requires an explicit managed toolchain.python_prefix')
    prefix = Path(value)
    if prefix.resolve(strict=True) != prefix or not prefix.is_dir():
        raise ValueError('Managed comparison prefix must be a canonical directory')
    executable = (prefix / ('python.exe' if os.name == 'nt' else 'bin/python')).resolve(strict=True)
    if not executable.is_relative_to(prefix) or not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError('Managed comparison interpreter must resolve inside its configured prefix')
    return prefix, executable


def run_comparison(options, output, config):
    args = {key: options[key] for key in ('alignment','regions','overlay_alpha','difference_gain') if key in options}
    preview = output / f"slide_{options['slide']:02d}.png"
    destination = output / 'comparison'
    # The configured interpreter stays in the Runner's existing process and
    # filesystem boundary. No activation helper or shared HOME lock is needed.
    prefix, interpreter = comparison_python(config)
    command = [str(interpreter), '-I', '-B', str(Path(__file__).resolve()),
               options['source'], str(preview), str(destination)]
    environment = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1',
                   'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'}
    process = subprocess.run(command, input=json.dumps(args, allow_nan=False), text=True,
                             capture_output=True, timeout=120, check=False, env=environment)
    execution = {'schema': 'paper-studio.visual-comparison-process.v1',
                 'backend': 'direct_configured_managed_python', 'interpreter': str(interpreter),
                 'configured_prefix': str(prefix),
                 'interpreter_sha256': hashlib.sha256(interpreter.read_bytes()).hexdigest(),
                 'isolated': True, 'activation_process_used': False,
                 'inherited_service_permissions': True, 'returncode': process.returncode}
    if process.returncode:
        execution['stderr_tail'] = process.stderr[-1200:]
    else:
        if len(process.stdout.encode('utf-8')) > 8192:
            raise ValueError('Managed comparison returned an oversized runtime identity')
        execution['runtime'] = json.loads(process.stdout)
    with (output/'COMPARISON_PROCESS.json').open('x', encoding='utf-8') as stream:
        json.dump(execution, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    if process.returncode:
        raise ValueError('Visual comparison failed: ' + process.stderr[-1200:])
    runtime = execution['runtime']
    if (Path(runtime['prefix']).resolve() != prefix or not runtime['isolated']
            or Path(runtime['executable']).resolve() != interpreter):
        raise ValueError('Managed comparison interpreter identity changed')
    from ..figures.runtime import PINNED_DEPENDENCIES
    expected = {key: PINNED_DEPENDENCIES[key] for key in ('numpy', 'Pillow')}
    if runtime['dependencies'] != expected:
        raise ValueError('Visual comparison dependency versions differ from the release lock')
    report = json.loads((destination/'VISUAL_COMPARISON.json').read_text(encoding='utf-8'))
    if report['reference']['sha256'] != options['reference_sha256']:
        raise ValueError('Reference content changed during comparison')
    return {'path': 'comparison/VISUAL_COMPARISON.json', 'execution': execution, 'slide': options['slide'],
            'reference_path': options['reference_path'], 'reference_sha256': options['reference_sha256'],
            'canvas_size_px': report['canvas_size_px'], 'metrics': report['metrics'],
            'regions': [{k: r[k] for k in ('name','box_px','metrics')} for r in report['regions']]}


if __name__ == '__main__':
    import importlib.metadata
    import platform
    import runpy
    import sys
    compare_images = runpy.run_path(str(Path(__file__).with_name('visual_compare.py')))['compare_images']
    compare_images(*map(Path, sys.argv[1:4]), **json.load(sys.stdin))
    print(json.dumps({'executable': sys.executable, 'prefix': sys.prefix,
                      'python_version': platform.python_version(),
                      'isolated': bool(sys.flags.isolated),
                      'dependencies': {name: importlib.metadata.version(name) for name in ('numpy', 'Pillow')}}))
