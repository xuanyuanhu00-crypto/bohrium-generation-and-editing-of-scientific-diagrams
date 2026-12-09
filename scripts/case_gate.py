#!/usr/bin/env python3
"""Audit final case fields and bind an independent obligations report to actual exports."""

import argparse
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zlib

from figure_io import PNG_SIGNATURE, canvas_size, digest, pdf_metadata, png_metadata, read_svg, tag


FORMATS = ('svg', 'png', 'pdf')
EDITABLE = {'circle', 'ellipse', 'line', 'path', 'polygon', 'polyline', 'rect', 'text', 'use'}
NON_DRAWING = {'clipPath', 'defs', 'desc', 'mask', 'metadata', 'pattern', 'symbol', 'title'}
JSON_TYPES = {'array': (list,), 'boolean': (bool,), 'integer': (int,), 'null': (type(None),),
              'number': (int, float), 'object': (dict,), 'string': (str,)}
INCOMPLETE = {'blocked', 'error', 'failed', 'incomplete', 'missing', 'partial', 'pending', 'unverified'}


def load_object(path):
    def pairs(entries):
        value = dict(entries)
        if len(value) != len(entries):
            raise ValueError(f'duplicate JSON field in {path.name}')
        return value

    value = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=pairs)
    if not isinstance(value, dict):
        raise ValueError(f'{path.name} must contain a JSON object')
    return value


def field_rules(contract):
    """Return declared field names, required flags and schema descriptors."""
    if isinstance(contract, list):
        for entry in contract:
            if isinstance(entry, str) and entry:
                yield entry, True, None
            elif isinstance(entry, dict) and isinstance(entry.get('name'), str) and entry['name']:
                yield entry['name'], entry.get('required') is not False, entry
            else:
                raise ValueError('an output field must have a nonempty name')
        return
    if not isinstance(contract, dict) or not contract:
        raise ValueError('output_contract must declare its output fields')
    if isinstance(contract.get('fields'), (list, dict)):
        entries = list(field_rules(contract['fields']))
        required = contract.get('required')
        if required is None:
            yield from entries
        elif isinstance(required, list) and all(isinstance(key, str) for key in required):
            specifications = {key: spec for key, _, spec in entries}
            for key in dict.fromkeys([*required, *specifications]):
                yield key, key in required, specifications.get(key)
        else:
            raise ValueError('declared required fields must be a list of names')
        return
    if 'properties' in contract or isinstance(contract.get('required'), list):
        properties = contract.get('properties', {})
        required = contract.get('required', [])
        if not isinstance(properties, dict) or not isinstance(required, list) or any(not isinstance(k, str) for k in required):
            raise ValueError('declared properties or required fields are malformed')
        for key in dict.fromkeys([*required, *properties]):
            yield key, key in required, properties.get(key)
        return
    for key, spec in contract.items():
        yield key, not isinstance(spec, dict) or spec.get('required') is not False, spec


def schema_errors(value, spec, label):
    if isinstance(spec, str):
        spec = {'type': spec}
    if not isinstance(spec, dict):
        return
    kind = spec.get('type')
    kinds = [kind] if isinstance(kind, str) else kind
    if isinstance(kinds, list) and kinds and all(isinstance(k, str) and k in JSON_TYPES for k in kinds):
        if not any(type(value) in JSON_TYPES[k] for k in kinds):
            yield f'{label}: expected {" or ".join(kinds)}'
            return
    if isinstance(value, float) and not math.isfinite(value):
        yield f'{label}: nonfinite number'
    if isinstance(spec.get('enum'), list) and value not in spec['enum']:
        yield f'{label}: value is outside the declared choices'
    if 'const' in spec and value != spec['const']:
        yield f'{label}: value differs from the declared constant'
    if isinstance(value, dict) and ('properties' in spec or isinstance(spec.get('required'), list)):
        for key, required, child in field_rules(spec):
            if key in value:
                yield from schema_errors(value[key], child, f'{label}.{key}')
            elif required:
                yield f'{label}.{key}: missing required field'
    if isinstance(value, list) and isinstance(spec.get('items'), dict):
        for i, child in enumerate(value):
            yield from schema_errors(child, spec['items'], f'{label}[{i}]')


def inspect_svg(path):
    root = read_svg(path)

    def has_editable(node):
        name = tag(node)
        return name in EDITABLE or (name not in NON_DRAWING and any(has_editable(child) for child in node))

    if not has_editable(root):
        raise ValueError('SVG contains no live text or editable vector objects')
    return {'size_mm': [round(size * 25.4, 5) for size in canvas_size(root)]}


def inspect_png(path):
    info = png_metadata(path)
    if min(info['width_px'], info['height_px']) < 1 or not info['color_type']:
        raise ValueError('invalid PNG geometry or color type')
    with path.open('rb') as source:
        if source.read(len(PNG_SIGNATURE)) != PNG_SIGNATURE:
            raise ValueError('invalid PNG signature')
        has_pixels = False
        remaining = path.stat().st_size - len(PNG_SIGNATURE)
        while remaining >= 12:
            length, kind = struct.unpack('>I4s', source.read(8))
            if length > remaining - 12:
                raise ValueError('truncated PNG chunk')
            crc = zlib.crc32(kind)
            pending = length
            while pending:
                part = source.read(min(pending, 1048576))
                if not part:
                    raise ValueError('truncated PNG chunk')
                crc = zlib.crc32(part, crc)
                pending -= len(part)
            if struct.unpack('>I', source.read(4))[0] != crc:
                raise ValueError('PNG chunk failed its CRC')
            remaining -= length + 12
            if kind == b'IDAT' and length:
                has_pixels = True
            if kind == b'IEND' and has_pixels and length == 0:
                return info
    raise ValueError('PNG lacks pixel data or an end chunk')


def inspect_pdf(path):
    info = pdf_metadata(path)
    with path.open('rb') as source:
        source.seek(max(0, path.stat().st_size - 4096))
        tail = source.read().rstrip()
        if b'startxref' not in tail or not tail.endswith(b'%%EOF'):
            raise ValueError('missing PDF cross-reference or end marker')
    return info


INSPECTORS = {'svg': inspect_svg, 'png': inspect_png, 'pdf': inspect_pdf}


def output_path(root, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('artifact path is missing')
    path = (root / value).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f'artifact is missing from the output directory: {value}')
    return path


def audited_path(root, audit, value, expected):
    if expected is not None:
        return output_path(root, expected)
    if not isinstance(value, str) or not value.strip():
        raise ValueError('export audit does not name the artifact')
    candidate = Path(value)
    paths = {path.resolve() for path in (root / candidate, audit.parent / candidate, candidate)
             if path.is_file() and path.resolve().is_relative_to(root)}
    if len(paths) != 1:
        raise ValueError(f'export audit path does not resolve uniquely under the output directory: {value}')
    return paths.pop()


def artifact_paths(node, roles):
    if isinstance(node, str) and Path(node).suffix.lower().removeprefix('.') in roles:
        yield node
    elif isinstance(node, list):
        for child in node:
            yield from artifact_paths(child, roles)
    elif isinstance(node, dict):
        for child in node.values():
            yield from artifact_paths(child, roles)


class Audit:
    def __init__(self):
        self.checks = []

    def add(self, name, ok, detail, **facts):
        state = 'unverified' if ok is None else 'pass' if ok else 'fail'
        self.checks.append({'id': name, 'status': state, 'detail': detail, **facts})

    @property
    def ready(self):
        return all(item['status'] == 'pass' for item in self.checks)


def check_result(qa, case, result):
    case_id = case.get('case_id')
    correct_id = ('case_id' in result and type(case_id) in (str, int) and case_id != ''
                  and type(case_id) is type(result['case_id']) and result['case_id'] == case_id)
    qa.add('case-id', correct_id, 'match the actual input case_id')
    try:
        rules = list(field_rules(case.get('output_contract')))
    except ValueError as error:
        qa.add('output-contract', False, str(error))
        return False
    missing = [field for field, required, _ in rules if required and field not in result]
    errors = [error for field, _, spec in rules if field in result
              for error in schema_errors(result[field], spec, field)]
    if isinstance(case['output_contract'], dict) and case['output_contract'].get('additionalProperties') is False:
        allowed = {field for field, _, _ in rules} | {'case_id'}
        errors.extend(f'{field}: extra field outside the closed contract' for field in sorted(result.keys() - allowed))
    qa.add('output-contract', bool(rules) and not missing and not errors, 'retain original fields and explicit types',
           missing_fields=missing, type_errors=errors)
    status = result.get('status')
    declared_partial = isinstance(status, str) and status.strip().casefold() in INCOMPLETE
    qa.add('declared-status', not declared_partial, 'preserve any declared incomplete outcome', result_status=status)
    return correct_id and bool(rules)


def check_artifacts(qa, result, export, obligations, args):
    root = args.output_dir.resolve()
    observed = {}
    verification = obligations.get('artifacts')
    if not isinstance(verification, dict):
        verification = {}
    for role in FORMATS:
        record = export.get(role) or {}
        evidence = verification.get(role) or {}
        try:
            path = audited_path(root, args.export_audit, record.get('path'), getattr(args, f'expected_{role}'))
            if path.suffix.lower() != f'.{role}':
                raise ValueError(f'unexpected extension for the {role.upper()} artifact')
            fingerprint = digest(path)
            props = INSPECTORS[role](path)
            observed[role] = {'path': path.relative_to(root).as_posix(), 'sha256': fingerprint, **props}
            match = record.get('sha256') == evidence.get('sha256') == fingerprint
            qa.add(f'artifact-{role}', match, 'actual file matches both export and obligations hashes')
        except (OSError, TypeError, AttributeError, ValueError, RuntimeError, ET.ParseError, struct.error,
                subprocess.SubprocessError) as error:
            qa.add(f'artifact-{role}', False, str(error))
    for field, roles in (('editable_source', ('svg',)), ('export_artifact', ('png', 'pdf'))):
        if field not in result:
            continue
        references = sorted(set(artifact_paths(result[field], roles)))
        matches = {observed[role]['path'] for role in roles if role in observed}
        errors = []
        for reference in references:
            try:
                relative = output_path(root, reference).relative_to(root).as_posix()
                if relative not in matches:
                    errors.append(f'{relative} differs from the verified export')
            except (OSError, ValueError) as error:
                errors.append(str(error))
        qa.add(f'reference-{field}', bool(references) and not errors, 'match the result reference to a verified file',
               declared_paths=references, errors=errors)
    return observed


def check_workorder(qa, observed, args):
    svg = observed.get('svg', {})
    for i, name in enumerate(('width_mm', 'height_mm')):
        requested = getattr(args, name)
        if requested is None:
            continue
        actual = svg.get('size_mm', [None, None])[i]
        qa.add(name, None if actual is None else abs(actual - requested) <= .05,
               'compare the editable canvas with the work order', requested=requested, actual=actual)
    if args.dpi is not None:
        png = observed.get('png', {})
        metadata = png.get('dpi')
        pixels = (png.get('width_px'), png.get('height_px'))
        geometry = svg.get('size_mm')
        declared = metadata is not None and all(abs(value - args.dpi) <= .05 for value in metadata)
        measured = geometry is not None and all(actual is not None and abs(actual - round(mm / 25.4 * args.dpi)) <= 1
                                                for actual, mm in zip(pixels, geometry))
        qa.add('dpi', declared and measured, 'check physical DPI metadata and SVG-scaled pixel dimensions',
               requested=args.dpi, actual=metadata, pixels=pixels)
    if args.embedded_fonts:
        fonts = observed.get('pdf', {}).get('fonts')
        qa.add('embedded-fonts', None if not fonts else all(font.get('embedded') for font in fonts),
               'check PDF font embedding when required by the work order')


def evaluate(case, result, export, obligations, args):
    qa = Audit()
    identified = check_result(qa, case, result)
    qa.add('export-status', export.get('status') == 'rendered', 'exporter attests that both previews were produced')
    required, passed = obligations.get('required'), obligations.get('passed')
    complete = (obligations.get('status') == 'ready' and type(required) is int and required > 0
                and type(passed) is int and passed == required)
    qa.add('obligations-status', complete, 'independent checks cover and pass all frozen requirements',
           required=required, passed=passed, reviewed_count=obligations.get('reviewed_count'),
           obligations_status=obligations.get('status'))
    observed = check_artifacts(qa, result, export, obligations, args)
    check_workorder(qa, observed, args)
    status = 'blocked' if not identified else 'ready' if qa.ready else 'partial'
    return {'version': 1, 'case_id': case.get('case_id'), 'status': status, 'artifacts': observed,
            'checks': qa.checks, 'authority': 'checks reported here only; preserve the case result schema and uncertainties'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('case', 'result', 'export-audit', 'obligations-audit', 'output-dir', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    for role in FORMATS:
        parser.add_argument(f'--expected-{role}', help='Use the exact work-order filename, relative to output-dir or absolute')
    for name in ('dpi', 'width-mm', 'height-mm'):
        parser.add_argument('--' + name, type=float)
    parser.add_argument('--embedded-fonts', action='store_true')
    args = parser.parse_args()
    inputs = (args.case, args.result, args.export_audit, args.obligations_audit)
    try:
        if args.report.resolve() in {path.resolve() for path in inputs} or args.report.suffix.lower() != '.json':
            raise ValueError('use a separate JSON path for the gate report')
        if any(value is not None and (not math.isfinite(value) or value <= 0)
               for value in (args.dpi, args.width_mm, args.height_mm)):
            raise ValueError('work-order dimensions and DPI must be positive finite numbers')
        input_names = ('case', 'result', 'export_audit', 'obligations_audit')
        report = evaluate(*(load_object(path) for path in inputs), args)
        report['input_sha256'] = {name: digest(path) for name, path in zip(input_names, inputs)}
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except (OSError, ValueError, TypeError) as error:
        print(f'case gate: {error}', file=sys.stderr)
        return 2
    print(json.dumps({key: report[key] for key in ('case_id', 'status')}, ensure_ascii=False))
    return 0 if report['status'] == 'ready' else 1


if __name__ == '__main__':
    raise SystemExit(main())
