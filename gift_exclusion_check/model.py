import json
import string
from datetime import date
from fractions import Fraction
from typing import Any, Dict, List, NamedTuple, Optional

MAX_BYTES = 1000000
TABLE_YEARS = (2025, 2026, 2027)
KINDS = ("cash", "future_interest", "tuition", "medical", "qtp")
PAID_TO = {"cash": ("donee",), "future_interest": ("donee",), "tuition": ("donee", "institution"), "medical": ("donee", "provider"), "qtp": ("qtp",)}
ID_CHARS = string.ascii_letters + string.digits + "_-."
DIGITS = string.digits


class InputError(Exception):
    pass


class Finding(NamedTuple):
    year: int
    check: str
    severity: str
    message: str

    def line(self, name: str) -> str:
        return "%s %s %s %s: %s" % (name, self.year if self.year else "-", self.check, self.severity, self.message)


class Donor(NamedTuple):
    pid: str
    resident: bool
    death: Optional[date]


class Spouse(NamedTuple):
    pid: str
    us_citizen: bool
    resident: bool
    start: date
    end: Optional[date]
    remarried: bool


class Gift(NamedTuple):
    n: int
    when: date
    donee: str
    relation: str
    kind: str
    paid_to: str
    amount: Fraction
    reimbursed: Fraction
    giver: str


class Election(NamedTuple):
    year: int
    donee: str
    amount: Fraction
    line_b: bool
    attachment: bool


class Stated(NamedTuple):
    per_donee: Dict[str, Fraction]
    total: Fraction
    credit: Fraction


class Ledger(NamedTuple):
    donor: Donor
    spouse: Optional[Spouse]
    split_years: List[int]
    gifts: List[Gift]
    elections: List[Election]
    stated: Dict[int, Stated]
    estate: Optional[Fraction]


def fmt(x: Fraction) -> str:
    if x.denominator == 1:
        return str(x.numerator)
    cents = x * 100
    if cents.denominator == 1:
        return "%d.%02d" % (cents.numerator // 100, cents.numerator % 100)
    return "%d/%d" % (x.numerator, x.denominator)


def _no_float(text: str) -> Any:
    raise InputError("a float literal is not allowed; use a decimal string")


def _no_const(text: str) -> Any:
    raise InputError("invalid JSON constant " + text)


def parse_bytes(data: bytes) -> Any:
    if len(data) > MAX_BYTES:
        raise InputError("file is larger than 1000000 bytes")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")
    try:
        return json.loads(text, parse_float=_no_float, parse_constant=_no_const)
    except ValueError:
        raise InputError("invalid JSON")
    except RecursionError:
        raise InputError("invalid JSON")


def keys(obj: Any, names: List[str], where: str, optional: Optional[List[str]] = None) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise InputError(where + " must be an object")
    allowed = set(names) | set(optional or [])
    for k in obj:
        if k not in allowed:
            raise InputError(where + ": unknown key " + str(k))
    for k in names:
        if k not in obj:
            raise InputError(where + ": missing key " + k)
    return obj


def money(v: Any, where: str) -> Fraction:
    """A non-negative amount of dollars written as a decimal string with at most 2 decimals."""
    if not isinstance(v, str) or not v:
        raise InputError(where + " must be a decimal string of dollars")
    whole, dot, cents = v.partition(".")
    if not 1 <= len(whole) <= 12 or not all(c in DIGITS for c in whole) or (dot and not 1 <= len(cents) <= 2) or not all(c in DIGITS for c in cents):
        raise InputError(where + " must be a decimal string of dollars with at most 2 decimals")
    return Fraction(whole + dot + cents)


def flag(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise InputError(where + " must be true or false")
    return v


def pid(v: Any, where: str) -> str:
    if not isinstance(v, str) or not 1 <= len(v) <= 40 or not all(c in ID_CHARS for c in v):
        raise InputError(where + " must be 1 to 40 letters, digits, dot, dash or underscore")
    return v


def when(v: Any, where: str) -> date:
    ok = isinstance(v, str) and len(v) == 10 and v[4] == "-" and v[7] == "-" and all(c in DIGITS for c in v[:4] + v[5:7] + v[8:])
    if not ok:
        raise InputError(where + " must be a date written YYYY-MM-DD")
    try:
        return date(int(v[:4]), int(v[5:7]), int(v[8:]))
    except ValueError:
        raise InputError(where + " is not a real date")


def year_of(v: Any, where: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v not in TABLE_YEARS:
        raise InputError("%s must be a year in the table %d to %d" % (where, TABLE_YEARS[0], TABLE_YEARS[-1]))
    return v


def in_marriage(sp: Optional[Spouse], d: date) -> bool:
    return sp is not None and sp.start <= d and (sp.end is None or d <= sp.end)


def load_gift(raw: Any, n: int, donor: Donor, sp: Optional[Spouse]) -> Gift:
    w = "gifts[%d]" % n
    g = keys(raw, ["date", "donee", "relation", "kind", "paid_to", "amount"], w, ["reimbursed", "giver"])
    d = when(g["date"], w + ".date")
    year_of(d.year, w + ".date year")
    if donor.death is not None and d > donor.death:
        raise InputError(w + ".date is after the donor's date of death")
    donee, relation, kind, paid = pid(g["donee"], w + ".donee"), g["relation"], g["kind"], g["paid_to"]
    giver = g.get("giver", "donor")
    if relation not in ("spouse", "other") or kind not in KINDS or giver not in ("donor", "spouse"):
        raise InputError(w + ": relation, kind or giver is not a known value")
    if paid not in PAID_TO[kind]:
        raise InputError("%s.paid_to must be %s for kind %s" % (w, " or ".join(PAID_TO[kind]), kind))
    amount = money(g["amount"], w + ".amount")
    reimbursed = money(g["reimbursed"], w + ".reimbursed") if "reimbursed" in g else Fraction(0)
    if reimbursed > amount or (reimbursed and kind != "medical"):
        raise InputError(w + ".reimbursed is only for medical gifts and must not be above the amount")
    if relation == "spouse":
        if sp is None or donee != sp.pid or giver != "donor" or not in_marriage(sp, d):
            raise InputError(w + ": a spouse gift must go from the donor to the spouse during the marriage")
    elif donee in (donor.pid, sp.pid if sp else ""):
        raise InputError(w + ".donee must not be the donor or the spouse for relation other")
    if giver == "spouse" and sp is None:
        raise InputError(w + ".giver is spouse but the ledger has no spouse")
    return Gift(n + 1, d, donee, relation, kind, paid, amount, reimbursed, giver)


def load_stated(raw: Any) -> Dict[int, Stated]:
    out: Dict[int, Stated] = {}
    for k, v in raw.items():
        if k == "estate_inclusion_qtp":
            continue
        if len(k) != 4 or not all(c in DIGITS for c in k) or int(k) not in TABLE_YEARS:
            raise InputError("stated: key %s is not a year in the table or estate_inclusion_qtp" % k)
        w = "stated." + k
        s = keys(v, ["per_donee_taxable", "total_taxable", "credit_used"], w)
        per = s["per_donee_taxable"]
        if not isinstance(per, dict):
            raise InputError(w + ".per_donee_taxable must be an object")
        out[int(k)] = Stated({pid(a, w + " donee id"): money(b, w + "." + a) for a, b in per.items()}, money(s["total_taxable"], w + ".total_taxable"),
                             money(s["credit_used"], w + ".credit_used"))
    return out


def load_ledger(data: bytes) -> Ledger:
    r = keys(parse_bytes(data), ["donor", "split_years", "gifts", "qtp_elections", "stated"], "ledger", ["spouse"])
    d = keys(r["donor"], ["id", "citizen_or_resident"], "donor", ["date_of_death"])
    donor = Donor(pid(d["id"], "donor.id"), flag(d["citizen_or_resident"], "donor.citizen_or_resident"), when(d["date_of_death"], "donor.date_of_death") if "date_of_death" in d else None)
    sp: Optional[Spouse] = None
    if "spouse" in r:
        s = keys(r["spouse"], ["id", "us_citizen", "citizen_or_resident", "married_from"], "spouse", ["married_to", "remarried_same_year"])
        end = when(s["married_to"], "spouse.married_to") if "married_to" in s else None
        sp = Spouse(pid(s["id"], "spouse.id"), flag(s["us_citizen"], "spouse.us_citizen"), flag(s["citizen_or_resident"], "spouse.citizen_or_resident"),
                    when(s["married_from"], "spouse.married_from"), end, flag(s.get("remarried_same_year", False), "spouse.remarried_same_year"))
        if end is not None and end < sp.start:
            raise InputError("spouse.married_to is before married_from")
        if sp.pid == donor.pid:
            raise InputError("spouse.id must differ from donor.id")
    ys, gs, es = r["split_years"], r["gifts"], r["qtp_elections"]
    if not isinstance(ys, list) or not isinstance(gs, list) or not isinstance(es, list) or len(gs) > 500 or len(es) > 100 or len(ys) > 10:
        raise InputError("split_years, gifts and qtp_elections must be lists (at most 10, 500 and 100 items)")
    years = [year_of(y, "split_years item") for y in ys]
    if len(set(years)) != len(years):
        raise InputError("split_years must not repeat a year")
    if donor.death is not None and any(y > donor.death.year for y in years):
        raise InputError("split_years item is after the donor's year of death")
    gifts = [load_gift(x, i, donor, sp) for i, x in enumerate(gs)]
    elections: List[Election] = []
    for i, x in enumerate(es):
        w = "qtp_elections[%d]" % i
        e = keys(x, ["year", "donee", "elected_amount"], w, ["line_b", "attachment"])
        ey = year_of(e["year"], w + ".year")
        if donor.death is not None and ey > donor.death.year:
            raise InputError(w + ".year is after the donor's year of death")
        elections.append(Election(ey, pid(e["donee"], w + ".donee"), money(e["elected_amount"], w + ".elected_amount"),
                                  flag(e.get("line_b", True), w + ".line_b"), flag(e.get("attachment", False), w + ".attachment")))
    if len(set((e.year, e.donee) for e in elections)) != len(elections):
        raise InputError("qtp_elections must not repeat a year and donee")
    st = r["stated"]
    if not isinstance(st, dict):
        raise InputError("stated must be an object")
    estate = money(st["estate_inclusion_qtp"], "stated.estate_inclusion_qtp") if "estate_inclusion_qtp" in st else None
    return Ledger(donor, sp, years, gifts, elections, load_stated(st), estate)
