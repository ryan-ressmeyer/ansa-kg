"""Exact DOI lookup spelling, shared by Python matching and SQLite indexes."""

from sqlalchemy import case, func, literal_column

_DOI_PREFIXES = (
    "doi:",
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
)
_DOI_SPACE = " \t\n\v\f\r"
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def canonical_doi(value: object) -> str:
    """Strip a DOI wrapper and fold ASCII case without changing the suffix."""
    if not isinstance(value, str):
        return ""
    value = value.strip(_DOI_SPACE).translate(_ASCII_LOWER)
    for prefix in _DOI_PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix) :].lstrip(_DOI_SPACE)
    return value


def sqlite_canonical_doi(column):
    # Expression indexes require the same literals on both the DDL and WHERE
    # sides. Bind only the lookup values, not the expression's constants.
    first = literal_column("1")
    space = literal_column("' ' || char(9, 10, 11, 12, 13)")
    value = func.trim(func.lower(column), space)
    return case(
        *(
            (
                func.substr(value, first, literal_column(str(len(prefix))))
                == literal_column(f"'{prefix}'"),
                func.ltrim(
                    func.substr(value, literal_column(str(len(prefix) + 1))), space
                ),
            )
            for prefix in _DOI_PREFIXES
        ),
        else_=value,
    )
