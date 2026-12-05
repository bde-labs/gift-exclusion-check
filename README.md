# gift-exclusion-check

Check a made-up family gift ledger against annual-exclusion and split-gift rules.

[![Checks](https://github.com/bde-labs/gift-exclusion-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/gift-exclusion-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing. Pass a ledger on your machine.
uvx --from git+https://github.com/bde-labs/gift-exclusion-check gift-exclusion-check path/to/ledger.json

# Or install as a CLI command, then pass a local file
pipx install git+https://github.com/bde-labs/gift-exclusion-check
gift-exclusion-check path/to/ledger.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/gift-exclusion-check.git && cd gift-exclusion-check
python3 -B -m gift_exclusion_check samples/ledger.json
```

`uvx` and `pipx` do not ship the bundled samples. Pass a file that already exists on your machine. After you clone the repository, `samples/ledger.json` exits 0 and ends with:

```
files: 1, errors: 0, warnings: 0
```

Pass one or more ledger paths. A flag, including `--bogus`, exits 2 and writes `error: expected one or more ledger files` on standard error. Exit 1 when any finding is an `error`. Exit 0 otherwise. A float literal or a JSON number exits 2.

An offline engineering checker and teaching aid for **made-up** family gift ledgers. It is not tax or legal advice and does not file anything. It uses only the Python 3 standard library, reads no network and writes no files.

## Use

    python3 -B -m gift_exclusion_check LEDGER [LEDGER ...]
    bash check

Each file holds one ledger: `donor`, an optional `spouse`, `split_years`, `gifts`, `qtp_elections` and the `stated` figures to compare (see `samples/ledger.json`). Money is a decimal string of dollars with at most 2 decimals; a float literal or a JSON number exits 2. A year outside 2025 to 2027 exits 2. The ledger is read from the donor's side: in a split year the donor's return carries half of every third-party gift made by either spouse during the marriage.

Output is one line per finding, `<file> <year> <check-id> <severity>: <message>` (the year is `-` for the whole ledger), then `files: N, errors: X, warnings: W`. Exit 0 with no `error`, 1 with at least one `error`, 2 for bad input or usage.

## Figures

| Year | Annual exclusion | Non-citizen spouse | Basic exclusion | Applicable credit |
| --- | --- | --- | --- | --- |
| 2025 | 19,000 | 190,000 | 13,990,000 | 5,541,800 |
| 2026 | 19,000 | 194,000 | 15,000,000 | 5,945,800 |
| 2027 | 20,000 | 201,000 | 15,480,000 | 6,137,800 |

Sources: Rev. Proc. 2024-40, 2025-32 and 2026-35, and P.L. 119-21. The credit is computed from the 26 U.S.C. 2001(c) schedule, so the 2027 credit is a computed value.

## Checks

- `annual-exclusion` (2503(b), 2523(i)(2)): per donee and year, present interests up to that year's exclusion are excluded and future interests get none. A US-citizen spouse gets the marital deduction. A non-citizen spouse gets that year's non-citizen limit instead. A stated figure that matches another year's figure gets a specific `error`. The total and the credit used are recomputed from the 2001(c) schedule.
- `split-year` (2513): in a split year every third-party gift made during the marriage is halved. A split is not valid when a spouse is not a citizen or resident or when the spouse remarried that year. Gifts that are split for some donees and not for others get a `partial split` `error`.
- `direct-payment` (2503(e)): tuition paid to an institution and medical bills paid to a provider are excluded without limit. Tuition paid to the donee, reimbursed medical amounts and 529 items go through the annual exclusion. Treating them as unlimited is an `error`.
- `qtp-election` (529(c)(2)(B), (c)(4)(C), proposed regulation 1.529-5, never finalized): gifts are split first, then each spouse elects. The cap is 5 times the exclusion of the contribution year, the excess is a gift at once and one fifth is deemed in each of 5 years. Extra room in later years is reported as `info`. If the donor dies, the fifths for calendar years beginning after the date of death go into `estate_inclusion_qtp`. An election when the contributions do not exceed the exclusion is an `error`; a missing Line B box with an explaining attachment is a `warn` (PLR 200743001).

The IRS Form 709 Pat example text says "gift to A" where the beneficiary is Max. This tool keys each donee by its id, so the slip does not matter here; the numbers (24,000 reported in 2025, then 19,000 for Max in 2026) are reproduced in `samples/ledger.json`.

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/gift-exclusion-check/issues) or start a [discussion](https://github.com/bde-labs/gift-exclusion-check/discussions). Run `bash check` from the repository root to verify all tests offline.
