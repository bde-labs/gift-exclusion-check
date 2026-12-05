"""Figures and exclusion rules. Sources: Rev. Proc. 2024-40 (2025), Rev. Proc. 2025-32 and P.L. 119-21 (2026), Rev. Proc. 2026-35 (2027);
26 U.S.C. 2001(c), 2010(c), 2503(b), 2503(e), 2513, 2523(i)(2), 529(c). The credit is computed from the 2001(c) schedule."""
from datetime import date
from fractions import Fraction
from typing import Dict, List, NamedTuple, Tuple

from .model import TABLE_YEARS, Election, Gift, Ledger, in_marriage

# year: (annual exclusion, non-citizen spouse limit, basic exclusion amount)
FIGURES: Dict[int, Tuple[int, int, int]] = {2025: (19000, 190000, 13990000), 2026: (19000, 194000, 15000000), 2027: (20000, 201000, 15480000)}
# (lower bound, tax at the bound, rate in percent) from section 2001(c)
SCHEDULE: List[Tuple[int, int, int]] = [(0, 0, 18), (10000, 1800, 20), (20000, 3800, 22), (40000, 8200, 24), (60000, 13000, 26), (80000, 18200, 28),
                                        (100000, 23800, 30), (150000, 38800, 32), (250000, 70800, 34), (500000, 155800, 37), (750000, 248300, 39),
                                        (1000000, 345800, 40)]
HALF = Fraction(1, 2)


def annual(year: int) -> Fraction:
    return Fraction(FIGURES[year][0])


def noncitizen(year: int) -> Fraction:
    return Fraction(FIGURES[year][1])


def basic(year: int) -> Fraction:
    return Fraction(FIGURES[year][2])


def tentative_tax(amount: Fraction) -> Fraction:
    low, base, pct = [row for row in SCHEDULE if row[0] <= amount][-1]
    return base + (amount - low) * pct / 100


def credit(year: int) -> Fraction:
    return tentative_tax(basic(year))


class Opts(NamedTuple):
    split: bool       # honour split_years
    figures: int      # year whose annual and non-citizen figures apply (0: the gift year)
    cap_year: int     # year whose annual exclusion sets the 5x cap (0: the contribution year)
    unlimited: bool   # wrongly treat tuition, medical and 529 items as unlimited


NORMAL = Opts(True, 0, 0, False)


def split_problems(led: Ledger, year: int) -> List[str]:
    if year not in led.split_years:
        return []
    sp, out = led.spouse, []
    if led.donor.death is not None and year > led.donor.death.year:
        out.append("the donor died before the year")
    if sp is None:
        out.append("the ledger has no spouse")
        return out
    if not led.donor.resident:
        out.append("the donor is not a citizen or resident")
    if not sp.resident:
        out.append("the spouse is not a citizen or resident")
    if sp.remarried:
        out.append("the spouse remarried in the year")
    return out


def split_used(led: Ledger, year: int, o: Opts) -> bool:
    return o.split and year in led.split_years and not split_problems(led, year)


def factor(led: Ledger, g: Gift, used: bool) -> Fraction:
    halved = used and g.relation == "other" and in_marriage(led.spouse, g.when)
    if g.giver == "spouse":
        return HALF if halved else Fraction(0)
    return HALF if halved else Fraction(1)


def cap(election_year: int, o: Opts) -> Fraction:
    return 5 * annual(o.cap_year or o.figures or election_year)


class Plan(NamedTuple):
    contribution: Fraction
    cap: Fraction
    allowed: Fraction
    excess: Fraction
    fifth: Fraction
    valid: bool


def plan(led: Ledger, e: Election, o: Opts) -> Plan:
    used = split_used(led, e.year, o)
    c = sum((g.amount * factor(led, g, used) for g in led.gifts if g.kind == "qtp" and g.donee == e.donee and g.when.year == e.year), Fraction(0))
    top = cap(e.year, o)
    allowed = min(e.amount, top, c)
    return Plan(c, top, allowed, c - allowed, allowed / 5, c > annual(o.figures or e.year))


def year_calc(led: Ledger, year: int, o: Opts) -> Dict[str, Tuple[Fraction, Fraction]]:
    """Per donee on the donor's return: (reported gifts, taxable gifts)."""
    used = split_used(led, year, o)
    present: Dict[str, Fraction] = {}
    future: Dict[str, Fraction] = {}
    gross: Dict[str, Fraction] = {}
    plans = {(e.year, e.donee): plan(led, e, o) for e in led.elections}

    def add(table: Dict[str, Fraction], donee: str, amount: Fraction) -> None:
        table[donee] = table.get(donee, Fraction(0)) + amount

    for g in led.gifts:
        f = factor(led, g, used)
        if g.when.year != year or f == 0:
            continue
        amt = g.amount * f
        if g.relation == "spouse" and led.spouse is not None and led.spouse.us_citizen:
            add(gross, g.donee, amt)
        elif g.kind == "cash":
            add(present, g.donee, amt)
        elif g.kind == "future_interest":
            add(future, g.donee, amt)
        elif g.kind == "tuition" and g.paid_to == "donee" and not o.unlimited:
            add(present, g.donee, amt)
        elif g.kind == "medical" and not o.unlimited:
            add(present, g.donee, amt if g.paid_to == "donee" else g.reimbursed * f)
        elif g.kind == "qtp" and not o.unlimited:
            pl = plans.get((year, g.donee))
            if pl is None or not pl.valid:
                add(present, g.donee, amt)
    death = led.donor.death
    if not o.unlimited:
        for e in led.elections:
            p = plans[(e.year, e.donee)]
            if p.valid and e.year <= year <= e.year + 4 and (death is None or year <= death.year):
                add(present, e.donee, p.fifth + (p.excess if e.year == year else Fraction(0)))
    out: Dict[str, Tuple[Fraction, Fraction]] = {}
    fig = o.figures or year
    for d in sorted(set(present) | set(future) | set(gross)):
        limit = noncitizen(fig) if led.spouse is not None and d == led.spouse.pid else annual(fig)
        p, f2 = present.get(d, Fraction(0)), future.get(d, Fraction(0))
        out[d] = (gross.get(d, Fraction(0)) + p + f2, f2 + max(Fraction(0), p - limit))
        if led.spouse is not None and d == led.spouse.pid and led.spouse.us_citizen:
            out[d] = (out[d][0], Fraction(0))
    return out


def estate_inclusion(led: Ledger) -> Fraction:
    death = led.donor.death
    total = Fraction(0)
    if death is None:
        return total
    for e in led.elections:
        p = plan(led, e, NORMAL)
        if p.valid:
            total += p.fifth * sum(1 for y in range(e.year, e.year + 5) if date(y, 1, 1) > death)
    return total
