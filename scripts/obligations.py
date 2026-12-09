#!/usr/bin/env python3
"""Check a frozen case checklist against local sources and actual exported artifacts."""

import argparse
import csv
from decimal import Decimal, InvalidOperation
import importlib.util
import json
import math
from pathlib import Path
import re
from subprocess import TimeoutExpired
import xml.etree.ElementTree as ET
from zipfile import BadZipFile

import figure_io
from schematic import segment_interaction


NUMBER = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?'
PATH_TOKEN = re.compile(r'[MmLlHhVv]|' + NUMBER)
REFERENCE = re.compile(r'''url\(\s*["']?#([^\s"'()]+)["']?\s*\)''')
INSPECTION_METHODS = {'model_visual', 'human_visual', 'model_table', 'human_table'}


def words(text):
    return ' '.join(text.split())


def includes(text, phrase):
    if not isinstance(phrase, str) or not words(phrase):
        raise ValueError('an expected phrase must be nonempty')
    phrase = words(phrase)
    left = r'(?<!\w)' if phrase[0].isascii() and phrase[0].isalnum() else ''
    right = r'(?!\w)' if phrase[-1].isascii() and phrase[-1].isalnum() else ''
    return re.search(left + re.escape(phrase) + right, words(text)) is not None


def outcome(state, **observed):
    return {'status': state, **observed}


def pdf_text(path, page=None):
    args = ['-f', page, '-l', page] if page else []
    try:
        text = figure_io.read_tool('pdftotext', *args, path, '-')
    except TimeoutExpired:
        text = None
    if text is not None:
        return text
    if importlib.util.find_spec('pypdf'):
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
        try:
            document = PdfReader(path)
            if page is not None:
                return document.pages[page - 1].extract_text()
            return '\n'.join(item.extract_text() for item in document.pages)
        except (PyPdfError, OSError) as error:
            raise ValueError(f'could not read PDF text: {path}') from error
    if importlib.util.find_spec('fitz'):
        import fitz
        try:
            with fitz.open(path) as document:
                if page is not None:
                    return document[page - 1].get_text()
                return '\n'.join(item.get_text() for item in document)
        except RuntimeError as error:
            raise ValueError(f'could not read PDF text: {path}') from error
    return None


def observed_source(entry, facts, mechanical_limit):
    inspection = entry.get('inspection')
    if inspection is None:
        return outcome('unverified', **facts, diagnostic=mechanical_limit)
    if not isinstance(inspection, dict) or inspection.get('method') not in INSPECTION_METHODS:
        return outcome('fail', **facts, diagnostic='inspection needs a declared model/human visual/table method')
    observation = inspection.get('observed')
    decision = inspection.get('decision')
    if not isinstance(observation, str) or not observation.strip() or decision not in ('supports', 'uncertain', 'contradicts'):
        return outcome('fail', **facts, diagnostic='inspection needs the observed content and a supported decision')
    status = {'supports': 'reviewed', 'uncertain': 'unverified', 'contradicts': 'fail'}[decision]
    return outcome(status, **facts, inspection=inspection, mechanical_limit=mechanical_limit)


def workbook_cell(path, rule, evidence, facts):
    if path.suffix.lower() != '.xlsx' or not re.fullmatch(r'[A-Za-z]{1,3}[1-9]\d{0,6}', rule['cell']):
        return outcome('fail', **facts, diagnostic='XLSX selector needs a workbook and a single Excel cell')
    if not importlib.util.find_spec('openpyxl'):
        return observed_source(evidence, facts, 'openpyxl was unavailable for workbook cell verification')
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            cell = workbook[rule['sheet']][rule['cell']]
            value = cell.value
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, ValueError) as error:
        return outcome('fail', **facts, diagnostic=f'cannot read selected workbook cell: {error}')
    actual = str(value) if value is not None else None
    expected = str(rule['value']) if rule['value'] is not None else None
    matches = actual == expected
    if not matches and type(value) in (int, float):
        try:
            matches = Decimal(actual) == Decimal(expected)
        except (TypeError, InvalidOperation):
            pass
    return outcome('pass' if matches and value is not None else 'fail', **facts, method='xlsx worksheet and cell',
                   worksheet=rule['sheet'], cell=rule['cell'], value=actual)


def source_check(entry, base):
    path = (base / entry['source']).resolve()
    locator = entry['locator']
    if not isinstance(locator, str) or not locator.strip():
        return outcome('fail', path=str(path), diagnostic='source locator is empty')
    if not path.is_file():
        return outcome('fail', path=str(path), locator=locator, diagnostic='source file is missing')
    digest = figure_io.digest(path)
    facts = {'path': str(path), 'locator': locator, 'sha256': digest}
    if 'sha256' in entry and entry['sha256'] != digest:
        return outcome('fail', **facts, diagnostic='source SHA-256 mismatch')
    line = re.fullmatch(r'lines?\s+(\d+)(?:\s*[-–—]\s*(\d+))?', locator.strip(), re.I)
    page = re.fullmatch(r'page\s+(\d+)', locator.strip(), re.I)
    suffix = path.suffix.lower()
    if 'xlsx' in entry:
        return workbook_cell(path, entry['xlsx'], entry, facts)
    if 'csv' in entry:
        if suffix not in ('.csv', '.tsv'):
            return outcome('fail', **facts, diagnostic='CSV row selector needs CSV or TSV')
        rule = entry['csv']
        with path.open(newline='', encoding='utf-8-sig') as file:
            reader = csv.DictReader(file, delimiter='\t' if suffix == '.tsv' else ',')
            if not {rule['key_column'], rule['column']} <= set(reader.fieldnames or []):
                return outcome('fail', **facts, diagnostic='selected column does not exist')
            rows = [(reader.line_num, row) for row in reader if row[rule['key_column']] == str(rule['key'])]
        if len(rows) != 1:
            return outcome('fail', **facts, diagnostic='source row key is absent or not unique')
        row_number, row = rows[0]
        value = row[rule['column']]
        if value != str(rule['value']):
            return outcome('fail', **facts, source_row=row_number, value=value, diagnostic='source cell mismatch')
        if line and not int(line[1]) <= row_number <= int(line[2] or line[1]):
            return outcome('fail', **facts, source_row=row_number, value=value,
                           diagnostic='CSV key is outside the claimed line range')
        return outcome('pass', **facts, source_row=row_number, value=value, method='csv key and cell')
    if line and suffix in ('.txt', '.md', '.rst', '.csv', '.tsv'):
        data = path.read_text(encoding='utf-8-sig').splitlines()
        first, last = int(line[1]), int(line[2] or line[1])
        if not 1 <= first <= last <= len(data):
            return outcome('fail', **facts, diagnostic='source line range is outside the file')
        text = '\n'.join(data[first - 1:last])
    elif page and suffix == '.pdf':
        if int(page[1]) < 1:
            return outcome('fail', **facts, diagnostic='source page must be positive')
        try:
            text = pdf_text(path, int(page[1]))
        except IndexError:
            return outcome('fail', **facts, diagnostic='source page is outside the file')
        except ValueError as error:
            return outcome('fail', **facts, diagnostic=str(error))
        if not text or ('inspection' in entry and 'quote' not in entry):
            return observed_source(entry, facts, 'PDF panel semantics require visual inspection')
    else:
        return observed_source(entry, facts, 'source exists, locator requires review for this format')
    if not words(text):
        return outcome('fail', **facts, diagnostic='source locator is empty')
    if 'quote' in entry and not includes(text, entry['quote']):
        return outcome('fail', **facts, diagnostic='quote does not match the selected source text')
    return outcome('pass', **facts, method='exact quote located' if 'quote' in entry else 'locator resolved')


class EditableFigure:
    def __init__(self, path):
        root = figure_io.read_svg(path)
        self.parents = {child: node for node in root.iter() for child in node}
        self.items = {}
        self.labels = {}
        for node in root.iter():
            key = node.get('id')
            if key:
                if key in self.items:
                    raise ValueError(f'duplicate SVG ID: {key}')
                self.items[key] = node
            if node.get('data-for'):
                self.labels.setdefault(node.attrib['data-for'], []).append(node)

    def chain(self, node):
        while node is not None:
            yield node
            node = self.parents.get(node)

    def visible(self, node):
        for item in self.chain(node):
            style = dict(part.split(':', 1) for part in item.get('style', '').split(';') if ':' in part)
            properties = {key.strip().lower(): value.strip().lower() for key, value in style.items()}
            hidden = (properties.get('display', item.get('display')) == 'none' or
                      properties.get('visibility', item.get('visibility')) in ('hidden', 'collapse'))
            opacity = properties.get('opacity', item.get('opacity')) or '1'
            if figure_io.tag(item) in ('defs', 'symbol', 'clipPath', 'mask', 'marker') or hidden or _zero(opacity):
                return False
        return True

    def text(self, key):
        def visible_words(node):
            if not self.visible(node):
                return ''
            return (node.text or '') + ''.join(visible_words(child) + (child.tail or '') for child in node)

        elements = [self.items[key], *self.labels.get(key, [])]
        return ' '.join(visible_words(item) for node in elements for item in node.iter() if figure_io.tag(item) == 'text')

    def child(self, key, kinds):
        nodes = [node for node in self.items[key].iter() if figure_io.tag(node) in kinds and self.visible(node)]
        if len(nodes) != 1:
            raise ValueError(f'{key}: expected one visible {" or ".join(kinds)}')
        return nodes[0]

    def marker(self, path):
        style = {k.strip(): value.strip() for k, value in
                 (value.split(':', 1) for value in path.get('style', '').split(';') if ':' in value)}
        if any(style.get(name, path.get(name, '')) not in ('', 'none') for name in ('marker-start', 'marker-mid')):
            return 'unexpected-marker'
        ref = style.get('marker-end', path.get('marker-end', ''))
        if ref in ('', 'none'):
            return 'none'
        identifier = REFERENCE.fullmatch(ref)
        marker = self.items.get(identifier[1]) if identifier else None
        if marker is None or figure_io.tag(marker) != 'marker':
            return 'unresolved'
        shapes = [node for node in marker if figure_io.tag(node) in ('path', 'line', 'polygon')]
        if len(shapes) != 1:
            return 'unverified'
        shape = shapes[0]
        kind = figure_io.tag(shape)
        if kind == 'line':
            return 'bar' if _same_x(shape.get('x1', '0'), shape.get('x2', '0')) else 'unverified'
        if kind == 'polygon':
            return 'arrow' if len(re.findall(NUMBER, shape.get('points', ''))) == 6 else 'unverified'
        data = shape.get('d', '')
        if re.search(r'[Zz]\s*$', data):
            triangle = polyline(data.strip()[:-1])
            if len(triangle) == 4 and triangle[0] == triangle[-1]:
                triangle.pop()
            return 'arrow' if len(triangle) == 3 else 'unverified'
        points = polyline(data)
        return 'bar' if len(points) == 2 and _same_x(points[0][0], points[1][0]) else 'unverified'

    def path_points(self, path):
        if any(item.get('transform') for item in self.chain(path)):
            raise ValueError('route geometry with SVG transforms needs separate verification')
        if figure_io.tag(path) == 'line':
            return [(float(path.get(x, '0')), float(path.get(y, '0'))) for x, y in (('x1', 'y1'), ('x2', 'y2'))]
        if figure_io.tag(path) == 'polyline':
            numbers = [float(value) for value in re.findall(NUMBER, path.attrib['points'])]
            if len(numbers) < 4 or len(numbers) % 2:
                raise ValueError('invalid polyline coordinates')
            return list(zip(numbers[::2], numbers[1::2]))
        return polyline(path.attrib['d'])

    def rectangle(self, key):
        node = self.child(key, ('rect',))
        if any(item.get('transform') for item in self.chain(node)):
            raise ValueError('transformed node boundary needs separate verification')
        return tuple(float(node.get(name, '0')) for name in ('x', 'y', 'width', 'height'))


def _zero(value):
    return bool(re.fullmatch(r'[+\-]?0*(?:\.0+)?%?', value) and re.search('0', value))


def _same_x(a, b):
    return math.isclose(float(a), float(b), abs_tol=1e-6)


def polyline(data):
    tokens = PATH_TOKEN.findall(data)
    if re.sub(r'[,\s]+', '', PATH_TOKEN.sub('', data)) or not tokens or tokens[0] not in ('M', 'm'):
        raise ValueError('route check supports one linear SVG path (M/L/H/V)')
    points = []
    x, y = 0.0, 0.0
    i = 0
    command = ''
    while i < len(tokens):
        if tokens[i] in 'MmLlHhVv':
            command = tokens[i]
            i += 1
        kind = command.upper()
        if command in ('M', 'm') and points:
            raise ValueError('paths with multiple subpaths need separate verification')
        step = 2 if kind in ('M', 'L') else 1
        a = [float(value) for value in tokens[i:i + step]]
        if len(a) != step or not all(math.isfinite(value) for value in a):
            raise ValueError('incomplete or non-finite path coordinates')
        i += step
        relative = command.islower()
        if kind in ('M', 'L', 'H'):
            x = a[0] + (x if relative else 0)
        if kind in ('M', 'L', 'V'):
            y = a[-1] + (y if relative else 0)
        points.append((x, y))
        if kind == 'M':
            command = 'l' if relative else 'L'
    if len(points) < 2:
        raise ValueError('route contains fewer than two points')
    return points


def at_boundary(point, rectangle, tolerance):
    x, y = point
    left, top, w, h = rectangle
    nearest_x = min(max(x, left), left + w)
    nearest_y = min(max(y, top), top + h)
    if (nearest_x, nearest_y) == point:
        distance = min(x - left, left + w - x, y - top, top + h - y)
    else:
        distance = math.hypot(x - nearest_x, y - nearest_y)
    return distance <= tolerance


def assertion(rule, figure, sources, rendered_text):
    checks = {}
    key = rule['object_id']
    node = figure.items.get(key)
    if node is None:
        return outcome('fail', target=key, diagnostic='required editable SVG object is missing')
    if not figure.visible(node):
        return outcome('fail', target=key, diagnostic='required SVG object is hidden')
    refs = rule.get('evidence', [])
    if not isinstance(refs, list) or not refs or any(ref not in sources for ref in refs):
        return outcome('fail', target=key, diagnostic='required object has no defined evidence')
    actual = node.get('data-evidence')
    if actual is not None and not set(refs) <= set(actual.split()):
        return outcome('fail', target=key, diagnostic='SVG evidence IDs differ from the frozen checklist')
    source_states = [sources[ref]['status'] for ref in refs]
    checks['evidence'] = combined_state(source_states)
    if 'label' in rule:
        checks['svg_label'] = 'pass' if includes(figure.text(key), rule['label']) else 'fail'
    if 'pdf_label' in rule:
        checks['pdf_label'] = ('unverified' if rendered_text is None else
                               'pass' if includes(rendered_text, rule['pdf_label']) else 'fail')
    observed = {}
    if {'endpoint', 'source_id', 'target_id'} & rule.keys():
        try:
            path = figure.child(key, ('path', 'line', 'polyline'))
            if 'endpoint' in rule:
                mark = observed['actual_endpoint'] = figure.marker(path)
                checks['edge_endpoint'] = ('unverified' if mark == 'unverified' else
                                           'pass' if mark == rule['endpoint'] else 'fail')
            if 'source_id' in rule or 'target_id' in rule:
                route = figure.path_points(path)
                tolerance = float(rule.get('tolerance', 8))
                if not math.isfinite(tolerance) or tolerance < 0:
                    raise ValueError('endpoint tolerance must be finite and nonnegative')
                for name, point in (('source_id', route[0]), ('target_id', route[-1])):
                    if name in rule:
                        target = rule[name]
                        checks[name] = ('pass' if target in figure.items and
                                        at_boundary(point, figure.rectangle(target), tolerance) else 'fail')
        except (KeyError, ValueError) as error:
            checks['edge_geometry'] = 'unverified'
            observed['geometry_detail'] = str(error)
    state = combined_state(checks.values())
    return outcome(state, target=key, evidence=refs, checks=checks, **observed)


def combined_state(states):
    for state in ('fail', 'unverified', 'reviewed'):
        if state in states:
            return state
    return 'pass'


def separate_paths(figure, keys):
    if len(keys) != 2 or keys[0] == keys[1]:
        return outcome('fail', objects=keys, diagnostic='route comparison requires two different object IDs')
    if any(key not in figure.items for key in keys):
        return outcome('fail', objects=keys, diagnostic='required route is missing')
    try:
        one, two = [figure.path_points(figure.child(key, ('path', 'line', 'polyline'))) for key in keys]
    except (KeyError, ValueError) as error:
        return outcome('unverified', objects=keys, diagnostic=str(error))
    overlaps = sum(segment_interaction(a, b, c, d) == 'overlap'
                   for a, b in zip(one, one[1:]) for c, d in zip(two, two[1:]))
    return outcome('fail' if overlaps else 'pass', objects=keys, coincident_segments=overlaps)


def edit_scope(before, after, rule):
    if before is None:
        return outcome('unverified', diagnostic='edit scope needs the unmodified original SVG')
    diff = figure_io.diff(before, after)
    extra = {key: sorted(set(diff[key]) - set(rule.get(key, []))) for key in ('modified', 'added', 'removed', 'reparented')}
    structural = diff['unaddressed_structure_changed'] and not rule.get('allow_unaddressed', False)
    required_changes = set(rule.get('must_change', []))
    changed = set(diff['modified'] + diff['added'] + diff['removed'] + diff['reparented'])
    missing = sorted(required_changes - changed)
    return outcome('fail' if any(extra.values()) or structural or missing else 'pass',
                   unexpected=extra, unpermitted_structure_change=structural, required_changes_missing=missing,
                   comparison=diff)


def png_check(path, svg, target_dpi):
    if path is None:
        return outcome('unverified', diagnostic='PNG artifact was not provided')
    actual = figure_io.png_metadata(path)
    width, height = figure_io.canvas_size(figure_io.read_svg(svg))
    expected = [round(width * target_dpi), round(height * target_dpi)]
    actual_size = [actual['width_px'], actual['height_px']]
    dimensions = all(abs(a - b) <= 1 for a, b in zip(expected, actual_size))
    resolution = bool(actual.get('dpi')) and all(abs(value - target_dpi) < 0.04 for value in actual['dpi'])
    return outcome('pass' if dimensions and resolution else 'fail', expected_px=expected, actual_px=actual_size,
                   expected_dpi=target_dpi, actual_dpi=actual.get('dpi'))


def validate(contract, svg, *, original_svg=None, pdf=None, png=None):
    contract, svg = Path(contract), Path(svg)
    files = {'contract': contract, 'svg': svg, 'original_svg': original_svg, 'pdf': pdf, 'png': png}
    files = {name: Path(path).resolve() for name, path in files.items() if path is not None}
    artifacts = {name: {'path': str(path), 'sha256': figure_io.digest(path)} for name, path in files.items()}
    data = json.loads(contract.read_text(encoding='utf-8-sig'))
    rules = data['assertions']
    if not isinstance(rules, list) or not rules or any(not rule.get('id') for rule in rules):
        raise ValueError('contract must list identified scientific assertions before editing or rendering')
    if len({rule['id'] for rule in rules}) != len(rules):
        raise ValueError('assertion IDs must be unique')
    sources = {key: source_check(entry, contract.resolve().parent) for key, entry in data['evidence'].items()}
    figure = EditableFigure(svg)
    rendered_text = None
    pdf_issue = None
    if 'pdf' in files and any('pdf_label' in rule for rule in rules):
        try:
            rendered_text = pdf_text(files['pdf'])
        except ValueError as error:
            pdf_issue = str(error)
    checks = [{'id': 'assertion:' + rule['id'], **assertion(rule, figure, sources, rendered_text)} for rule in rules]
    if pdf_issue:
        checks.append({'id': 'pdf_readability', **outcome('fail', diagnostic=pdf_issue)})
    checks += [{'id': f'routes:{index + 1}', **separate_paths(figure, ids)}
               for index, ids in enumerate(data.get('separate_paths', []))]
    if 'edit' in data:
        checks.append({'id': 'edit_structure', **edit_scope(files.get('original_svg'), svg, data['edit'])})
    if 'png_dpi' in data:
        dpi = float(data['png_dpi'])
        if not math.isfinite(dpi) or dpi <= 0:
            raise ValueError('png_dpi must be finite and positive')
        checks.append({'id': 'png_size_and_resolution', **png_check(files.get('png'), svg, dpi)})
    covered = {rule['object_id'] for rule in rules}
    ungrounded = set(data.get('scientific_ids', [])) - covered
    ungrounded.update(key for key, node in figure.items.items() if node.get('data-evidence') is not None and
                      (not node.get('data-evidence', '').split() or any(ref not in sources or sources[ref]['status'] == 'fail'
                       for ref in node.get('data-evidence', '').split())))
    checks.append({'id': 'declared_scientific_objects',
                   **outcome('fail' if ungrounded else 'pass', ungrounded_ids=sorted(ungrounded))})
    issues = [check['id'] for check in checks if check['status'] not in ('pass', 'reviewed')]
    reviewed = [check['id'] for check in checks if check['status'] == 'reviewed']
    return {'status': 'partial' if issues else 'ready', 'required': len(checks), 'passed': len(checks) - len(issues),
            'reviewed_count': len(reviewed), 'reviewed_checks': reviewed, 'checks': checks, 'sources': sources,
            'ungrounded_ids': sorted(ungrounded), 'errors': issues,
            'artifacts': artifacts, 'limitations': ['Geometry checks cover linear, untransformed paths and node rectangles.',
            'SVG inline visibility and PDF text are checked where requested. Inspect actual renders for overlap and visibility.',
            'Edit scope checks addressable SVG structure. Independently compare rendered pixels for visual spillover.',
            'Reviewed source findings are documented inspection judgments, distinct from machine-verified facts.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', required=True, type=Path)
    parser.add_argument('--svg', required=True, type=Path)
    parser.add_argument('--original-svg', type=Path)
    parser.add_argument('--pdf', type=Path)
    parser.add_argument('--png', type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    paths = (args.contract, args.svg, args.original_svg, args.pdf, args.png)
    if args.out.resolve() in {path.resolve() for path in paths if path is not None}:
        parser.error('report must use a separate path')
    try:
        report = validate(args.contract, args.svg, original_svg=args.original_svg, pdf=args.pdf, png=args.png)
    except (OSError, TypeError, KeyError, ValueError, ET.ParseError) as error:
        report = {'status': 'blocked', 'required': 0, 'passed': 0, 'checks': [],
                  'artifacts': {}, 'errors': [str(error)]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: report[key] for key in ('status', 'passed', 'required')}, ensure_ascii=False))
    return {'ready': 0, 'partial': 1, 'blocked': 2}[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
