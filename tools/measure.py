#!/usr/bin/env python3
"""Measure the current checkout on macOS. Never mix instrumented and timed runs."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import resource
from statistics import median, quantiles
import subprocess as sp
import tempfile
from time import perf_counter_ns

from check import (ROOT, JS, APPS, WORKLOADS, audit, check_counters, js_toolchain, require, run,
                   profile, verify_native)

OUT = ROOT / 'build/measure'
COUNT = 8192


def section(exe):
    size = run(['size', '-m', exe]).stdout
    return int(re.search(r'Section __text: (\d+)', size)[1])


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def revision(root):
    if not (root / '.git').exists():
        return None
    return run(['git', '-C', root, 'rev-parse', 'HEAD']).stdout.strip()


def distribution(values):
    q1, mid, q3 = quantiles(values, n=4, method='inclusive')
    return dict(median=mid, q1=q1, q3=q3, min=min(values), max=max(values), samples=values)


def timings(cmd, env, expected):
    before = children_ms()
    p = run([*cmd, str(COUNT)], env)
    cpu = children_ms() - before
    require(audit(p.stdout) == expected, f'wrong result from {cmd}')
    require('-profile ' not in p.stderr, 'timing a profiled image')
    samples = [float(s.split()[1]) for s in p.stdout.splitlines() if s.startswith('sample ')]
    require(all(math.isfinite(v) and v > 0 for v in samples), 'invalid sample')
    return samples[3:], cpu


def children_ms():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return 1000 * (usage.ru_utime + usage.ru_stime)


def collections(work, name, env, source, driver, expected):
    # A separate, untimed image samples after the event queue is drained.
    scm = work / f'{name}-gc.scm'
    exe = work / f'{name}-gc'
    run([driver, '--emit-scheme', source, '-o', scm], env)
    with scm.open('a') as out:
        # Scheme and the JS console have independent output buffering.
        out.write('\n(let ((p (current-error-port))) (display "collections " p) '
                  '(write (%gc-count) p) (newline p))\n')
    run([work / 'toolchain/drivers/scheme-aot', '--with-coil-js', scm, '-o', exe], env)
    p = run([exe, '-', str(COUNT)], env)
    require(audit(p.stdout) == expected, 'bad collection run')
    counts = re.findall(r'^collections (\d+)$', p.stderr, re.M)
    require(len(counts) == 1, 'missing GC counter')
    return int(counts[0])


def elapsed(cmd, env):
    start = perf_counter_ns()
    p = run(cmd, env)
    return (perf_counter_ns() - start) / 1e6, p


def application(work, env, name, rounds):
    source = APPS / f'{name}-bundle.js'
    driver = js_toolchain.driver(env, 'coil-js')
    exe = work / name
    stats = work / (name + '-profile')
    build_ms, _ = elapsed([driver, source, '-o', exe], env)
    run([driver, '--specialize', 'profile', source, '-o', stats], env)
    ref = run(['node', source, str(COUNT)]).stdout
    expected = audit(ref)
    instrumented = run([stats, '-', str(COUNT)], env)
    require(audit(instrumented.stdout) == expected, 'bad profile run')
    counters = {}
    for kind in ('field', 'case'):
        if kind + '-profile ' in instrumented.stderr:
            counters.update(profile(instrumented.stderr, kind))
    check_counters(name, counters)
    gc = collections(work, name, env, source, driver, expected)
    # Count zero retains module initialization, 256 audit inputs, output
    # and teardown. Report the whole interval, not a pure VM startup claim.
    startup_reference = audit(run(['node', source, '0']).stdout)
    startup, batches, cpu = {}, {}, {}
    engines = [('coil', [exe, '-']), ('node', ['node', source])]
    for i in range(rounds):
        for engine, cmd in (engines if i % 2 == 0 else reversed(engines)):
            ms, p = elapsed([*cmd, '0'], env)
            require(audit(p.stdout) == startup_reference, 'bad startup result')
            startup.setdefault(engine, []).append(ms)
            samples, used = timings(cmd, env, expected)
            batches.setdefault(engine, []).append(samples)
            cpu.setdefault(engine, []).append(used)
    scores = {}
    for key, series in batches.items():
        scores[key] = dict(startup_audit_ms=distribution(startup[key]),
                           process_cpu_ms=distribution(cpu[key]),
                           warm_batch_ms=distribution([median(v) for v in series]), batches=series)
    result = dict(bundle_sha256=digest(source), records=256, checksum=expected.splitlines()[-1],
                  count=COUNT, build_ms=build_ms, native_text=section(exe),
                  executable_bytes=exe.stat().st_size, collections=gc, profile=counters, **scores)
    print(name, 'batch ms', {e: data['warm_batch_ms']['median'] for e, data in scores.items()},
          'checks passed', flush=True)
    return result


def tier(runs):
    exe = verify_native(OUT)
    cold, compile_ns, table, fixed, routed, deltas, overhead = [], [], [], [], [], [], []
    retained, live, rss = [], [], []
    process_deltas = []
    images = set()
    for _ in range(runs):
        proc = run(['/usr/bin/time', '-l', exe])
        rows = [r.split() for r in proc.stdout.splitlines()]
        require(rows[0][0] == 'cold' and rows[1][0] == 'table', 'missing cold timings')
        require(rows[-1] == ['site', 'ok'], 'site lifetime tests did not finish')
        t, c, m, code, mapped, insts, heap = map(int, rows[0][1:])
        images.add((code, mapped, insts, int(rows[1][1]), int(rows[1][2])))
        cold.append(t + c + m)
        retained.append(heap)
        rss.append(int(re.search(r'(\d+) +maximum resident set size', proc.stderr)[1]))
        paired = []
        for row in rows[2:-1]:
            if row[0] == 'compile':
                compile_ns.append(int(row[1]))
            elif row[0] == 'heap_delta':
                live.append(int(row[1]))
            elif row[0] == 'sample':
                n, a, b, r = map(int, row[1:])
                require(min(n, a, b, r) > 0, 'invalid JIT sample')
                table.append(a / n)
                fixed.append(b / n)
                routed.append(r / n)
                paired.append((a - b) / n)
                overhead.append((r - a) / n)
            else:
                raise ValueError(f'unexpected measurement {row}')
        require(len(paired) == 21, 'incomplete sampling run')
        process_deltas.append(median(paired))
        deltas.extend(paired)
    require(len(images) == 1 and len(compile_ns) == 31 * runs and len(deltas) == 21 * runs
            and len(live) == runs, 'inconsistent JIT samples')
    code, mapped, insts, table_code, table_insts = images.pop()
    gain = median(process_deltas)
    def calls(ns):
        return math.ceil(median(ns) / gain) if gain > 0 else None
    result = dict(executable_sha256=digest(exe), processes=runs, cold_ns=distribution(cold),
                  warm_compile_ns=distribution(compile_ns),
                  table_ns=distribution(table), constant_ns=distribution(fixed),
                  routed_ns=distribution(routed), routed_over_table_ns=distribution(overhead),
                  paired_saving_ns=distribution(deltas), process_saving_ns=distribution(process_deltas),
                  cold_calls=calls(cold),
                  warm_calls=calls(compile_ns), compiler_text_and_driver=section(exe),
                  max_rss_bytes=distribution(rss), code_bytes=code, page_bytes=mapped,
                  cir_instructions=insts, table_bytes=table_code, table_cir_instructions=table_insts,
                  retained_malloc_delta=distribution(retained), after_31_delta=distribution(live))
    print('CIR probe', 'median paired saving in ns', gain, 'estimated warm calls', calls(compile_ns))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, default=7)
    parser.add_argument('--processes', type=int, default=11)
    parser.add_argument('--only', choices=['apps', 'tier'])
    args = parser.parse_args()
    if args.rounds < 2 or args.processes < 2:
        parser.error('measure at least two rounds and two processes')
    for flag in ('SCHEME_GC_STRESS', 'SCHEME_JS_TRACE', 'DECLARATIVE_SHOW'):
        require(flag not in os.environ, f'unset {flag} before measuring')
    OUT.mkdir(parents=True, exist_ok=True)
    report = dict(started_utc=datetime.now(timezone.utc).isoformat(), load_before=os.getloadavg(),
                  platform=platform.platform(), cores=os.cpu_count(),
                  cpu=run(['sysctl', '-n', 'machdep.cpu.brand_string']).stdout.strip(),
                  node_version=run(['node', '-v']).stdout.strip(), compiler=run(['coil', '--version']).stdout.strip(),
                  sources={d.name: revision(d) for d in (ROOT, JS, JS.parent / 'coil-scheme')})
    if args.only != 'tier':
        if not all((APPS / f'{n}-bundle.js').exists() for n in WORKLOADS):
            sp.run([JS / 'bench/js/apps/setup.sh'], check=True)
        with tempfile.TemporaryDirectory(dir=OUT) as tmp:
            work = Path(tmp)
            env, report['toolchain'] = js_toolchain.prepare(work)
            report['apps'] = {name: application(work, env, name, args.rounds) for name in WORKLOADS}
    if args.only != 'apps':
        report['tier'] = tier(args.processes)
    report['load_after'] = os.getloadavg()
    path = OUT / ((args.only or 'results') + '.json')
    path.write_text(json.dumps(report, indent=2) + '\n')
    print(path)


if __name__ == '__main__':
    main()
