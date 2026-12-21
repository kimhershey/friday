"""
@file expression_calculator.py
@description 내장 도구(SVC-BLT) — 수식 하나를 안전하게 셈합니다. 계산 도구(calculate)가 씁니다.
@module backend.app.services.expression_calculator

모델이 적은 식을 그대로 실행하지 않습니다. 식을 구문 나무로 읽어, 허락한 연산과 함수만 따라가며 셈합니다.
이름을 부르거나 속성을 읽는 식, 글자열, 비교는 받지 않습니다. 셈은 십진수로 해서 0.1 + 0.2가 0.3으로 나옵니다.
거듭제곱과 식의 길이에 한도를 두어, 끝나지 않는 셈으로 백엔드가 멈추지 않게 합니다.
"""

import ast
import math
import re
from collections.abc import Callable
from decimal import Context, Decimal, DecimalException, localcontext

# 식의 가장 긴 길이(글자).
MAX_EXPRESSION_CHARACTERS = 200
# 셈할 때의 유효 숫자.
_PRECISION = 28
# 답에 보이는 유효 숫자(정수가 아닌 값). 십진 셈의 끝자리 오차를 지웁니다.
_SHOWN_DIGITS = 15
# 지수 표기 없이 보이는 범위.
_PLAIN_MAX = Decimal("1e21")
_PLAIN_MIN = Decimal("1e-9")
# 거듭제곱의 지수 한도.
_MAX_EXPONENT = 1000
# 식 안의 연산과 함수 호출의 한도.
_MAX_NODES = 100
# 삼각함수의 값을 반올림하는 소수 자리.
_TRIG_DIGITS = 12

# "15%"는 0.15로 읽습니다. 뒤에 수나 괄호가 오면 나머지 연산(10 % 3)으로 둡니다.
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%(?!\s*[\d.(])")
# 모델이 흔히 적는 다른 기호.
_SIGNS = str.maketrans({"×": "*", "÷": "/", "−": "-", "^": "**"})


class CalculationError(Exception):
    """식을 셈하지 못했을 때의 오류. 글은 모델에 그대로 돌려줍니다."""


def _from_float(value: float) -> Decimal:
    """부동소수 값을 십진수로 바꿉니다. 무한대와 숫자가 아닌 값은 받지 않습니다."""
    if math.isnan(value) or math.isinf(value):
        raise CalculationError("셈할 수 없는 값입니다.")
    return Decimal(repr(value))


def _by_float(
    function: Callable[[float], float], *, digits: int | None = None
) -> Callable[[Decimal], Decimal]:
    """
    부동소수로 셈하는 함수를 십진수를 받고 내주게 감쌉니다.

    @param function: 부동소수 함수
    @param digits: 주면 소수 아래 이 자리로 반올림합니다. sin(pi)가 0이 아니라 1.2e-16으로 나오는 오차를 지웁니다.
    """

    def call(value: Decimal) -> Decimal:
        try:
            result = function(float(value))
            if digits is not None:
                result = round(result, digits)
            return _from_float(result)
        except (ValueError, OverflowError) as error:
            raise CalculationError("이 값으로는 셈할 수 없습니다.") from error

    return call


def _sqrt(value: Decimal) -> Decimal:
    if value < 0:
        raise CalculationError("음수의 제곱근은 셈하지 않습니다.")
    return value.sqrt()


def _log(value: Decimal, base: Decimal | None = None) -> Decimal:
    """자연로그를 셈합니다. 밑을 주면 그 밑의 로그를 셈합니다."""
    try:
        if base is None:
            return _from_float(math.log(float(value)))
        return _from_float(math.log(float(value), float(base)))
    except (ValueError, ZeroDivisionError, OverflowError) as error:
        raise CalculationError("이 값으로는 로그를 셈할 수 없습니다.") from error


def _round(value: Decimal, digits: Decimal = Decimal(0)) -> Decimal:
    """소수 아래 digits자리로 반올림합니다(사사오입)."""
    if digits != digits.to_integral_value() or abs(digits) > _PRECISION:
        raise CalculationError("반올림할 자리는 작은 정수로 적으세요.")
    return value.quantize(Decimal(1).scaleb(-int(digits)), rounding="ROUND_HALF_UP")


# 허락한 함수와 받는 인자의 수(가장 적게, 가장 많이).
_FUNCTIONS: dict[str, tuple[Callable[..., Decimal], int, int]] = {
    "abs": (abs, 1, 1),
    "round": (_round, 1, 2),
    "min": (min, 1, 20),
    "max": (max, 1, 20),
    "sqrt": (_sqrt, 1, 1),
    "floor": (lambda value: value.to_integral_value(rounding="ROUND_FLOOR"), 1, 1),
    "ceil": (lambda value: value.to_integral_value(rounding="ROUND_CEILING"), 1, 1),
    "ln": (_log, 1, 1),
    "log": (_log, 1, 2),
    "log10": (_by_float(math.log10), 1, 1),
    "log2": (_by_float(math.log2), 1, 1),
    "exp": (_by_float(math.exp), 1, 1),
    "sin": (_by_float(math.sin, digits=_TRIG_DIGITS), 1, 1),
    "cos": (_by_float(math.cos, digits=_TRIG_DIGITS), 1, 1),
    "tan": (_by_float(math.tan, digits=_TRIG_DIGITS), 1, 1),
}
_CONSTANTS = {"pi": Decimal(repr(math.pi)), "e": Decimal(repr(math.e))}


def _power(base: Decimal, exponent: Decimal) -> Decimal:
    """거듭제곱을 셈합니다. 지수가 너무 크면 셈하지 않습니다."""
    if abs(exponent) > _MAX_EXPONENT:
        raise CalculationError(f"지수는 {_MAX_EXPONENT}까지만 셈합니다.")
    return base**exponent


def _binary(operator: ast.operator, left: Decimal, right: Decimal) -> Decimal:
    """두 값의 연산 하나를 셈합니다."""
    if isinstance(operator, ast.Add):
        return left + right
    if isinstance(operator, ast.Sub):
        return left - right
    if isinstance(operator, ast.Mult):
        return left * right
    if isinstance(operator, ast.Div):
        return left / right
    if isinstance(operator, ast.FloorDiv):
        return (left / right).to_integral_value(rounding="ROUND_FLOOR")
    if isinstance(operator, ast.Mod):
        # 파이썬과 같이, 나머지의 부호는 나누는 수를 따릅니다.
        return left - right * (left / right).to_integral_value(rounding="ROUND_FLOOR")
    if isinstance(operator, ast.Pow):
        return _power(left, right)
    raise CalculationError("쓸 수 없는 연산입니다. 사칙연산과 거듭제곱, 나머지만 셈합니다.")


def _constant(node: ast.Constant) -> Decimal:
    """식에 적힌 수 하나를 읽습니다."""
    value = node.value
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise CalculationError("수가 아닌 값은 셈하지 않습니다.")
    if isinstance(value, int):
        return Decimal(value)
    return _from_float(value)


def _call(node: ast.Call, evaluate: Callable[[ast.expr], Decimal]) -> Decimal:
    """허락한 함수 하나를 부릅니다."""
    if not isinstance(node.func, ast.Name) or node.keywords:
        raise CalculationError("쓸 수 없는 함수입니다.")
    known = _FUNCTIONS.get(node.func.id)
    if known is None:
        raise CalculationError(f"'{node.func.id}'은 쓸 수 없는 함수입니다.")
    function, fewest, most = known
    if not fewest <= len(node.args) <= most:
        raise CalculationError(f"'{node.func.id}'에 넣은 값의 수가 맞지 않습니다.")
    return function(*(evaluate(argument) for argument in node.args))


def _evaluate(node: ast.expr) -> Decimal:
    """구문 나무의 마디 하나를 셈합니다. 허락하지 않은 마디는 오류로 돌려줍니다."""
    if isinstance(node, ast.Constant):
        return _constant(node)
    if isinstance(node, ast.BinOp):
        return _binary(node.op, _evaluate(node.left), _evaluate(node.right))
    if isinstance(node, ast.UnaryOp):
        operand = _evaluate(node.operand)
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return operand
        raise CalculationError("쓸 수 없는 연산입니다.")
    if isinstance(node, ast.Call):
        return _call(node, _evaluate)
    if isinstance(node, ast.Name):
        constant = _CONSTANTS.get(node.id)
        if constant is None:
            raise CalculationError(f"'{node.id}'은 알 수 없는 이름입니다. 수로 적으세요.")
        return constant
    if isinstance(node, ast.Tuple):
        raise CalculationError("수는 쉼표 없이 적으세요(1,000이 아니라 1000).")
    raise CalculationError("셈할 수 없는 식입니다. 수와 연산 기호만 적으세요.")


def _format(value: Decimal) -> str:
    """셈한 값을 읽기 쉬운 글로 바꿉니다. 정수는 그대로, 그 밖은 유효 숫자 15자리까지 보입니다."""
    if not value.is_finite():
        raise CalculationError("값이 너무 크거나 셈할 수 없습니다.")
    is_whole = value == value.to_integral_value()
    shown = value if is_whole else Context(prec=_SHOWN_DIGITS).plus(value)
    if shown == 0:
        return "0"
    is_plain = _PLAIN_MIN <= abs(shown) < _PLAIN_MAX
    if not is_plain:
        return format(Context(prec=_SHOWN_DIGITS).plus(shown).normalize(), "E")
    text = format(shown, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def calculate(expression: str) -> str:
    """
    수식 하나를 셈해 값을 글로 돌려줍니다.

    @param expression: 식(예: "(1250000 * 0.033) / 12", "2 ** 10", "sqrt(144)", "200 * 15%")
    @returns: 셈한 값. 정수는 그대로, 그 밖은 유효 숫자 15자리까지
    @raises CalculationError: 식이 비었거나 길거나, 허락하지 않은 것이 들었거나, 셈할 수 없을 때
    """
    # 1) 길이를 보고, 흔히 적는 다른 기호를 바꿉니다.
    source = expression.strip()
    if not source:
        raise CalculationError("식이 비어 있습니다.")
    if len(source) > MAX_EXPRESSION_CHARACTERS:
        raise CalculationError(f"식이 너무 깁니다. {MAX_EXPRESSION_CHARACTERS}자까지 셈합니다.")
    source = _PERCENT.sub(r"(\1/100)", source.translate(_SIGNS))

    # 2) 구문 나무로 읽습니다. 실행하지 않습니다.
    try:
        tree = ast.parse(source, mode="eval")
    except (SyntaxError, ValueError, MemoryError, RecursionError) as error:
        raise CalculationError("식을 읽지 못했습니다. 수와 연산 기호로 다시 적으세요.") from error
    if sum(1 for _node in ast.walk(tree)) > _MAX_NODES:
        raise CalculationError("식이 너무 복잡합니다. 나누어 셈하세요.")

    # 3) 허락한 마디만 따라가며 십진수로 셈합니다.
    try:
        with localcontext() as context:
            context.prec = _PRECISION
            return _format(_evaluate(tree.body))
    except ZeroDivisionError as error:
        raise CalculationError("0으로 나눌 수 없습니다.") from error
    except DecimalException as error:
        if "DivisionByZero" in type(error).__name__ or "DivisionUndefined" in type(error).__name__:
            raise CalculationError("0으로 나눌 수 없습니다.") from error
        raise CalculationError("값이 너무 크거나 셈할 수 없습니다.") from error
    except (OverflowError, RecursionError) as error:
        raise CalculationError("값이 너무 크거나 셈할 수 없습니다.") from error
