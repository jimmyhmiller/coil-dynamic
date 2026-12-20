#!/usr/bin/env python3
"""Run Coil unit tests, differential JS execution and ARM64 code checks on macOS."""

import argparse
import difflib
import json
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile

from arm import verify_pair

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT.parent / 'coil-js'
APPS = JS / 'out/js/apps'
OUT = ROOT / 'build/check'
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


def profile(stderr):
    rows = [s for s in stderr.splitlines() if s.startswith('field-profile ')]
    require(len(rows) == 1, stderr or 'no field counters')
    return {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', rows[0])}


def check_counters(name, counters):
    c = counters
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
    elif name == 'yaml':
        require(c['fixed_hits'] >= 1000 and c['fixed_backing'] > 0, c)
    elif name == 'orders':
        require(c['learned_hits'] > 100 and c['learned_misses'] == 1, c)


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
        matched = '%js-field-layout?' in code or '%js-pair-layout?' in code
        if mode == 'off' or name == 'guards':
            require(not matched, f'unexpected pair in {path}')
        elif name not in ('changes',):
            require(matched, f'expected pair in {path}')
        if mode == 'on' and name in ('fields', 'yaml'):
            asm = run([work / 'toolchain/scheme-asm', scm, '--serial'], env).stdout
            receiver, slots = ('s', (0, 1)) if name == 'fields' else ('state', (10, 12))
            listing = verify_pair(asm, source.read_text(), receiver, slots)
            (OUT / f'{name}.arm64').write_text(listing)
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
            if mode == 'profile' and matched:
                check_counters(name, profile(proc.stderr))
                if not stress:
                    (OUT / f'{name}.profile').write_text(result.stderr + proc.stderr)
            else:
                require('field-profile ' not in proc.stderr, f'unexpected profiling in {path}')
    print(f'{name} matches Node' + (' (256 checks, 8 batches)' if app else ' (normal and GC stress)'),
          flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apps', action='store_true', help='also check YAML, orders and changes')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sp.run(['coil', 'test'], cwd=ROOT, check=True)
    if args.apps and not all((APPS / f'{n}-bundle.js').exists() for n in ('yaml', 'orders', 'changes')):
        sp.run([JS / 'bench/js/apps/setup.sh'], check=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        env, hashes = js_toolchain.prepare(work)
        (OUT / 'toolchain.json').write_text(json.dumps(hashes, indent=2) + '\n')
        for source in sorted(ROOT.glob('examples/*.js')) + sorted(ROOT.glob('tests/*.js')):
            verify(env, work, source.stem, source)
        if args.apps:
            for name in ('yaml', 'orders', 'changes'):
                verify(env, work, name, APPS / f'{name}-bundle.js', app=True)


if __name__ == '__main__':
    try:
        main()
    except sp.CalledProcessError as exc:
        print(exc.stdout or '', exc.stderr or '', file=sys.stderr)
        raise
