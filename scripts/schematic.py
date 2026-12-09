#!/usr/bin/env python3
"""Compose an evidence-linked, layered SVG from a case-specific diagram spec."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET


SVG = 'http://www.w3.org/2000/svg'
INK = 'http://www.inkscape.org/namespaces/inkscape'
ET.register_namespace('', SVG)
ET.register_namespace('inkscape', INK)
INK_ATTR = f'{{{INK}}}'
PORTS = {'left': (-1, 0), 'right': (1, 0), 'top': (0, -1), 'bottom': (0, 1)}
KINDS = {
    'activation': ('arrow', '#176552', False, 'Activation'),
    'inhibition': ('bar', '#992E46', False, 'Inhibition'),
    'flow': ('arrow', '#305374', False, 'Flow or sequence'),
    'association': ('none', '#536579', False, 'Association'),
    'indirect': ('arrow', '#536579', True, 'Indirect relation'),
    'uncertain': ('none', '#6C5979', True, 'Uncertain relation'),
}


def add(parent, tag, attrs=None, text=None):
    item = ET.SubElement(parent, f'{{{SVG}}}{tag}', {k: str(v) for k, v in (attrs or {}).items()})
    item.text = text
    return item


def layer(parent, name):
    return add(parent, 'g', {'id': f'figure-{name}', INK_ATTR + 'groupmode': 'layer',
                             INK_ATTR + 'label': name.capitalize()})


def color(value):
    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        raise ValueError(f'expected six-digit RGB color, got {value!r}')
    return value


def number(value, name, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value) or (positive and value <= 0):
        raise ValueError(f'{name} needs a finite {"positive " if positive else ""}number')
    return value


def box(obj):
    return tuple(number(obj[k], k, k in ('w', 'h')) for k in ('x', 'y', 'w', 'h'))


def contains(outer, inner):
    x, y, w, h = outer
    a, b, c, d = inner
    return x <= a and y <= b and a + c <= x + w and b + d <= y + h


def overlaps(first, second):
    x, y, w, h = first
    a, b, c, d = second
    return x < a + c and a < x + w and y < b + d and b < y + h


def touches_box(start, end, rectangle):
    """Test a segment against an axis-aligned rectangle, including diagonal segments."""
    x, y, w, h = rectangle
    low, high = 0, 1
    for axis, minimum, maximum in ((0, x, x + w), (1, y, y + h)):
        delta = end[axis] - start[axis]
        if delta == 0:
            if not minimum <= start[axis] <= maximum:
                return False
            continue
        before, after = sorted(((minimum - start[axis]) / delta, (maximum - start[axis]) / delta))
        low, high = max(low, before), min(high, after)
        if low > high:
            return False
    return True


def segment_interaction(a, b, c, d):
    """Distinguish shared endpoints from crossings and positive-length overlaps."""
    def side(a, b, p):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    tolerance = 1e-7
    length = math.dist(a, b)
    if length <= tolerance or math.dist(c, d) <= tolerance:
        return None
    ac, ad = side(a, b, c), side(a, b, d)
    if max(abs(ac), abs(ad)) <= tolerance * length:
        axis = max(range(2), key=lambda i: abs(b[i] - a[i]))
        shared_length = min(max(a[axis], b[axis]), max(c[axis], d[axis])) - max(min(a[axis], b[axis]), min(c[axis], d[axis]))
        return 'overlap' if shared_length > tolerance else None
    if {a, b} & {c, d}:
        return None
    if not all(max(min(a[k], b[k]), min(c[k], d[k])) <= min(max(a[k], b[k]), max(c[k], d[k]))
               for k in (0, 1)):
        return None
    return 'crossing' if ac * ad <= 0 and side(c, d, a) * side(c, d, b) <= 0 else None


def port(rectangle, side, gap):
    x, y, w, h = rectangle
    dx, dy = PORTS[side]
    return x + w / 2 + (w / 2 + gap) * dx, y + h / 2 + (h / 2 + gap) * dy


def pair(value):
    x, y = value
    return number(x, 'x'), number(y, 'y')


def route(edge, nodes, previous, canvas):
    a, b = nodes[edge['source']], nodes[edge['target']]
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    dx, dy = (bx + bw / 2) - (ax + aw / 2), (by + bh / 2) - (ay + ah / 2)
    if abs(dx) >= abs(dy):
        defaults = ('right', 'left') if dx >= 0 else ('left', 'right')
    else:
        defaults = ('bottom', 'top') if dy >= 0 else ('top', 'bottom')
    source_side, target_side = edge.get('source_port', defaults[0]), edge.get('target_port', defaults[1])
    start, end = port(a, source_side, 2), port(b, target_side, 2)
    blockers = {k: v for k, v in nodes.items() if k not in (edge['source'], edge['target'])}

    def evaluate(points):
        segments = list(zip(points, points[1:]))
        hits = [k for k, rect in blockers.items() if any(touches_box(p, q, rect) for p, q in segments)]
        crossings, shared_paths = 0, set()
        for p, q in segments:
            for other, r, s in previous:
                interaction = segment_interaction(p, q, r, s)
                if interaction == 'overlap':
                    shared_paths.add(other)
                elif interaction == 'crossing':
                    crossings += 1
        outside = sum(not contains(canvas, (*point, 0, 0)) for point in points)
        distance = sum(math.dist(p, q) for p, q in segments)
        through_endpoints = sum(touches_box(p, q, rectangle) for p, q in segments for rectangle in (a, b))
        score = (outside, through_endpoints, len(hits), len(shared_paths), crossings * 36 + distance + len(segments) * 5)
        return score, hits, crossings, sorted(shared_paths)

    if 'via' in edge:
        routes = [[start, *(pair(p) for p in edge['via']), end]]
    else:
        stub_a, stub_b = port(a, source_side, 16), port(b, target_side, 16)
        mx, my = (stub_a[0] + stub_b[0]) / 2, (stub_a[1] + stub_b[1]) / 2
        lanes_x = [mx, *(v for x, _, w, _ in nodes.values() for v in (x - 20, x + w + 20))]
        lanes_y = [my, *(v for _, y, _, h in nodes.values() for v in (y - 20, y + h + 20))]
        interiors = [[stub_a, stub_b]] if stub_a[0] == stub_b[0] or stub_a[1] == stub_b[1] else []
        interiors.extend([stub_a, (x, stub_a[1]), (x, stub_b[1]), stub_b] for x in lanes_x)
        interiors.extend([stub_a, (stub_a[0], y), (stub_b[0], y), stub_b] for y in lanes_y)
        routes = [[start, *inner, end] for inner in interiors]
    routes = [[p for i, p in enumerate(points) if i == 0 or p != points[i - 1]] for points in routes]
    routes = [points for points in routes if len(points) >= 2]
    if not routes:
        raise ValueError(f'{edge["id"]}: no visible edge; specify distinct endpoints or ports and via')
    points, evaluation = min(((points, evaluate(points)) for points in routes), key=lambda item: item[1][0])
    score, hits, crossings, shared_paths = evaluation
    return points, hits, score[0], score[1], crossings, shared_paths


def evidence_index(data, source_dir):
    index = {key: dict(item) for key, item in data.get('evidence', {}).items()}
    for key, item in index.items():
        item.pop('local_source_status', None)
        for field in ('source', 'locator', 'statement'):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise ValueError(f'evidence {key}: missing {field}')
        source = source_dir / item['source']
        if source.is_file():
            digest = hashlib.sha256()
            with source.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            actual = digest.hexdigest()
            if item.get('sha256', actual) != actual:
                raise ValueError(f'evidence {key}: source checksum differs from the supplied sha256')
            item['sha256'] = actual
        else:
            item.pop('sha256', None)
            item['local_source_status'] = 'not_found_at_spec_path'
    return index


def estimated_width(text, size):
    def glyph_width(char):
        if unicodedata.combining(char):
            return 0
        if unicodedata.east_asian_width(char) in 'WF' or char in 'MW@%':
            return 1
        if char in 'ilI.,:;!| ':
            return 0.33
        return 0.74 if char.isupper() else 0.61

    return sum(map(glyph_width, text)) * size


def add_text(parent, x, y, label, size, *, anchor='start', fill='#172D42', bold=False):
    return add(parent, 'text', {'x': x, 'y': y, 'font-size': size, 'text-anchor': anchor,
                               'fill': fill, 'font-weight': 'bold' if bold else 'normal'}, label)


def mark(defs, marker_ids, style, stroke):
    key = style, stroke
    if key in marker_ids:
        return marker_ids[key]
    marker_id = f'figure-marker-{len(marker_ids) + 1}'
    marker_ids[key] = marker_id
    marker = add(defs, 'marker', {'id': marker_id, 'viewBox': '0 0 10 10', 'refX': 9,
                                  'refY': 5, 'markerWidth': 8, 'markerHeight': 8,
                                  'markerUnits': 'userSpaceOnUse', 'orient': 'auto'})
    if style == 'bar':
        add(marker, 'path', {'d': 'M9 0 V10', 'fill': 'none', 'stroke': stroke, 'stroke-width': 2})
    else:
        add(marker, 'path', {'d': 'M0 0 L10 5 L0 10 Z', 'fill': stroke})
    return marker_id


def relationship_style(edge, defs, marker_ids):
    endpoint, default_color, default_dash, _ = KINDS[edge['kind']]
    stroke = color(edge.get('stroke', default_color))
    attrs = {'stroke': stroke, 'stroke-width': 2, 'fill': 'none', 'stroke-linejoin': 'round'}
    if edge.get('dashed', default_dash):
        attrs['stroke-dasharray'] = '7 5'
    if endpoint != 'none':
        attrs['marker-end'] = f'url(#{mark(defs, marker_ids, endpoint, stroke)})'
    return attrs


def compose(data, source_dir):
    width = number(data.get('width', 960), 'width', True)
    height = number(data.get('height', 540), 'height', True)
    width_mm = number(data.get('width_mm', 180), 'width_mm', True)
    canvas = (0, 0, width, height)
    evidence = evidence_index(data, source_dir)
    groups = data.get('groups', [])
    nodes = data.get('nodes', [])
    edges = data.get('edges', [])
    if not nodes:
        raise ValueError('add at least one node')
    ids = set()
    warnings = []
    blockers = []
    elements = {}
    for obj in [*groups, *nodes, *edges]:
        key = obj['id']
        if not re.fullmatch(r'[A-Za-z_][\w.-]*', key) or key.startswith('figure-') or key in ids:
            raise ValueError(f'invalid, reserved or duplicate ID {key!r}')
        ids.add(key)
        links = obj.get('evidence', [])
        if not isinstance(links, list) or not set(links) <= evidence.keys():
            raise ValueError(f'{key}: evidence must list defined evidence IDs')
        if not links:
            blockers.append(f'{key}: no evidence reference')
        elements[key] = {'evidence': links}
    for key, item in evidence.items():
        if 'local_source_status' in item:
            message = f'{key}: source could not be read relative to the specification'
            (blockers if any(key in row['evidence'] for row in elements.values()) else warnings).append(message)

    root = ET.Element(f'{{{SVG}}}svg', {'width': f'{width_mm:.8g}mm', 'height': f'{width_mm * height / width:.8g}mm',
                                       'viewBox': f'0 0 {width} {height}', 'version': '1.1',
                                       'font-family': data.get('font', 'DejaVu Sans, sans-serif')})
    defs = add(root, 'defs')
    marker_ids = {}
    background = layer(root, 'background')
    if 'background' in data:
        add(background, 'rect', {'width': width, 'height': height, 'fill': color(data['background'])})
    if data.get('title'):
        add(root, 'title', text=data['title'])
        add_text(background, 24, 34, data['title'], 23, bold=True)
    regions, paths, shapes, labels, legend = (layer(root, name) for name in
                                               ('groups', 'relationships', 'nodes', 'labels', 'legend'))
    group_boxes = {obj['id']: box(obj) for obj in groups}
    node_boxes = {obj['id']: box(obj) for obj in nodes}

    def object_group(parent, obj):
        return add(parent, 'g', {'id': obj['id'], 'data-evidence': ' '.join(elements[obj['id']]['evidence'])})

    for obj in groups:
        key = obj['id']
        x, y, w, h = group_boxes[key]
        if not contains(canvas, (x, y, w, h)):
            warnings.append(f'{key}: group extends outside the canvas')
        g = object_group(regions, obj)
        add(g, 'rect', {'x': x, 'y': y, 'width': w, 'height': h, 'rx': 10,
                        'fill': color(obj.get('fill', '#F1F5F9')), 'stroke': '#A8B8C6'})
        if estimated_width(obj['label'], 15) > w - 24 or h < 28:
            warnings.append(f'{key}: group label may overflow its region')
        add_text(g, x + 12, y + 22, obj['label'], 15, bold=True)

    previous_segments = []
    overlap_pairs = []
    label_boxes = {}
    legend_styles = {}
    for edge in edges:
        key, kind = edge['id'], edge['kind']
        if kind not in KINDS or any(edge[k] not in node_boxes for k in ('source', 'target')):
            raise ValueError(f'{key}: unsupported kind or missing source/target node')
        elements[key].update(source=edge['source'], target=edge['target'], kind=kind)
        points, hits, outside, through, cross_count, shared_paths = route(edge, node_boxes, previous_segments, canvas)
        segments = list(zip(points, points[1:]))
        previous_segments.extend((key, begin, end) for begin, end in segments)
        if shared_paths:
            overlap_pairs.extend({'earlier': other, 'later': key} for other in shared_paths)
            blockers.append(f'{key}: positive-length path overlap with {", ".join(shared_paths)}')
        if hits or outside or through or cross_count:
            warnings.append(f'{key}: inspect route (other nodes={hits}, outside={outside}, '
                            f'endpoint penetrations={through}, earlier path crossings={cross_count})')
        g = object_group(paths, edge)
        style = relationship_style(edge, defs, marker_ids)
        legend_styles[(kind, style['stroke'], 'stroke-dasharray' in style)] = style
        geometry = 'M ' + ' L '.join(f'{p[0]:.6g} {p[1]:.6g}' for p in points)
        add(g, 'path', {'d': geometry, **style})
        if edge.get('label'):
            start, end = max(segments, key=lambda segment: math.dist(*segment))
            label = edge['label']
            size = number(edge.get('font_size', 15), 'font_size', True)
            length = estimated_width(label, size) + 6

            def label_box(position):
                x, y = position
                return x - length / 2, y - size, length, size + 3

            mid_x, mid_y = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
            if 'label_at' in edge:
                position = pair(edge['label_at'])
            else:
                if abs(end[1] - start[1]) > abs(end[0] - start[0]):
                    offset = length / 2 + 9
                    candidates = [(mid_x + offset, mid_y + size / 3), (mid_x - offset, mid_y + size / 3)]
                else:
                    candidates = [(mid_x, mid_y - 9), (mid_x, mid_y + size + 7)]
                occupied = [*node_boxes.values(), *label_boxes.values()]
                position = min(candidates, key=lambda p: (
                    not contains(canvas, label_box(p)),
                    sum(overlaps(label_box(p), rect) for rect in occupied),
                ))
            x, y = position
            label_boxes[key] = label_box(position)
            caption = add_text(labels, x, y, label, size, anchor='middle')
            caption.set('id', f'figure-label-{key}')
            caption.set('data-for', key)

    placed = {}
    for obj in nodes:
        key = obj['id']
        x, y, w, h = rect = node_boxes[key]
        if not contains(canvas, rect):
            warnings.append(f'{key}: node extends outside the canvas')
        if 'group' in obj:
            group = obj['group']
            elements[key]['group'] = group
            if group not in group_boxes or not contains(group_boxes[group], rect):
                warnings.append(f'{key}: node lies outside its declared group {group!r}')
        for other, prior in placed.items():
            if overlaps(rect, prior):
                warnings.append(f'{key}: overlaps node {other}')
        placed[key] = rect
        g = object_group(shapes, obj)
        add(g, 'rect', {'x': x, 'y': y, 'width': w, 'height': h, 'rx': 9,
                        'fill': color(obj.get('fill', '#FFFFFF')),
                        'stroke': color(obj.get('stroke', '#375770')), 'stroke-width': 1.7})
        size = number(obj.get('font_size', 18), 'font_size', True)
        lines = obj['label'] if isinstance(obj['label'], list) else obj['label'].split('\n')
        if not lines or any(not line.strip() for line in lines):
            raise ValueError(f'{key}: empty node label')
        line_height = size * 1.2
        if max(estimated_width(line, size) for line in lines) > w - 16 or len(lines) * line_height > h - 10:
            warnings.append(f'{key}: label may overflow the node')
        centre_x = x + w / 2
        baseline = y + h / 2 - (len(lines) - 1) * line_height / 2 + size * 0.34
        caption = add_text(g, centre_x, baseline, None, size, anchor='middle', bold=True)
        for line_no, line in enumerate(lines):
            add(caption, 'tspan', {'x': centre_x, 'y': baseline + line_no * line_height}, line)

    positioned_labels = {}
    for key, rect in label_boxes.items():
        if not contains(canvas, rect):
            warnings.append(f'{key}: edge label may extend outside the canvas')
        for other, occupied in {**node_boxes, **positioned_labels}.items():
            if overlaps(rect, occupied):
                warnings.append(f'{key}: edge label may overlap {other}')
        positioned_labels[key] = rect

    if data.get('legend'):
        entries = []
        for (kind, _, dashed), style in legend_styles.items():
            caption = KINDS[kind][3]
            if dashed != KINDS[kind][2]:
                caption += ' (dashed)' if dashed else ' (solid)'
            entries.append((caption, style, estimated_width(caption, 14) + 72))
        rows = [[]]
        active = 22
        for caption, style, span in entries:
            if active + span > width - 18 and rows[-1]:
                rows.append([])
                active = 22
            rows[-1].append((active, caption, style))
            active += span
        for row, entries in enumerate(rows):
            y = height - 24 - 22 * (len(rows) - 1 - row)
            for x, caption, style in entries:
                add(legend, 'path', {'d': f'M{x} {y - 4} h32', **style})
                add_text(legend, x + 42, y, caption, 14)
            if any(overlaps((0, y - 17, width, 22), rect) for rect in [*node_boxes.values(), *label_boxes.values()]):
                warnings.append('legend may overlap the diagram; increase the bottom margin')

    return root, {'version': '1.1.0', 'status': 'partial' if blockers else 'ready',
                  'evidence': evidence, 'elements': elements, 'warnings': warnings,
                  'blocking_issues': blockers, 'edge_overlap_pairs': overlap_pairs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spec', type=Path)
    parser.add_argument('--svg', type=Path, required=True)
    parser.add_argument('--audit', type=Path)
    parser.add_argument('--allow-partial', action='store_true', help='Write a preview with explicit partial status for review')
    args = parser.parse_args()
    try:
        paths = [path.resolve() for path in (args.spec, args.svg, args.audit) if path is not None]
        if len(set(paths)) != len(paths):
            raise ValueError('specification, SVG and audit must use separate paths')
        data = json.loads(args.spec.read_text(encoding='utf-8-sig'))
        root, audit = compose(data, args.spec.resolve().parent)
        message = json.dumps(audit, ensure_ascii=False, indent=2) + '\n'
        if args.audit:
            args.audit.parent.mkdir(parents=True, exist_ok=True)
            args.audit.write_text(message, encoding='utf-8')
        if audit['blocking_issues'] and not args.allow_partial:
            raise ValueError('review required: ' + '; '.join(audit['blocking_issues']))
        if audit['status'] == 'partial':
            root.set('data-review-status', 'partial')
        ET.indent(root, space='  ')
        args.svg.parent.mkdir(parents=True, exist_ok=True)
        ET.ElementTree(root).write(args.svg, encoding='utf-8', xml_declaration=True)
        print(json.dumps({'svg': str(args.svg), 'status': audit['status'], 'warnings': audit['warnings'],
                          'blocking_issues': audit['blocking_issues']}, ensure_ascii=True))
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.exit(2, f'schematic: {error}\n')


if __name__ == '__main__':
    main()
