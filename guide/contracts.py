import re


class GuideError(Exception):
    def __init__(self, status: int, code: str, **details):
        super().__init__(code)
        self.status = status
        self.code = code
        self.details = details


_IDENTIFIER = re.compile(r'[\w.-]+')


def identifier(value, field: str, *, limit: int = 80) -> str:
    if (not isinstance(value, str) or len(value) > limit
            or value in {'.', '..'} or _IDENTIFIER.fullmatch(value) is None):
        raise GuideError(400, 'invalid_identifier', field=field)
    return value


def check_fields(body: dict, *fields: str) -> None:
    required = set(fields)
    actual = set(body)
    if actual != required:
        raise GuideError(400, 'invalid_fields', missing=sorted(required - actual),
                         unexpected=sorted(actual - required))
