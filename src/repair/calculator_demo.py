"""Small calculator workload using the existing real CI and agent repair gates."""
from .ci_demo import CIDemo


class CalculatorDemo(CIDemo):
    namespace = 'calculator'
    template_name = 'calculator'
    incident_summary = 'Developer B changed subtraction to addition: subtract(8, 3) returns 11 instead of 5.'
    expected_behavior = 'Subtraction must return a minus b, including negative, zero and decimal inputs. Preserve addition, multiplication and division, including the division-by-zero error.'

    def _write_contribution(self, root, author):
        source = root / 'src/calculator.py'
        original = source.read_text(encoding='utf-8')
        if author == 'A':
            source.write_text(original + '\n\ndef multiply(a, b):\n    return a * b\n', encoding='utf-8')
            (root / 'tests/test_multiply.py').write_text(
                'from src.calculator import multiply\n\n'
                'def test_multiply():\n'
                '    assert multiply(4, 3) == 12\n'
                '    assert multiply(-2, 3) == -6\n'
                '    assert multiply(9, 0) == 0\n', encoding='utf-8')
            return 'Developer A adds multiplication'
        expected = '    return a - b'
        if original.count(expected) != 1:
            raise ValueError('The trusted calculator template changed')
        source.write_text(original.replace(expected, '    return a + b'), encoding='utf-8')
        return 'Developer B changes subtraction (prepared educational defect)'
