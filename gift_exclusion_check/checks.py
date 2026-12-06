from datetime import date
from fractions import Fraction
from typing import Dict, List, Optional, Tuple

from .model import TABLE_YEARS, Finding, Ledger, Stated, fmt
from .rules import (NORMAL, Opts, annual, basic, credit, estate_inclusion, factor, plan, split_problems, split_used, tentative_tax, year_calc)

ZERO = Fraction(0)
AE, SY, DP, QE = "annual-exclusion", "split-year", "direct-payment", "qtp-election"


def years_in_play(led: Ledger) -> List[int]:
    ys = set(g.when.year for g in led.gifts) | set(led.stated) | set(led.split_years)
    death = led.donor.death
    for e in led.elections:
        ys.add(e.year)
        ys |= set(y for y in range(e.year + 1, e.year + 5) if y in TABLE_YEARS and (death is None or y <= death.year))
    return sorted(ys)


def split_findings(led: Ledger, year: int) -> List[Finding]:
    if year not in led.split_years:
        return []
    bad = split_problems(led, year)
    if bad:
        return [Finding(year, SY, "error", "split gifts are not valid: " + "; ".join(bad) + "; the year is computed without splitting")]
    n = sum(1 for g in led.gifts if g.when.year == year and g.relation == "other" and factor(led, g, True) == Fraction(1, 2))
    return [Finding(year, SY, "info", "split year: %d third-party gifts are halved on the donor's return" % n)]


def direct_findings(led: Ledger, year: int) -> List[Finding]:
    out: List[Finding] = []
    for g in led.gifts:
        if g.when.year != year or g.kind not in ("tuition", "medical") or g.relation == "spouse":
            continue
        if g.kind == "tuition" and g.paid_to == "institution":
            out.append(Finding(year, DP, "info", "gift %d tuition %s paid to the institution: excluded without limit" % (g.n, fmt(g.amount))))
        elif g.kind == "medical" and g.paid_to == "provider":
            out.append(Finding(year, DP, "info", "gift %d medical %s paid to the provider: excluded without limit, %s reimbursed goes through the annual exclusion"
                               % (g.n, fmt(g.amount - g.reimbursed), fmt(g.reimbursed))))
        else:
            out.append(Finding(year, DP, "info", "gift %d %s %s paid to the donee: goes through the annual exclusion" % (g.n, g.kind, fmt(g.amount))))
    return out


def election_findings(led: Ledger, year: int) -> List[Finding]:
    out: List[Finding] = []
    for e in led.elections:
        if e.year != year:
            continue
        p = plan(led, e, NORMAL)
        who = "election for %s" % e.donee
        if split_used(led, year, NORMAL):
            out.append(Finding(year, QE, "info", "%s: gifts are split first, so the contribution below is the donor's half" % who))
        out.append(Finding(year, QE, "info", "%s: contributed %s, elected %s, cap %s (5 x %s)" % (who, fmt(p.contribution), fmt(e.amount), fmt(p.cap), fmt(annual(year)))))
        if not p.valid:
            out.append(Finding(year, QE, "error", "%s: contributions %s do not exceed the annual exclusion %s, so no election applies" % (who, fmt(p.contribution), fmt(annual(year)))))
            continue
        if e.amount > p.contribution:
            out.append(Finding(year, QE, "error", "%s: elected %s is above the contribution %s" % (who, fmt(e.amount), fmt(p.contribution))))
        elif e.amount > p.cap:
            out.append(Finding(year, QE, "error", "%s: elected %s is above the cap %s; the excess is a gift in %d" % (who, fmt(e.amount), fmt(p.cap), year)))
        out.append(Finding(year, QE, "info", "%s: one fifth %s is deemed in each of %d to %d; excess %s is a gift in %d" % (who, fmt(p.fifth), year, year + 4, fmt(p.excess), year)))
        if not e.line_b:
            if e.attachment:
                out.append(Finding(year, QE, "warn", "%s: the Line B box is not checked but an attachment explains the election (PLR 200743001)" % who))
            else:
                out.append(Finding(year, QE, "error", "%s: the Line B box is not checked and there is no explaining attachment" % who))
        death = led.donor.death
        for y in range(year + 1, year + 5):
            if death is not None and y > death.year:
                continue
            if y not in TABLE_YEARS:
                out.append(Finding(year, QE, "info", "%s: the deemed fifth for %d is outside the table and is not checked" % (who, y)))
            elif annual(y) > p.fifth:
                out.append(Finding(year, QE, "info", "%s: room of %s in the %d exclusion above the deemed fifth" % (who, fmt(annual(y) - p.fifth), y)))
    return out


def classify(led: Ledger, year: int, donee: str, want: Fraction, got: Fraction, expected: Dict[str, Tuple[Fraction, Fraction]]) -> Finding:
    def variant(o: Opts) -> Fraction:
        return year_calc(led, year, o).get(donee, (ZERO, ZERO))[1]

    if split_used(led, year, NORMAL) and got == variant(Opts(False, 0, 0, False)):
        others = [d for d in expected if d != donee and expected[d][1] == led.stated[year].per_donee.get(d, ZERO)]
        kind = "partial split" if others else "split year not applied"
        return Finding(year, SY, "error", "%s: gifts to %s are not split, but a split year splits every gift: expected %s, stated %s" % (kind, donee, fmt(want), fmt(got)))
    if got == variant(Opts(True, 0, 0, True)):
        return Finding(year, DP, "error", "%s: tuition, medical or 529 items treated as unlimited: expected %s, stated %s" % (donee, fmt(want), fmt(got)))
    caps = " or ".join(str(y) for y in TABLE_YEARS if y != year and got == variant(Opts(True, 0, y, False)))
    if caps:
        return Finding(year, QE, "error", "%s: the 5x cap uses the %s exclusion, the cap year is the contribution year: expected %s, stated %s" % (donee, caps, fmt(want), fmt(got)))
    figs = " or ".join(str(y) for y in TABLE_YEARS if y != year and got == variant(Opts(True, y, 0, False)))
    if figs:
        return Finding(year, AE, "error", "%s: figures for %s used in %d: expected %s, stated %s" % (donee, figs, year, fmt(want), fmt(got)))
    return Finding(year, AE, "error", "%s: taxable gifts expected %s, stated %s" % (donee, fmt(want), fmt(got)))


def year_findings(led: Ledger, year: int, used_before: Fraction, cum_before: Fraction) -> Tuple[List[Finding], Fraction, Fraction]:
    out = split_findings(led, year) + direct_findings(led, year) + election_findings(led, year)
    calc = year_calc(led, year, NORMAL)
    st: Optional[Stated] = led.stated.get(year)
    for d, (reported, taxable) in calc.items():
        out.append(Finding(year, AE, "info", "%s: reported %s, taxable %s" % (d, fmt(reported), fmt(taxable))))
    if st is not None:
        for d in sorted(set(calc) | set(st.per_donee)):
            want, got = calc.get(d, (ZERO, ZERO))[1], st.per_donee.get(d, ZERO)
            if want != got:
                out.append(classify(led, year, d, want, got, calc))
    total = sum((t for _, t in calc.values()), ZERO)
    cum = cum_before + total
    tax = tentative_tax(cum) - tentative_tax(cum_before)
    room = credit(year) - used_before
    used = min(tax, room)
    out.append(Finding(year, AE, "info", "taxable gifts %s, credit used %s of %s, lifetime exclusion left %s" % (fmt(total), fmt(used), fmt(credit(year)), fmt(max(ZERO, basic(year) - cum)))))
    if tax > room:
        out.append(Finding(year, AE, "warn", "taxable gifts exceed the remaining credit: tax of %s is due" % fmt(tax - room)))
    if st is not None:
        if st.total != total:
            out.append(Finding(year, AE, "error", "total_taxable: expected %s, stated %s" % (fmt(total), fmt(st.total))))
        if st.credit != used:
            out.append(Finding(year, AE, "error", "credit_used: expected %s, stated %s" % (fmt(used), fmt(st.credit))))
    return out, used_before + used, cum


def evaluate(led: Ledger) -> List[Finding]:
    out: List[Finding] = []
    used, cum = ZERO, ZERO
    for year in years_in_play(led):
        found, used, cum = year_findings(led, year, used, cum)
        out += found
    death = led.donor.death
    want = estate_inclusion(led)
    if led.estate is not None and led.estate != want:
        out.append(Finding(0, QE, "error", "estate_inclusion_qtp: expected %s, stated %s" % (fmt(want), fmt(led.estate))))
    elif death is not None or led.estate is not None:
        out.append(Finding(0, QE, "info", "estate_inclusion_qtp %s (fifths for calendar years beginning after the date of death)" % fmt(want)))
    return out
