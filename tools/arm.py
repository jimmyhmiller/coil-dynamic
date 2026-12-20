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
    # Relative to the tagged, traced owner. Both vector and object have
    # a header. The object has eight more tagged header fields.
    expected = {tuple(3 + 8 * (i + base) for i in slots) for base in (0, 8)}
    observed, code, listing = set(), {}, []
    for proc, off, length in first:
        if length != 4 or (proc, off + 4) not in second:
            continue
        if proc not in code:
            code[proc] = disassemble(assembly, proc)
        ins = code[proc]
        at = off // 4
        a, b = (loads.fullmatch(ins[at + i]) for i in range(2))
        if a and b and a[1] == b[1]:
            observed.add((int(a[2]), int(b[2])))
            listing.append('\n'.join(ins[at:at+2]))
    if observed != expected:
        raise ValueError(f'{receiver} lacks adjacent loads at {line},{col} ({expected}, saw {observed})')
    # From the token test to the fall-through pair, only shape and
    # current storage may be read. In particular no property sites.
    for proc, off, _ in first:
        if proc not in code:
            continue
        ins = code[proc]
        at = off // 4
        for i in range(at - 1, max(-1, at - 16), -1):
            if not re.match(r'cmp x\d+, #3$', ins[i]):
                continue
            path = ins[i:at]
            reads = [x for x in path if x.startswith('ld')]
            branches = [x for x in path if x.startswith(('b.', 'cb', 'tb'))]
            if (len(reads) == 2 and reads[0].endswith(', #11]') and reads[1].endswith(', #27]')
                    and len(branches) == 3 and all(not x.startswith('bl') for x in path)):
                return '\n'.join(path + listing) + '\n'
    raise ValueError('expected a shared token and shape guard followed by one storage choice')
