"""Recognize the guarded numeric operation in a multi-procedure Scheme CIR dump."""

import re


def comparison(text):
    """Find the two tag tests whose misses reach one numeric-tower fallback."""
    for section in text.split('; scheme as CIR\n')[1:]:
        function = section.partition('\ncode:')[0]
        blocks = {label: body for label, body in re.findall(
            r'^ block (\d+):\n(.*?)(?=^ block |\Z)', function, re.M | re.S)}

        def tag_check(block):
            # Both guards mask bit zero and test it for equality to zero.
            body = blocks.get(block, '')
            mask = re.search(r'(v\d+) = AND .*?\(CONST 1\)', body)
            if not mask:
                return None
            tag = re.search(r'(v\d+) = ICMP type 1 imm 0 .*? ' + mask[1] + r' v\d+\(CONST 0\)', body)
            if not tag:
                return None
            branch = re.search(r'CONDBR .*? ' + tag[1] + r' ->b(\d+) ->b(\d+)', body)
            return branch.groups() if branch else None

        def skip_jump(block):
            """Bypass a jump-only block introduced by short circuit evaluation."""
            jump = re.fullmatch(r'\s*v\d+ = BR .*? ->b(\d+)\s*', blocks[block])
            return jump[1] if jump else block

        for label in blocks:
            left = tag_check(label)
            if not left:
                continue
            right = tag_check(left[0])
            if not right or skip_jump(left[1]) != skip_jump(right[1]):
                continue
            hit = blocks[right[0]]
            cmp = re.search(r'(v\d+) = ICMP type 1 imm 2 ', hit)
            if (not cmp or 'CALL ' in hit or
                    not re.search(r'SELECT .*? ' + cmp[1] + r' v\d+\(CONST 11\) v\d+\(CONST 3\)', hit)):
                continue
            pending, seen = [skip_jump(right[1])], set()
            while pending:
                block = pending.pop()
                if block in seen:
                    continue
                seen.add(block)
                pending.extend(re.findall(r'->b(\d+)', blocks[block]))
            # The generic comparison can dispatch out to the numeric runtime.
            if right[0] not in seen and any('CALL ' in blocks[k] for k in seen):
                return '; scheme as CIR\n' + function.rstrip() + '\n'
    raise ValueError('missing two fixnum guards, signed comparison and common fallback')
