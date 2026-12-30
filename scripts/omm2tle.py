#!/usr/bin/env python3
"""omm2tle.py <in.csv> <out.tle>

Writes the TLE form of a CelesTrak GP element set file in OMM CSV form.

Only objects whose catalog number fits the TLE format (1 to 99999) are
written: the format has five columns for it, so objects cataloged from 100000
on exist in the OMM file only. This is also what CelesTrak's own TLE output
does.

Each object becomes three lines: the name padded to 24 columns, then element
lines 1 and 2, in the order of the input, with LF line ends. Each value is
reduced to the width of its TLE field the way CelesTrak's own TLE output does
it (eccentricity truncated, long names cut and marked with '*'). Compared with
CelesTrak's file for the same objects, only the fifth digit of the drag term
can differ, by one, when the source value falls halfway.

Prints "<written> <skipped>" and exits non-zero when the input is not an OMM
CSV file or when any row is malformed (nothing is then written).
"""
import csv
import sys
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_DOWN, ROUND_HALF_UP

FIELDS = (
    "OBJECT_NAME", "OBJECT_ID", "EPOCH", "MEAN_MOTION", "ECCENTRICITY",
    "INCLINATION", "RA_OF_ASC_NODE", "ARG_OF_PERICENTER", "MEAN_ANOMALY",
    "EPHEMERIS_TYPE", "CLASSIFICATION_TYPE", "NORAD_CAT_ID", "ELEMENT_SET_NO",
    "REV_AT_EPOCH", "BSTAR", "MEAN_MOTION_DOT", "MEAN_MOTION_DDOT",
)
MAX_TLE_CATNR = 99999


class Malformed(Exception):
    pass


def dec(text, what):
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        raise Malformed("%s is not a number: %r" % (what, text))
    if not value.is_finite():
        raise Malformed("%s is not finite: %r" % (what, text))
    return value


def fixed(value, decimals):
    return value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def checksum(line):
    total = 0
    for c in line:
        if c.isdigit():
            total += ord(c) - 48
        elif c == "-":
            total += 1
    return str(total % 10)


def intl_designator(object_id):
    """'1998-067A' -> '98067A  ' (8 columns); anything else -> blanks."""
    oid = object_id.strip()
    if (len(oid) >= 9 and oid[4] == "-" and oid[:4].isdigit()
            and oid[5:8].isdigit() and 1 <= len(oid[8:]) <= 3 and oid[8:].isalpha()):
        return (oid[2:4] + oid[5:8] + oid[8:]).ljust(8)
    return " " * 8


def epoch_field(epoch):
    """'2026-12-30T05:10:32.122848' -> '26364.21564957' (14 columns)."""
    e = epoch.strip().rstrip("Z")
    try:
        day, _, clock = e.partition("T")
        y, m, d = (int(x) for x in day.split("-"))
        hh, mm, ss = (clock or "00:00:00").split(":")
        doy = date(y, m, d).timetuple().tm_yday
        seconds = int(hh) * 3600 + int(mm) * 60 + Decimal(ss)
    except (ValueError, InvalidOperation):
        raise Malformed("EPOCH is not a date: %r" % epoch)
    if not (0 <= seconds < 86400):
        raise Malformed("EPOCH is not a date: %r" % epoch)
    # Eight decimals of a day. Never round up into the next day.
    frac = int(fixed(seconds / Decimal(86400) * 10**8, 0))
    frac = min(frac, 10**8 - 1)
    return "%02d%03d.%08d" % (y % 100, doy, frac)


def signed_fraction(value, what):
    """First derivative of the mean motion: sign column + '.NNNNNNNN'."""
    q = fixed(abs(value), 8)
    if q >= 1:
        raise Malformed("%s does not fit its TLE field: %s" % (what, value))
    return ("-" if value < 0 and q != 0 else " ") + format(q, "f")[1:]


def exponent_field(value, what):
    """Assumed-decimal-point notation: sign, 5 digits, exponent sign, digit.

    0.00017180 -> ' 17180-3', 0 -> ' 00000+0'. An exact half goes down
    (.281235E-3 gives 28123), which is what CelesTrak's TLE output shows.
    """
    if value == 0:
        return " 00000+0"
    mag = abs(value)
    exp = mag.adjusted() + 1                    # mag = 0.ddddd x 10^exp
    mant = int(mag.scaleb(5 - exp).quantize(Decimal(1), rounding=ROUND_HALF_DOWN))
    if mant >= 100000:                          # 0.999996 -> 1.00000
        mant //= 10
        exp += 1
    if exp < -9:
        return " 00000+0"
    if exp > 9:
        raise Malformed("%s does not fit its TLE field: %s" % (what, value))
    return "%s%05d%s%d" % ("-" if value < 0 else " ", mant, "-" if exp < 0 else "+", abs(exp))


def angle(value, what):
    q = fixed(value, 4)
    if not (0 <= q < 1000):
        raise Malformed("%s does not fit its TLE field: %s" % (what, value))
    return format(q, "f").rjust(8)


def name_line(name):
    """The name on 24 columns. A longer name is cut and marked with '*',
    keeping a closing parenthesis, as CelesTrak's TLE output does."""
    name = name.strip()
    if len(name) > 24:
        name = name[:22] + "*)" if name.endswith(")") else name[:23] + "*"
    return name.ljust(24)


def to_tle(row):
    """One OMM row (dict) -> (name line, line 1, line 2), or None when the
    catalog number does not fit the TLE format."""
    try:
        catnr = int(row["NORAD_CAT_ID"].strip())
    except ValueError:
        raise Malformed("NORAD_CAT_ID is not an integer: %r" % row["NORAD_CAT_ID"])
    if catnr < 1:
        raise Malformed("NORAD_CAT_ID out of range: %d" % catnr)
    if catnr > MAX_TLE_CATNR:
        return None

    # Truncated, not rounded: that is what CelesTrak's TLE output does.
    ecc = dec(row["ECCENTRICITY"], "ECCENTRICITY").quantize(Decimal("1e-7"), rounding=ROUND_DOWN)
    if not (0 <= ecc < 1):
        raise Malformed("ECCENTRICITY out of range: %s" % row["ECCENTRICITY"])
    motion = fixed(dec(row["MEAN_MOTION"], "MEAN_MOTION"), 8)
    if not (0 < motion < 100):
        raise Malformed("MEAN_MOTION out of range: %s" % row["MEAN_MOTION"])
    try:
        elset = int(row["ELEMENT_SET_NO"].strip() or "0") % 10000
        rev = int(row["REV_AT_EPOCH"].strip() or "0") % 100000
    except ValueError:
        raise Malformed("ELEMENT_SET_NO or REV_AT_EPOCH is not an integer")
    classification = (row["CLASSIFICATION_TYPE"].strip() or "U")[0]
    ephemeris = (row["EPHEMERIS_TYPE"].strip() or "0")[0]

    sat = "%05d" % catnr
    line1 = "1 %s%s %s %s %s %s %s %s %s" % (
        sat, classification, intl_designator(row["OBJECT_ID"]),
        epoch_field(row["EPOCH"]),
        signed_fraction(dec(row["MEAN_MOTION_DOT"], "MEAN_MOTION_DOT"), "MEAN_MOTION_DOT"),
        exponent_field(dec(row["MEAN_MOTION_DDOT"], "MEAN_MOTION_DDOT"), "MEAN_MOTION_DDOT"),
        exponent_field(dec(row["BSTAR"], "BSTAR"), "BSTAR"),
        ephemeris, str(elset).rjust(4))
    line2 = "2 %s %s %s %s %s %s %s%s" % (
        sat,
        angle(dec(row["INCLINATION"], "INCLINATION"), "INCLINATION"),
        angle(dec(row["RA_OF_ASC_NODE"], "RA_OF_ASC_NODE"), "RA_OF_ASC_NODE"),
        format(ecc, "f")[2:],
        angle(dec(row["ARG_OF_PERICENTER"], "ARG_OF_PERICENTER"), "ARG_OF_PERICENTER"),
        angle(dec(row["MEAN_ANOMALY"], "MEAN_ANOMALY"), "MEAN_ANOMALY"),
        format(motion, "f").rjust(11), str(rev).rjust(5))
    if len(line1) != 68 or len(line2) != 68:
        raise Malformed("element line of the wrong width for catalog number %d" % catnr)
    return name_line(row["OBJECT_NAME"]), line1 + checksum(line1), line2 + checksum(line2)


def convert(csv_text):
    """-> (tle text, written, skipped). Raises Malformed."""
    reader = csv.DictReader(csv_text.splitlines())
    if reader.fieldnames is None or any(f not in reader.fieldnames for f in FIELDS):
        raise Malformed("not an OMM CSV file (header: %r)" % (reader.fieldnames,))
    out = []
    written = skipped = 0
    for n, row in enumerate(reader, start=2):
        if any(row.get(f) is None for f in FIELDS):
            raise Malformed("row %d has too few fields" % n)
        try:
            lines = to_tle(row)
        except Malformed as e:
            raise Malformed("row %d: %s" % (n, e))
        if lines is None:
            skipped += 1
        else:
            out.extend(lines)
            written += 1
    return "".join(line + "\n" for line in out), written, skipped


def main(argv):
    if len(argv) != 3:
        sys.stderr.write(__doc__)
        return 2
    with open(argv[1], encoding="utf-8", newline="") as f:
        text = f.read()
    try:
        tle, written, skipped = convert(text)
    except Malformed as e:
        sys.stderr.write("omm2tle: %s: %s\n" % (argv[1], e))
        return 1
    with open(argv[2], "w", encoding="utf-8", newline="\n") as f:
        f.write(tle)
    print(written, skipped)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
