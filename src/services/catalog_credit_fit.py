"""Find a feasible selection from mutually exclusive groups of catalog options.

Використання ШІ: Codex реалізував точний підбір кредитів #288; перевірка: pytest.
"""

from dataclasses import dataclass
from decimal import Decimal
from functools import cache

TRIMESTERS = ("autumn", "spring", "summer")


def credit_units(credits: float) -> int:
    """Store tenths of an ECTS credit as integers."""
    return round(credits * 10)


@dataclass(frozen=True)
class CreditOption:
    credits: tuple[int, ...]
    hours: tuple[Decimal, ...]
    items: int
    free_credits: int = 0

    @property
    def total(self) -> int:
        return sum(self.credits)


def find_elective_distribution(
    groups: list[tuple[CreditOption, ...]],
    target: int,
    free_remaining: int,
    free_plan_limit: int,
    available_hours: tuple[Decimal, ...],
    item_limit: int,
    credit_limits: tuple[int, ...] | None = None,
) -> tuple[int, ...] | None:
    """Choose at most one option per course, including a professional course."""
    if target == 0:
        return (0,) * len(TRIMESTERS)

    groups = [
        tuple(
            option
            for option in group
            if option.total <= target
            and all(hours <= limit for hours, limit in zip(option.hours, available_hours))
            and (credit_limits is None or all(used <= limit for used, limit in zip(option.credits, credit_limits)))
        )
        for group in groups
    ]
    groups = [group for group in groups if group]
    max_per_item = max(
        ((option.total + option.items - 1) // option.items for group in groups for option in group),
        default=0,
    )

    # Suffix bitsets prune credit totals that the remaining courses cannot make.
    reachable = [0] * (len(groups) + 1)
    reachable[-1] = 1
    professional_reachable = [0] * (len(groups) + 1)
    mask = (1 << (target + 1)) - 1
    for index in range(len(groups) - 1, -1, -1):
        following = reachable[index + 1]
        following_professional = professional_reachable[index + 1]
        reachable[index] = following
        professional_reachable[index] = following_professional
        for option in groups[index]:
            reachable[index] |= (following << option.total) & mask
            eligible = following_professional if option.free_credits else following
            professional_reachable[index] |= (eligible << option.total) & mask

    @cache
    def search(start, remaining, free_left, plan_free_left, hours_left, items_left, has_professional, limits):
        if remaining == 0:
            return (0,) * len(TRIMESTERS) if has_professional else None
        if remaining > items_left * max_per_item:
            return None
        possible = reachable if has_professional else professional_reachable
        for index in range(start, len(groups)):
            if not (possible[index] & (1 << remaining)):
                break
            for option in groups[index]:
                rest = remaining - option.total
                if rest < 0:
                    continue
                free = option.free_credits > 0
                after = reachable if has_professional or not free else professional_reachable
                if not (after[index + 1] & (1 << rest)):
                    continue
                free_cost = option.total if free else 0
                if free_cost > free_left or option.free_credits > plan_free_left or option.items > items_left:
                    continue
                hours = tuple(left - used for left, used in zip(hours_left, option.hours))
                credits = tuple(left - used for left, used in zip(limits, option.credits)) if limits else None
                if min(hours) < 0 or (credits is not None and min(credits) < 0):
                    continue
                result = search(
                    index + 1,
                    rest,
                    free_left - free_cost,
                    plan_free_left - option.free_credits,
                    hours,
                    items_left - option.items,
                    has_professional or not free,
                    credits,
                )
                if result is not None:
                    return tuple(a + b for a, b in zip(option.credits, result))
        return None

    return search(0, target, free_remaining, free_plan_limit, available_hours, item_limit, False, credit_limits)
