"""Ensure errors come from the rule and primitive checkers, using a private copy."""

import shutil
import subprocess
from pathlib import Path


def verify(root: Path, work: Path):
    project = work / 'probe'
    engine = project / 'engine'
    shutil.copytree(root.parent / 'coil-js/engine', engine,
                    ignore=shutil.ignore_patterns('.coil', 'build'))
    # The engine reads the Scheme core declarations relative to its file.
    (work / 'coil-scheme').symlink_to(root.parent / 'coil-scheme', target_is_directory=True)
    manifest = engine / 'Coil.toml'
    manifest.write_text(manifest.read_text().replace('../../coil-dynamic', str(root)))
    main = engine / 'probe.coil'
    main.write_text('(module probe.main)\n(import "scheme.prims" :as p)\n'
                    '(defn main [] (-> i64) (println "{}" (p/name 0)) 0)\n')
    rules = project / 'src/js/operations.cases'
    rules.parent.mkdir(parents=True)
    source = (root.parent / 'coil-js/src/js/operations.cases').read_text()
    rules.write_text(source)
    prims = engine / 'js.prims'
    original = prims.read_text()

    def check(message=None):
        result = subprocess.run(['coil', 'check', main], cwd=engine, capture_output=True,
                                text=True, timeout=90)
        output = result.stdout + result.stderr
        if (not message and result.returncode) or (message and (not result.returncode or message not in output)):
            raise ValueError(f'expected {message or "success"}, got {result.returncode}\n{output[:1500]}')

    check()
    rules.write_text(source.replace('(guard %js-field-layout? receiver token)', ''))
    check('missing guard')
    rules.write_text(source.replace('(load %vector-ref/u owner index)', '(load %vector-ref/u receiver index)'))
    check('load needs a proven owner and slot')
    rules.write_text(source.replace('(guard %js-safe-sum? left right)', '(guard %js-safe-sum? left)'))
    check('unchecked right operand')
    rules.write_text(source.replace('(guard %js-safe-sum? left right)', '(guard %js-safe-sum? left right 0)'))
    check('wrong arity for %js-safe-sum')
    rules.write_text(source.replace('%js-field-layout? receiver token', '%js-field-layout? token receiver'))
    check('invalid primitive or operands for fixed.guard')
    rules.write_text(source.replace('%js-field-layout? receiver token', 'eq? receiver token'))
    check('invalid primitive or operands for fixed.guard')
    rules.write_text(source.replace('%js-plan-field/u owner token index', '%vector-ref/u owner index'))
    check('invalid primitive or operands for table.load')
    rules.write_text(source.replace('code callee receiver arguments', 'code receiver callee arguments'))
    check('invalid primitive or operands for worker.miss')
    rules.write_text(source.replace('(pack vector callee receiver arguments)', ''))
    check('missing call packet')
    rules.write_text(source.replace('pack vector callee receiver arguments', 'pack vector receiver callee arguments'))
    check('invalid primitive or operands for packed.pack')
    rules.write_text(source.replace('%js-original? callee token', '%js-original? callee callee'))
    check('inlining needs proof of callee identity')
    rules.write_text(source.replace('%js-original? callee token', '%js-worker? callee token'))
    check('invalid primitive or operands for inline.guard')
    rules.write_text(source)
    prims.write_text(original.replace('case => ld(x, HOST-OBJECT-PROPERTIES)',
                                     'case => do(st-wb!(x, x, HOST-OBJECT-DATA, x), x)', 1))
    check('unverified effect on dynamic hit: do')
    prims.write_text(original.replace('prim "%js-backing/u" (x)', 'prim "%js-backing/u" (x) slow rt-host'))
    check('unexpected slow call in %js-backing/u')
    print('Rejected invalid proofs, swapped operands, bad arity, store and unexpected call', flush=True)
