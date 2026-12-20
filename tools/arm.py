"""Find a JS expression in the Scheme image and inspect its actual ARM64 words."""

import re
import subprocess


def intervals(assembly, line, column):
    # Location constants and the map from PC ranges to location constants.
    location = rf'\.set scs(\d+), sco\d+\+5\n\.quad 395023,scs\d+,{2*line},{2*column},scs\d+,\d+,\d+'
    for entry in re.finditer(location, assembly):
        for span in re.finditer(r'\.quad scs(\d+)\+(\d+), (\d+), scs' + entry[1] + r'\n', assembly):
            yield tuple(map(int, span.groups()))


def disassemble(assembly, proc):
    label = f'\n.alt_entry scs{proc}\nscs{proc}:\n'
    body = assembly.split(label, 1)[1]
    body = re.split(r'\n\.(?:section|text|data|p2align|alt_entry)\b', body, maxsplit=1)[0]
    words, data = [], []
    for line in body.splitlines():
        if line.startswith('.long '):
            for word in line[6:].split(','):
                words.append(None)
                data.append(' '.join(f'0x{b:02x}' for b in int(word).to_bytes(4, 'little')))
        elif line.strip():
            if line.startswith('.'):
                raise ValueError(f'unexpected directive in code: {line}')
            words.append(line)  # one relocatable instruction
    result = subprocess.run(['llvm-mc', '--disassemble', '--triple=arm64-apple-darwin',
                             '--mattr=+v8.5a'], input='\n'.join(data) + '\n',
                            capture_output=True, check=True, text=True)
    if result.stderr:
        raise ValueError(result.stderr[:512])
    decoded = iter(' '.join(s.split()) for s in result.stdout.splitlines()
                   if s.strip() and not s.lstrip().startswith('.section'))
    code = [next(decoded) if w is None else w for w in words]
    if next(decoded, None) is not None:
        raise ValueError('unexpected extra instructions')
    return code


def verify_pair(assembly, source, receiver, slots):
    lhs, rhs = receiver + '.position', receiver + '.lineStart'
    pos = source.index(f'{lhs} === {rhs}')
    line = source.count('\n', 0, pos) + 1
    col = pos - source.rfind('\n', 0, pos)
    first = list(intervals(assembly, line, col))
    second = {(p, off) for p, off, _ in intervals(assembly, line, col + len(lhs) + 5)}
    loads = re.compile(r'ldur x\d+, \[(x\d+), #(\d+)\]')
    # Both storage representations are addressed from a tagged owner.
    # The object has eight more tagged header fields than a vector.
    vector = tuple(3 + 8 * i for i in slots)
    inline = tuple(67 + 8 * i for i in slots)
    pairs, code = {}, {}
    for proc, off, length in first:
        if length != 4 or (proc, off + 4) not in second:
            continue
        if proc not in code:
            code[proc] = disassemble(assembly, proc)
        ins = code[proc]
        at = off // 4
        a, b = (loads.fullmatch(ins[at + i]) for i in range(2))
        if a and b and a[1] == b[1]:
            pairs[proc, at] = (a[1], (int(a[2]), int(b[2])))

    # Trace the storage branch to both pairs in the same procedure.
    # A matching pair at another source site cannot satisfy this check.
    for (proc, at), (owner, offsets) in pairs.items():
        if offsets != vector or at < 3:
            continue
        ins = code[proc]
        storage = re.fullmatch(rf'ldur {owner}, \[(x\d+), #27\]', ins[at - 3])
        branch = re.fullmatch(r'b\.eq #(-?\d+)', ins[at - 1])
        if not storage or ins[at - 2] != f'cmp {owner}, #27' or not branch:
            continue
        other = at - 1 + int(branch[1]) // 4
        if pairs.get((proc, other)) != (storage[1], inline):
            continue
        for i in range(at - 1, max(-1, at - 16), -1):
            if not re.fullmatch(r'cmp x\d+, #3', ins[i]):
                continue
            path = ins[i:at]
            reads = [x for x in path if x.startswith('ld')]
            branches = [(i + n, op) for n, op in enumerate(path) if op.startswith(('b.', 'cb', 'tb'))]
            if len(reads) != 2 or not reads[0].endswith(f'[{storage[1]}, #11]'):
                continue
            if len(branches) != 3 or any(x.startswith('bl') for x in path):
                continue
            # Invalid token and stale shape must reach the same miss.
            targets = [pos + int(op.rsplit('#', 1)[1]) // 4 for pos, op in branches[:2]]
            if targets[0] == targets[1] and targets[0] not in (at, other):
                return '\n'.join(path + ins[at:at+2] + ins[other:other+2]) + '\n'
    raise ValueError(f'{receiver} lacks a shared layout guard and storage branch at {line},{col}')


def verify_invoice(assembly, source):
    """Follow the learned, safe-integer, ordinary-worker edge to its indirect call."""
    lhs = 'o.debit'
    pos = source.index(lhs + ' + o.credit')
    line, col = source.count('\n', 0, pos) + 1, pos - source.rfind('\n', 0, pos)
    second = {(proc, off) for proc, off, _ in intervals(assembly, line, col + len(lhs) + 3)}
    paths = []
    for proc, off, length in intervals(assembly, line, col):
        if length > 16 or (proc, off + length) not in second:
            continue
        ins = disassemble(assembly, proc)
        path, i = [], off // 4
        # Conditional branches in this region test the positive tags,
        # non-zero rejection masks, and the unsigned safe-integer range.
        while 0 <= i < len(ins) and len(path) < 80:
            op = ins[i]
            path.append(op)
            if op.startswith(('blr ', 'bl ', 'ret')):
                break
            branch = re.fullmatch(r'(b(?:\.\w+)?|cbn?z \w+,|tbn?z \w+, #\d+,) #(-?\d+)', op)
            if branch and branch[1] in ('b', 'b.eq', 'b.ls'):
                i += int(branch[2]) // 4
            else:
                i += 1
        if (not path[-1].startswith('blr ') or sum(op.endswith(', #9') and op.startswith('cmp ') for op in path) != 1
                or sum('36028797018963964' in op for op in path) != 1
                or any(re.fullmatch(r'cmp x\d+, #3', op) for op in path)
                or sum('lsl #2' in op for op in path) != 2):
            raise ValueError('unexpected guarded call sequence:\n' + '\n'.join(path))
        paths.append('\n'.join(path))
    if len(paths) != 2:
        raise ValueError('missing inline or backing learned path')
    return '\n\n'.join(paths) + '\n'


def verify_predicate(assembly, source):
    """Check the call-free integer path and shared identity miss in readPlainScalar."""
    pos = source.index('is_WHITE_SPACE(ch)', source.index('function readPlainScalar('))
    line, col = source.count('\n', 0, pos) + 1, pos - source.rfind('\n', 0, pos)
    spans = {(proc, off // 4): count // 4 for proc, off, count in intervals(assembly, line, col)}
    images = {}
    for (proc, start), size in spans.items():
        if proc not in images:
            images[proc] = disassemble(assembly, proc)
        ins = images[proc]
        section = ins[start:start + size]
        # The declaration's weak key must be live and identical to
        # the just-loaded global. All guard failures reach the call.
        target = re.fullmatch(r'ldur (x\d+), \[x\d+, #3\]', ins[start - 1]) if start else None
        if not target:
            continue
        for i, op in enumerate(section):
            if not re.fullmatch(r'cmp w\d+, #23', op) or i + 11 >= len(section):
                continue
            key = re.fullmatch(r'ldur (x\d+), \[x\d+, #3\]', section[i+2])
            if not key or section[i+3] != f'cmp {key[1]}, #67' or section[i+5] != f'cmp {target[1]}, {key[1]}':
                continue
            branches = [re.fullmatch(rf'b\.{cond} #(-?\d+)', section[i+j])
                        for j, cond in ((1, 'ne'), (4, 'eq'), (6, 'ne'))]
            if not all(branches):
                continue
            misses = {start + i + j + int(b[1]) // 4 for j, b in zip((1, 4, 6), branches)}
            if len(misses) != 1:
                continue
            miss = misses.pop()
            if not any(s.startswith(('bl ', 'blr ')) for s in ins[miss:miss + spans.get((proc, miss), 0)]):
                continue
            # The tagged range check for the mask over 9 and 32.
            branch = re.fullmatch(r'b\.lo #(-?\d+)', section[i+11])
            if not branch or not section[i+9].endswith(', #18') or not section[i+10].endswith(', #124'):
                continue
            hit = start + i + 11 + int(branch[1]) // 4
            mask = ins[hit:hit + spans.get((proc, hit), 0)]
            path = [ins[start-1]] + section[:i+12] + mask
            if (sum(s.startswith('lsr ') for s in mask) == 2
                    and any(s.startswith('and ') and s.endswith(', #0x2') for s in mask)
                    and not any(s.startswith(('bl ', 'blr ')) for s in path)):
                return '\n'.join(path) + '\n'
    raise ValueError(f'missing guarded integer predicate at {line},{col}')
