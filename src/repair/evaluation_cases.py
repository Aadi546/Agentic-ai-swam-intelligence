"""Twenty distinct held-out defects; acceptance checks never enter indexed repos."""


def held_out_cases():
    # Each case has its own behavior, not a renamed copy of another case.
    specs = [
        ('python', 'nullable-normalization', 'return x.strip()', "return x.strip() if x is not None else ''", 'None', "''", [('" ok "', "'ok'")], 'Normalize optional text, mapping None to an empty string'),
        ('python', 'empty-average', 'return sum(x) / len(x)', 'return sum(x) / len(x) if x else 0', '[]', '0', [('[2, 4]', '3')], 'Average returns zero for empty samples'),
        ('python', 'inclusive-range', 'return list(range(x + 1))', 'return list(range(x))', '3', '[0,1,2]', [('0','[]')], 'Generate a half-open range from zero'),
        ('python', 'missing-role', "return x['role']", "return x.get('role', 'guest')", '{}', "'guest'", [("{'role':'admin'}", "'admin'")], 'Missing roles default to guest'),
        ('python', 'case-insensitive-match', "return x == 'yes'", "return x.casefold() == 'yes'", "'YES'", 'True', [("'no'", 'False'), ("'Yes'", 'True')], 'Recognize yes case-insensitively'),
        ('python', 'negative-clamp', 'return min(x, 0)', 'return max(x, 0)', '4', '4', [('-2','0'),('0','0')], 'Clamp negative values to zero and preserve positive numbers'),
        ('python', 'even-median', 'return sorted(x)[len(x)//2]', 'return (sorted(x)[(len(x)-1)//2] + sorted(x)[len(x)//2]) / 2', '[1,3]', '2', [('[9,1,5]','5'),('[4,2,8,6]','5')], 'Median averages the middle pair for even sample sizes; input is nonempty'),
        ('python', 'suffix-removal', "return x.rstrip('.txt')", "return x.removesuffix('.txt')", "'report.txt'", "'report'", [("'text'", "'text'"),("'txt'", "'txt'")], 'Remove only an exact .txt suffix, preserving other filenames'),
        ('python', 'stable-dedup', 'return list(set(x))', 'return list(dict.fromkeys(x))', '[3,1,3,2]', '[3,1,2]', [('[9,2,9,1]','[9,2,1]')], 'Deduplicate integers preserving first-occurrence order'),
        ('python', 'falsey-fallback', "return x or 'missing'", "return 'missing' if x is None else x", '0', '0', [('False','False'),("''", "''"),('None', "'missing'")], 'Fallback applies only to None, preserving zero, false and empty strings'),
        ('node', 'nullable-text', 'return x.trim();', "return x == null ? '' : x.trim();", 'null', "''", [("' ok '", "'ok'")], 'Normalize nullable text to an empty string'),
        ('node', 'empty-samples', 'return x.reduce((a,b)=>a+b,0) / x.length;', 'return x.length ? x.reduce((a,b)=>a+b,0) / x.length : 0;', '[]', '0', [('[3,5]','4')], 'Average empty samples as zero'),
        ('node', 'numeric-sort', 'return [...x].sort();', 'return [...x].sort((a,b)=>a-b);', '[2,10,1]', '[1,2,10]', [('[20,3,-1]','[-1,3,20]')], 'Sort numbers numerically without changing the input'),
        ('node', 'missing-stock', 'return x.stock;', 'return x.stock ?? 0;', '{}', '0', [("{stock:4}",'4'),("{stock:0}",'0')], 'Missing stock is zero'),
        ('node', 'casefold-status', "return x === 'ready';", "return x.toLowerCase() === 'ready';", "'READY'", 'true', [("'Ready'",'true'),("'busy'",'false')], 'Match ready status case-insensitively'),
        ('node', 'nonnegative-count', 'return Math.min(x,0);', 'return Math.max(x,0);', '5', '5', [('-1','0'),('0','0')], 'Clamp counts to nonnegative values'),
        ('node', 'pagination-offset', 'return x.page * x.size;', 'return (x.page - 1) * x.size;', '{page:1,size:10}', '0', [('{page:3,size:5}','10')], 'Pages start at one and offsets at zero'),
        ('node', 'zero-preserving-default', "return x || 'missing';", "return x ?? 'missing';", '0', '0', [('false','false'),("''", "''"),('null', "'missing'")], 'Default only null or undefined values'),
        ('node', 'exclusive-boundary', 'return x >= 18;', 'return x > 18;', '18', 'false', [('19','true'),('17','false')], 'Eligibility requires age strictly greater than 18'),
        ('node', 'all-elements-validation', 'return x.some(n => n > 0);', 'return x.every(n => n > 0);', '[1,-1]', 'false', [('[1,2]','true'),('[]','true')], 'All elements must be positive; empty lists satisfy the condition'),
    ]
    for language, identifier, buggy, fixed, argument, expected, hidden, summary in specs:
        if language == 'python':
            bad, good = f'def solve(x):\n    {buggy}\n', f'def solve(x):\n    {fixed}\n'
        else:
            bad, good = f'exports.solve = x => {{ {buggy} }};\n', f'exports.solve = x => {{ {fixed} }};\n'
        yield {'id': language + '-' + identifier, 'language': language, 'category': identifier, 'split': 'held_out',
               'buggy': bad, 'fixed': good, 'symbol': 'solve', 'expression': 'solve(' + argument + ')',
               'expected': expected, 'hidden': hidden, 'summary': summary}


def write_acceptance(case, root):
    """Only call after proposals finish. This file is never sent back to agents."""
    if case['language'] == 'python':
        content = 'from src.app import solve\n\ndef test_private_acceptance():\n' + ''.join(
            f'    assert solve({argument}) == {expected}\n' for argument, expected in case['hidden'])
        path = root / 'tests/test_private_acceptance.py'
        command = ['python', '-m', 'pytest', 'tests/test_private_acceptance.py', '-q']
    else:
        content = "const {test} = require('node:test'); const assert = require('node:assert/strict'); const {solve} = require('../src/app');\n"
        content += "test('private acceptance', () => {" + ''.join(f'assert.deepEqual(solve({argument}), {expected});' for argument, expected in case['hidden']) + '});\n'
        path = root / 'tests/private-acceptance.test.js'
        command = ['node', '--test', 'tests/private-acceptance.test.js']
    path.write_text(content, encoding='utf-8')
    return command
