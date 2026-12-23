"""Fake spending account (spec 013): what `MeteredModel` asks of an `Account`, in memory.

`events` lists what was asked, in order: `("reserve", amount)`, then `("settle", spent)`, `spent`
being None when the whole reservation is kept. `calls_left` refuses the calls after the first ones,
`unavailable` all of them: with the errors of the real accounts.
"""

from datetime import date
from uuid import UUID, uuid4

from app.services.spending import SpendingRefused, SpendingUnavailable


class FakeAccount:
    def __init__(self, *, calls_left: int | None = None, unavailable: bool = False) -> None:
        self.calls_left = calls_left
        self.unavailable = unavailable
        self.events: list[tuple[str, int | None]] = []
        self.answers: list[bool] = []  # which calls were marked as the answer
        self.open: set[UUID] = set()

    async def reserve(self, amount_micros: int, *, answer: bool) -> UUID:
        if self.unavailable:
            raise SpendingUnavailable("fake")
        if self.calls_left is not None:
            if self.calls_left == 0:
                raise SpendingRefused("person", date(2027, 2, 1), 0)
            self.calls_left -= 1
        self.events.append(("reserve", amount_micros))
        self.answers.append(answer)
        reservation = uuid4()
        self.open.add(reservation)
        return reservation

    async def settle(self, reservation_id: UUID, spent_micros: int | None) -> None:
        self.open.remove(reservation_id)
        self.events.append(("settle", spent_micros))

    @property
    def reserved(self) -> list[int]:
        return [amount for name, amount in self.events if name == "reserve" and amount is not None]

    @property
    def settled(self) -> list[int | None]:
        return [amount for name, amount in self.events if name == "settle"]
