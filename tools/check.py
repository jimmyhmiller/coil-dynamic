#!/usr/bin/env python3
"""Run Coil unit tests, differential JS execution and ARM64 code checks on macOS."""

import argparse
import difflib
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

from arm import verify_invoice, verify_pair, verify_predicate
from cir import comparison
import refusals

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT.parent / 'coil-js'
SCHEME = ROOT.parent / 'coil-scheme'
APPS = JS / 'out/js/apps'
OUT = ROOT / 'build/check'
WORKLOADS = ('yaml', 'orders', 'changes')
HELD_OUT = ('decimal', 'equal', 'group', 'markdown', 'routes', 'stable', 'versions')
sys.path.insert(0, str(JS / 'tools'))
import js_toolchain


def run(cmd, env=None, **kw):
    return sp.run(cmd, text=True, capture_output=True, check=True, timeout=300, env=env,
                  cwd=ROOT, **kw)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def audit(stdout):
    checks = [s for s in stdout.splitlines() if s.startswith('check ')]
    results = [s.split(maxsplit=2)[2] for s in stdout.splitlines() if s.startswith('sample ')]
    require(len(checks) == 256 and len(results) == 8 and len(set(results)) == 1, 'incomplete app output')
    return '\n'.join(checks + results)


def profile(stderr, prefix='field'):
    rows = [s for s in stderr.splitlines() if s.startswith(prefix + '-profile ')]
    require(len(rows) == 1, stderr or 'no field counters')
    return {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', rows[0])}


def check_counters(name, counters):
    c = counters
    if 'fixed_hits' in c:
        require(c['rejected'] + c['stale'] == c['fixed_misses'], c)
        require(sum(c[k] for k in ('inline_fills', 'backing_fills', 'nonordinary', 'absent',
                                   'accessor', 'disabled')) == c['learned_misses'], c)
        require(c['fixed_backing'] <= c['fixed_hits'], c)
    if name == 'fields':
        require(c['fixed_hits'] == 1 and not c['fixed_misses'], c)
    elif name == 'observed':
        require(c['learned_hits'] == 99 and c['inline_fills'] == c['learned_misses'] == 1, c)
    elif name == 'behavior':
        require(c['rejected'] > 0 and c['fixed_hits'] > c['fixed_backing'] > 0, c)
        require(c['completed'] == c['fixed_misses'] - 1, c)  # a throwing getter
    elif name == 'observations':
        require(all(c[k] for k in ('backing_fills', 'inline_fills', 'accessor', 'absent',
                                    'nonordinary', 'disabled', 'learned_hits')), c)
        require(c['completed'] == c['learned_misses'] - 1, c)  # null receiver
    elif name == 'invoice':
        require(c['learned_hits'] == 2 and c['learned_misses'] == 1, c)
    elif name == 'calls':
        require(c['accessor'] == 1, c)
    elif name == 'guards':
        require(c['inline_hits'] == 14 and c['inline_misses'] == 3, c)
    elif name == 'yaml':
        require(c['fixed_hits'] >= 1000 and c['fixed_backing'] > 0, c)
        require(c['inline_hits'] >= 1000 and c['inline_misses'] == 0, c)
    elif name == 'orders':
        require(c['learned_hits'] > 100 and c['learned_misses'] == 1, c)
    if name in ('yaml', 'changes'):
        require(c['packed_hits'] > 1000, c)
    if name in ('getters', 'orders', 'changes'):
        require(c['getter_hits'] > 0 and c['getter_misses'] > 0, c)
    elif name == 'invoice':
        require(c['sum_hits'] == 2 and c['sum_misses'] == 1, c)
        require(c['call_hits'] == 3, c)
    elif name == 'calls':
        require(c['call_hits'] > 0 and c['call_misses'] > 0, c)
        require(c['packed_hits'] > 0 and c['packed_misses'] > 0, c)
    elif name == 'observed':
        require(c['sum_hits'] == 100 and not c['sum_misses'], c)


def verify(env, work, name, source, app=False):
    args = ['256'] if app else []
    normalize = audit if app else lambda text: text
    reference = normalize(run(['node', source, *args]).stdout)
    require(reference, f'empty reference for {name}')
    for mode in ('off', 'on', 'profile'):
        path = work / f'{name}-{mode}'
        scm = path.with_suffix('.scm')
        result = run([js_toolchain.driver(env, 'coil-js'), '--emit-scheme', '--specialize', mode,
                      source, '-o', scm], env)
        code = scm.read_text()
        require(code and '(define' in code, 'empty translation')
        if mode == 'profile':
            for fragment in ('case-rule project fixed', 'case-rule project observed',
                             'case-rule checked sum', 'case-rule invoke method', 'case-rule invoke getter',
                             'case-rule inline predicate', 'guard (%js-original? callee token)',
                             'case-rule invoke packed', 'pack on miss [collect] (vector callee receiver arguments)',
                             'target (%js-worker/u callee)', 'live left right', 'on throw unwind'):
                require(fragment in result.stderr, f'missing rule description {fragment}')
        else:
            require('case-rule ' not in result.stderr, f'unexpected diagnostics in {path}')
        matched = '%js-field-layout?' in code or '%js-pair-layout?' in code
        if mode == 'off' or name in ('guards', 'getters'):
            require(not matched, f'unexpected pair in {path}')
        elif not app or name in ('yaml', 'orders'):
            require(matched, f'expected pair in {path}')
        if name == 'getters':
            require(('(%js-cached-getter ' in code) == (mode != 'off'), f'getter mode in {path}')
        if name in ('guards', 'yaml'):
            require(('(%js-original? ' in code) == (mode != 'off'), f'inline mode in {path}')
            require(('(weak-cons ' in code) == (mode != 'off'), f'declaration token in {path}')
            if name == 'guards' and mode != 'off':
                require(code.count('(%js-original? ') == 1 and code.count('(weak-cons ') == 1,
                        'effectful or defaulted predicate was inlined')
        if mode == 'on' and name in ('fields', 'yaml', 'invoice'):
            asm = run([work / 'toolchain/scheme-asm', scm, '--serial'], env).stdout
            receiver, slots = ('s', (0, 1)) if name == 'fields' else ('state', (10, 12))
            listing = (verify_invoice(asm, source.read_text()) if name == 'invoice'
                       else verify_pair(asm, source.read_text(), receiver, slots))
            (OUT / f'{name}.arm64').write_text(listing)
            if name == 'yaml':
                (OUT / 'predicate.arm64').write_text(verify_predicate(asm, source.read_text()))
            (OUT / f'{name}.s').write_text(asm)
            (OUT / f'{name}.scm').write_text(code)
        run([work / 'toolchain/drivers/scheme-aot', '--with-coil-js', scm, '-o', path], env)
        for stress in ([False] if app else [False, True]):
            proc = run([path, *(['-'] if app else []), *args],
                       dict(env, SCHEME_GC_STRESS='1') if stress else env)
            actual = normalize(proc.stdout)
            if reference != actual:
                diff = difflib.unified_diff(reference.splitlines(), actual.splitlines(), lineterm='')
                raise ValueError(f'{path} stress={stress}\n' + '\n'.join(diff)[:2000])
            if mode == 'profile':
                counts = profile(proc.stderr) if matched else {}
                if 'case-profile ' in proc.stderr:
                    counts.update(profile(proc.stderr, 'case'))
                check_counters(name, counts)
                if not stress:
                    (OUT / f'{name}.profile').write_text(result.stderr + proc.stderr)
            else:
                require('-profile ' not in proc.stderr, f'unexpected profiling in {path}')
    print(f'{name} matches Node' + (' (256 checks, 8 batches)' if app else ' (normal and GC stress)'),
          flush=True)


def verify_options(env, work):
    driver = js_toolchain.driver(env, 'coil-js')
    scm = work / 'options.scm'
    args = [driver, '--emit-scheme', '--specialize']
    end = [ROOT / 'examples/invoice.js', '-o', scm]
    for mode in ('--no-opt', '--compact'):
        result = run([*args, 'profile', mode, *end], env)
        code = scm.read_text()
        require('(define' in code and '%js-add' in code, 'missing generic program')
        require(not any(word in code for word in ('%js-pair-layout?', '%js-safe-sum?', '%js-worker?'))
                and 'case-rule ' not in result.stderr, f'failed to honor {mode}')
    bad = sp.run([*args, 'typo', *end], env=env, text=True, capture_output=True)
    require(bad.returncode != 0 and '--specialize on|off|profile' in bad.stderr, 'bad mode accepted')
    guards = ROOT / 'tests/guards.js'
    for flag in ('--no-opt', '--compact', '--preserve-frames'):
        run([*args, 'profile', flag, guards, '-o', scm], env)
        code = scm.read_text()
        require('(define' in code and 'marker' in code and '(%js-original? ' not in code
                and '(weak-cons ' not in code, f'inlining across {flag}')
    # A script with a prelude uses the module graph's declaration path.
    prelude, exe = work / 'prelude.js', work / 'graph'
    prelude.write_text('void 0\n')
    run([driver, '--prelude', prelude, '--specialize', 'profile', guards, '-o', exe], env)
    proc = run([exe], dict(env, SCHEME_GC_STRESS='1'))
    require(proc.stdout == run(['node', guards]).stdout, 'graph call results differ')
    check_counters('guards', profile(proc.stderr, 'case'))


def verify_scheme(env, work, hashes):
    # Use a plain Scheme installation so an accidental dependency on the
    # JavaScript extension cannot make this second client appear to work.
    sp.run(['make', '-s', '-j1', 'aot'], cwd=SCHEME, check=True)
    for name in ('scheme-asm', 'scheme-runtime.a'):
        artifact = work / name
        shutil.copy2(SCHEME / 'build' / name, artifact)
        hashes['scheme/' + name] = hashlib.sha256(artifact.read_bytes()).hexdigest()
    scm, obj, exe = OUT / 'numbers.scm', work / 'numbers.o', work / 'numbers'
    scm.write_text(run(['coil', 'run', 'examples/scheme.coil']).stdout)
    require('(if (and (fixnum? x) (fixnum? y)) (%fx-lt/u x y) (< x y))' in scm.read_text(), 'missing Scheme case')
    for compact in (False, True):
        flags = ['--compact', '--serial'] if compact else []
        compile_env = dict(env, DECLARATIVE_SHOW='scheme') if compact else env
        p = run([work / 'scheme-asm', scm, '--object', obj, *flags], compile_env)
        if compact:
            (OUT / 'numbers.cir').write_text(comparison(p.stdout))
        run(['cc', obj, SCHEME / 'src/entry.c', work / 'scheme-runtime.a', '-o', exe])
        for runtime in (env, dict(env, SCHEME_GC_STRESS='1')):
            require(run([exe], runtime).stdout.splitlines() == ['#t', '#f', '#t', '#f', '#t'], 'Scheme comparison')
    print('Scheme comparison handles fixnums, floats and big integers', flush=True)


def verify_native(out):
    exe = out / 'tier'
    sp.run(['coil', 'build', 'src/main.coil', '--release', '-O3', '-o', exe],
           cwd=ROOT / 'tier', check=True)
    report = run([exe, '--cir']).stdout
    require(report.splitlines()[-1] == 'site ok', 'site tests did not finish')
    cir, marker, _ = report.partition('\ncold ')
    require(marker and all(f'; {kind}-slots as CIR' in cir for kind in ('constant', 'table')),
            'missing slot projection CIR')
    (out / 'slots.cir').write_text(cir + '\n')
    print('Native guards, table encodings, publication and retirement passed', flush=True)
    return exe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apps', action='store_true', help='also check YAML, orders and changes')
    parser.add_argument('--all-apps', action='store_true', help='check all ten application bundles')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sp.run(['coil', 'test'], cwd=ROOT, check=True)
    workloads = WORKLOADS + HELD_OUT if args.all_apps else WORKLOADS if args.apps else ()
    if not all((APPS / f'{n}-bundle.js').exists() for n in workloads):
        sp.run([JS / 'bench/js/apps/setup.sh'], check=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        env, hashes = js_toolchain.prepare(work)
        refusals.verify(ROOT, work)
        verify_options(env, work)
        verify_scheme(env, work, hashes)
        hashes['tier'] = hashlib.sha256(verify_native(OUT).read_bytes()).hexdigest()
        (OUT / 'toolchain.json').write_text(json.dumps(hashes, indent=2) + '\n')
        for source in sorted(ROOT.glob('examples/*.js')) + sorted(ROOT.glob('tests/*.js')):
            verify(env, work, source.stem, source)
        for name in workloads:
            verify(env, work, name, APPS / f'{name}-bundle.js', app=True)


if __name__ == '__main__':
    try:
        main()
    except sp.CalledProcessError as exc:
        print(exc.stdout or '', exc.stderr or '', file=sys.stderr)
        raise
