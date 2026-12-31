"""What went wrong with a database of an organization: a closed kind, never its message, which may
hold an address, a name or a value."""

from typing import Literal

DataSourceProblem = Literal[
    "unreachable",
    "refused",  # the role, its password or the name of the database
    "certificate",
    "timeout",
    "can_write",
    "privileged",
    "changed",  # a table or a column that is no longer there, or no longer readable
    "too_many",
    "invalid",  # a request that does not fit the columns
]


class DataSourceError(Exception):
    def __init__(self, kind: DataSourceProblem) -> None:
        super().__init__(kind)
        self.kind = kind
