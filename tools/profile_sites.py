#!/usr/bin/env python3
"""Map macOS sample leaf PCs to the compact locations in native Coil JS executables."""

from bisect import bisect_right
from collections import Counter
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import re
from select import select
from struct import unpack_from
import subprocess as sp
import tempfile
import tty

from check import ROOT, APPS, JS, WORKLOADS, audit, js_toolchain, require, run
from measure import digest, revision

OUT = ROOT / 'build/profiles'
COUNT = 120000
SECONDS = 3
INTERVAL_MS = 1


def sections(image):
    """Read the sections and pointer format needed by this macOS arm64 object build."""
    require(unpack_from('<II', image) == (0xfeedfacf, 0x100000c), 'expected arm64 Mach-O')
    at, data, formats = 32, {}, set()
    for _ in range(unpack_from('<I', image, 16)[0]):
        command, size = unpack_from('<II', image, at)
        if command == 0x19:  # LC_SEGMENT_64
            for i in range(unpack_from('<I', image, at+64)[0]):
                name, _, addr, length, offset = unpack_from('<16s16sQQI', image, at+72+80*i)
                key = name.rstrip(b'\0')
                if key in (b'__text', b'__data', b'__sc_lines'):
                    data[key] = addr, offset, length
        if command == 0x80000034:  # LC_DYLD_CHAINED_FIXUPS
            start = unpack_from('<I', image, at+8)[0]
            segments = start + unpack_from('<I', image, start+4)[0]
            count = unpack_from('<I', image, segments)[0]
            for rel in unpack_from(f'<{count}I', image, segments+4):
                if rel:
                    formats.add(unpack_from('<H', image, segments+rel+6)[0])
        at += size
    require(formats == {6}, 'expected DYLD_CHAINED_PTR_64_OFFSET')
    require(len(data) == 3, 'expected text, static data and compact source locations')
    base = data[b'__text'][0] - data[b'__text'][1]
    require(all(addr - offset == base and offset + length <= len(image)
                for addr, offset, length in data.values()), 'unsupported section layout')
    return {name: (start, start + length) for name, (_, start, length) in data.items()}


def locations(image, bundle):
    # Mirror coil-js/src/runtime/stack-map.hh. Image-relative rebases put
    # the address in the low 36 bits. The upper bits link the dyld chain.
    parts = sections(image)
    text, end = parts[b'__text']
    data, limit = parts[b'__data']
    at, stop = parts[b'__sc_lines']

    def offset(word):
        require(word >> 63 == 0, 'unexpected external reference')
        return word & ((1 << 36) - 1)

    def string(word):
        if word == 3:  # Scheme false
            return ''
        p = offset(word) - 5
        require(data <= p < limit and p % 8 == 0 and image[p+1] == 5, 'expected a Scheme string')
        n = unpack_from('<Q', image, p)[0] >> 16
        require(p + 8 + 4*n <= limit, 'invalid source name')
        return image[p+8:p+8+4*n].decode('utf-32-le')

    rows = []
    while at < stop:
        proc, file, name, first, _, n, width = unpack_from('<QQQIIII', image, at)
        at += 40
        width = width or 16
        require(n and width in (4, 8, 16) and at+n*width <= stop, 'invalid location group')
        source = string(file).split('/')[-1]
        require(source == bundle.name, f'unexpected source {source}')
        label = string(name) or '(anonymous)'
        for _ in range(n):
            if width == 4:
                bits = unpack_from('<I', image, at)[0]
                pos = (bits & 2047) * 4
                length = ((bits >> 11 & 255) + 1) * 4
                line, col = first + (bits >> 19 & 63), bits >> 25
            elif width == 8:
                pos, length, line, col = unpack_from('<4H', image, at)
                pos, length = pos * 4, (length + 1) * 4
            else:
                pos, length, line, col = unpack_from('<4I', image, at)
            start = offset(proc) + pos
            require(text <= start < start + length <= end, 'PC interval outside executable code')
            rows.append((start, start + length, label, line, col))
            at += width
        at = (at+7) & ~7
    rows.sort()
    require(at == stop and rows and all(a[1] <= b[0] for a, b in zip(rows, rows[1:])),
            'missing or overlapping PC intervals')
    source = bundle.read_text().splitlines()
    require(all(1 <= row[3] <= len(source) for row in rows), 'location outside the input bundle')
    return rows


def leaves(report):
    """macOS sample uses inclusive visit counts. Subtract the direct children once."""
    base = int(re.search(r'^Load Address:\s+(\S+)', report, re.M)[1], 16)
    graph = report.split('Call graph:\n', 1)[1].split('Total number in stack', 1)[0]
    threads = re.split(r'(?=^    \d+ Thread_)', graph, flags=re.M)
    workers = [t for t in threads if 'scheme_run_context ' in t]
    require(len(workers) == 1, 'expected one Scheme worker thread')
    total = int(workers[0].split()[0])
    stack, result = [], Counter()
    for line in workers[0].splitlines():
        if not line.strip():
            continue
        row = re.fullmatch(r'([ !:+|]+)(\d+) (.+)', line)
        require(row and len(row[1]) % 2 == 0, f'unexpected sample row {line[:100]}')
        depth, visits = (len(row[1])-4) // 2, int(row[2])
        require(0 <= depth <= len(stack), 'missing parent in sample tree')
        del stack[depth:]
        if stack:
            stack[-1][1] -= visits
            require(stack[-1][1] >= 0, 'invalid child count')
            result[stack[-1][0]] -= visits
        addr = re.search(r'\[(0x[0-9a-fA-F]+)\]', row[3])
        pc = int(addr[1], 16) - base if addr else -1
        result[pc] += visits
        stack.append([pc, visits])
    require(sum(result.values()) == total and total > 0, 'incomplete sample tree')
    return +result


def summarize(pcs, rows):
    functions, sites = Counter(), Counter()
    for pc, count in pcs.items():
        index = bisect_right(rows, (pc+1,)) - 1
        if index >= 0 and pc < rows[index][1]:
            _, _, fn, line, col = rows[index]
            functions[fn] += count
            sites[f'{fn} {line}:{col}'] += count
    total, mapped = sum(pcs.values()), sum(functions.values())
    require(0 < mapped <= total, 'no matching guest source locations')
    return dict(worker_samples=total, mapped=mapped, unmapped=total-mapped,
                functions=dict(functions.most_common()), sites=dict(sites.most_common()))


def collect(exe, env, report):
    # A pipe can buffer the entire audit until process exit. A private
    # terminal makes console output line-buffered without changing JS.
    reader, writer = os.openpty()
    output = bytearray()
    with os.fdopen(reader, 'rb') as stream, os.fdopen(writer, 'wb') as console:
        tty.setraw(writer)
        with sp.Popen([exe, '-', str(COUNT)], stdout=console, env=env) as proc:
            console.close()
            sampled = False
            try:
                while True:
                    require(select([stream], [], [], 60)[0], 'timed out waiting for guest output')
                    try:
                        chunk = os.read(reader, 65536)
                    except OSError as exc:
                        if exc.errno != errno.EIO:
                            raise
                        break  # Slave terminal closed.
                    if not chunk:
                        break
                    output.extend(chunk)
                    # Only seven short result lines remain after the first
                    # batch. No startup or full-result audit enters the trace.
                    if not sampled and b'\nsample ' in output:
                        run(['/usr/bin/sample', str(proc.pid), str(SECONDS), str(INTERVAL_MS),
                             '-file', report])
                        sampled = True
                require(proc.wait(timeout=30) == 0 and sampled, f'failed to profile {exe.name}')
            finally:
                if proc.poll() is None:
                    proc.kill()
    return output.decode()


def profile(name, env, work):
    bundle, exe = APPS / f'{name}-bundle.js', work / name
    run([js_toolchain.driver(env, 'coil-js'), '--specialize', 'on', bundle, '-o', exe], env)
    rows = locations(exe.read_bytes(), bundle)
    expected = audit(run(['node', bundle, str(COUNT)]).stdout)
    report = work / f'{name}.sample'
    require(audit(collect(exe, env, report)) == expected, f'bad output for {name}')
    counts = summarize(leaves(report.read_text()), rows)
    require(counts['worker_samples'] >= 1000, f'too few worker samples for {name}')
    print(name, counts['mapped'], 'of', counts['worker_samples'], list(counts['functions'].items())[:4],
          flush=True)
    return dict(bundle_sha256=digest(bundle), executable_sha256=digest(exe), **counts)


def main():
    for flag in ('SCHEME_GC_STRESS', 'SCHEME_JS_TRACE', 'DECLARATIVE_SHOW'):
        require(flag not in os.environ, f'unset {flag} before profiling')
    OUT.mkdir(exist_ok=True, parents=True)
    if not all((APPS / f'{n}-bundle.js').is_file() for n in WORKLOADS):
        sp.run([JS / 'bench/js/apps/setup.sh'], check=True)
    with tempfile.TemporaryDirectory(dir=OUT) as work:
        env, tools = js_toolchain.prepare(Path(work))
        data = dict(started_utc=datetime.now(timezone.utc).isoformat(),
                    count=COUNT, duration_seconds=SECONDS, interval_ms=INTERVAL_MS, toolchain=tools,
                    sources={d.name: revision(d) for d in (ROOT, JS, JS.parent / 'coil-scheme')},
                    apps={name: profile(name, env, Path(work)) for name in WORKLOADS})
    (OUT / 'profiles.json').write_text(json.dumps(data, indent=2) + '\n')


if __name__ == '__main__':
    main()
