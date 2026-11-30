# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

# The four credit bureaus' Uniform Credit Reporting Format, consumer repository, version 3.73
# (Apr 2025), published by Experian India. Segment codes, field tags, lengths, code tables and
# the record rejection rules below follow that document; a later version is a change to this data.

import re

from frappe import _
from frappe.utils import add_years, cint, flt, getdate

VERSION = "12"
HEADER_LENGTH = 146
NAME_FIELD_LENGTH = 26
NAME_FIELDS = 5
ADDRESS_LINE_LENGTH = 40
ADDRESS_LINES = 5
MAX_DAYS_PAST_DUE = 900
AUTHENTICATION_METHOD = "L"

GENDER_CODES = {"female": "1", "male": "2", "transgender": "3"}
PAN_ID_TYPE, CKYC_ID_TYPE = "01", "09"
MOBILE_PHONE = "01"
ADDRESS_NOT_CATEGORISED = "04"
NO_COLLATERAL = "00"
# Statuses that need the written-off amounts (Tag 41, 42), and the settlement amount (Tag 43)
WRITTEN_OFF_STATUSES = ("02", "03", "04", "13", "15", "16")
SETTLED_STATUSES = ("03", "04", "15", "16")

# Appendix B, with the names states use now
STATE_CODES = {
	"jammu & kashmir": "01",
	"jammu and kashmir": "01",
	"ladakh": "01",
	"himachal pradesh": "02",
	"punjab": "03",
	"chandigarh": "04",
	"uttaranchal": "05",
	"uttarakhand": "05",
	"haryana": "06",
	"delhi": "07",
	"rajasthan": "08",
	"uttar pradesh": "09",
	"bihar": "10",
	"sikkim": "11",
	"arunachal pradesh": "12",
	"nagaland": "13",
	"manipur": "14",
	"mizoram": "15",
	"tripura": "16",
	"meghalaya": "17",
	"assam": "18",
	"west bengal": "19",
	"jharkhand": "20",
	"orissa": "21",
	"odisha": "21",
	"chhattisgarh": "22",
	"madhya pradesh": "23",
	"gujarat": "24",
	"daman & diu": "25",
	"daman and diu": "25",
	"dadra & nagar haveli": "26",
	"dadra and nagar haveli": "26",
	"dadra and nagar haveli and daman and diu": "26",
	"maharashtra": "27",
	"andhra pradesh": "28",
	"karnataka": "29",
	"goa": "30",
	"lakshadweep": "31",
	"kerala": "32",
	"tamil nadu": "33",
	"pondicherry": "34",
	"puducherry": "34",
	"andaman & nicobar islands": "35",
	"andaman and nicobar islands": "35",
	"telangana": "36",
}

# Appendix C: the first two digits a PIN code may start with, per state code
PIN_PREFIXES = {
	"01": (18, 19),
	"02": (17, 17),
	"03": (14, 16),
	"04": (16, 16),
	"05": (24, 26),
	"06": (12, 13),
	"07": (11, 11),
	"08": (30, 34),
	"09": (20, 28),
	"10": (80, 85),
	"11": (73, 73),
	"12": (78, 79),
	"13": (79, 79),
	"14": (79, 79),
	"15": (79, 79),
	"16": (72, 79),
	"17": (79, 79),
	"18": (78, 79),
	"19": (70, 74),
	"20": (81, 83),
	"21": (75, 77),
	"22": (46, 49),
	"23": (45, 48),
	"24": (36, 39),
	"25": (36, 39),
	"26": (39, 39),
	"27": (40, 44),
	"28": (50, 56),
	"29": (53, 59),
	"30": (40, 40),
	"31": (67, 68),
	"32": (67, 69),
	"33": (53, 66),
	"34": (53, 67),
	"35": (74, 74),
	"36": (50, 56),
}

PAN_PATTERN = re.compile(r"^[A-Z]{3}[PH][A-Z][0-9]{4}[A-Z]$")
# Appendix A: letters, spaces and . ' - only; S/O, W/O, D/O are the one use of a slash
NAME_PATTERN = re.compile(r"^[A-Za-z .'\-]+$")
RELATION_PATTERN = re.compile(r"\b[SWD][/\\]O\b", re.IGNORECASE)
# Character type P: printable ASCII 32-126
PRINTABLE_PATTERN = re.compile(r"^[\x20-\x7e]*$")


def field(tag, value):
	value = str(value)
	return f"{tag}{len(value):02d}{value}"


def segment(tag, code):
	return f"{tag}{len(code):02d}{code}"


def date(value):
	return getdate(value).strftime("%d%m%Y")


def amount(value):
	# Whole rupees, rounded half up
	return int(flt(value, 0))


def get_state_code(state):
	return STATE_CODES.get(re.sub(r"\s+", " ", (state or "").strip().lower()))


def get_pincode(pincode):
	return re.sub(r"\D", "", pincode or "")


def get_mobile(number):
	digits = re.sub(r"\D", "", number or "")
	if len(digits) == 12 and digits.startswith("91"):
		digits = digits[2:]
	elif len(digits) == 11 and digits.startswith("0"):
		digits = digits[1:]
	return digits if re.match(r"^[6-9][0-9]{9}$", digits) else None


def get_pan(pan):
	pan = re.sub(r"[\s-]", "", pan or "").upper()
	return pan if PAN_PATTERN.match(pan) else None


def split_words(text, length, parts):
	# The spec forbids splitting a word across two fields; None when the text does not fit
	lines, current = [], ""
	for word in (text or "").split():
		if len(word) > length:
			return None
		candidate = f"{current} {word}".strip()
		if len(candidate) <= length:
			current = candidate
		else:
			lines.append(current)
			current = word
	if current:
		lines.append(current)
	return lines if len(lines) <= parts else None


def check_row(row, reference_date):
	# (problems, warnings): a problem makes the bureau reject the record, so the row is left out
	# of the file; a warning only drops a field
	problems, warnings = [], []
	reference_date = getdate(reference_date)

	if row.record_format == "Commercial":
		problems.append(_("The borrower is a firm; the commercial format is not written yet"))

	name = (row.borrower_name or "").strip()
	words = [word for word in re.split(r"\s+", name) if word]
	if not words:
		problems.append(_("Name is missing"))
	elif not NAME_PATTERN.match(RELATION_PATTERN.sub("", name)):
		problems.append(_("Name has characters the bureaus refuse (only letters, spaces and . ' - are allowed)"))
	elif all(len(word.rstrip(".")) == 1 for word in words):
		problems.append(_("Name is made of initials only"))
	elif split_words(name, NAME_FIELD_LENGTH, NAME_FIELDS) is None:
		problems.append(_("Name is too long, or has a word over 26 characters"))
	elif len(words) == 1 and not get_pan(row.pan):
		problems.append(_("A one-word name needs the PAN, or the father's or husband's name (S/O, W/O, D/O)"))

	if not row.date_of_birth:
		problems.append(_("Date of Birth is missing (required for accounts opened since 2005)"))
	elif getdate(row.date_of_birth) > add_years(reference_date, -16):
		problems.append(_("Date of Birth makes the borrower younger than 16"))
	elif row.date_opened and getdate(row.date_of_birth) >= getdate(row.date_opened):
		problems.append(_("Date of Birth is not before the Date Opened"))
	if not GENDER_CODES.get((row.gender or "").strip().lower()):
		warnings.append(_("Gender is missing or not Female, Male or Transgender"))

	if not get_pan(row.pan) and not get_mobile(row.mobile_no):
		problems.append(_("Neither a valid PAN nor a valid mobile number"))
	if row.email_id and not PRINTABLE_PATTERN.match(row.email_id):
		warnings.append(_("Email is not plain ASCII and is left out"))
	if row.pan and not get_pan(row.pan):
		warnings.append(_("PAN {0} is not a valid individual PAN").format(row.pan))
	if row.ckyc_number and not re.match(r"^[0-9]{14}$", row.ckyc_number):
		warnings.append(_("CKYC number must be 14 digits"))

	address = ", ".join(filter(None, [row.address_line, row.city]))
	state_code = get_state_code(row.state)
	pincode = get_pincode(row.pincode)
	if len((row.address_line or "").strip()) < 3:
		problems.append(_("Address is missing"))
	elif not PRINTABLE_PATTERN.match(address):
		problems.append(_("Address must be in English letters; the bureau file is plain ASCII"))
	elif split_words(address, ADDRESS_LINE_LENGTH, ADDRESS_LINES) is None:
		problems.append(_("Address is too long for five lines of 40 characters"))
	if not state_code:
		problems.append(_("State {0} is not a known state").format(row.state or ""))
	if len(pincode) != 6 or pincode.endswith("000"):
		problems.append(_("PIN code {0} is not a valid 6-digit PIN").format(row.pincode or ""))
	elif state_code and not (PIN_PREFIXES[state_code][0] <= cint(pincode[:2]) <= PIN_PREFIXES[state_code][1]):
		problems.append(_("PIN code {0} is not in {1}").format(pincode, row.state))

	if not row.account_type:
		problems.append(_("The loan product has no Bureau Account Type"))
	if not row.date_opened:
		problems.append(_("Date Opened is missing"))
	if cint(row.days_past_due) > 0 and amount(row.amount_overdue) <= 0:
		problems.append(_("Days past due without an overdue amount"))
	if amount(row.amount_overdue) > 0 and cint(row.days_past_due) <= 0:
		problems.append(_("An overdue amount without days past due"))
	if row.credit_facility_status in WRITTEN_OFF_STATUSES and amount(row.written_off_amount) <= 0:
		problems.append(_("Written-off or settled without a written-off amount"))
	if row.date_closed and amount(row.current_balance) != 0:
		warnings.append(_("Closed with a balance; the closed date is left out"))

	return problems, warnings


def write_file(member, reference_date, rows):
	# member: user_id, password, member_code, short_name. rows: the rows with no problems.
	reference_date = getdate(reference_date)
	parts = [header(member, reference_date)]
	for row in rows:
		parts.append(record(member, reference_date, row))
	parts.append("TRLR")
	return "".join(parts)


def header(member, reference_date):
	value = (
		"TUDF"
		+ VERSION
		+ member.user_id.ljust(30)[:30]
		+ member.short_name.ljust(16)[:16]
		+ "  "
		+ date(reference_date)
		+ member.password.ljust(30)[:30]
		+ AUTHENTICATION_METHOD
		+ "00000"
		+ " " * 48
	)
	assert len(value) == HEADER_LENGTH, len(value)
	return value


def record(member, reference_date, row):
	return "".join(
		[
			name_segment(row),
			id_segments(row),
			phone_segment(row),
			email_segment(row),
			address_segment(row),
			account_segment(member, reference_date, row),
			"ES02**",
		]
	)


def name_segment(row):
	name = row.borrower_name.strip().upper()
	value = segment("PN", "N01")
	for index, part in enumerate(split_words(name, NAME_FIELD_LENGTH, NAME_FIELDS), start=1):
		value += field(f"{index:02d}", part)
	if row.date_of_birth:
		value += field("07", date(row.date_of_birth))
	gender = GENDER_CODES.get((row.gender or "").strip().lower())
	if gender:
		value += field("08", gender)
	return value


def id_segments(row):
	ids = []
	pan = get_pan(row.pan)
	if pan:
		ids.append((PAN_ID_TYPE, pan))
	if row.ckyc_number and re.match(r"^[0-9]{14}$", row.ckyc_number):
		ids.append((CKYC_ID_TYPE, row.ckyc_number))
	return "".join(
		segment("ID", f"I{index:02d}") + field("01", id_type) + field("02", number)
		for index, (id_type, number) in enumerate(ids, start=1)
	)


def phone_segment(row):
	mobile = get_mobile(row.mobile_no)
	return segment("PT", "T01") + field("01", mobile) + field("03", MOBILE_PHONE) if mobile else ""


def email_segment(row):
	email = (row.email_id or "").strip()
	if not email or len(email) > 70 or not PRINTABLE_PATTERN.match(email):
		return ""
	return segment("EC", "C01") + field("01", email.upper())


def address_segment(row):
	address = ", ".join(filter(None, [row.address_line, row.city])).upper()
	value = segment("PA", "A01")
	for index, line in enumerate(split_words(address, ADDRESS_LINE_LENGTH, ADDRESS_LINES), start=1):
		value += field(f"{index:02d}", line)
	value += field("06", get_state_code(row.state))
	value += field("07", get_pincode(row.pincode))
	value += field("08", ADDRESS_NOT_CATEGORISED)
	return value


def account_segment(member, reference_date, row):
	balance = amount(row.current_balance)
	fields = [
		("01", member.member_code),
		("02", member.short_name),
		("03", row.loan[:25]),
		("04", row.account_type),
		("05", row.ownership_indicator or "1"),
		("08", date(row.date_opened)),
		("09", date(row.date_of_last_payment) if row.date_of_last_payment else None),
		# The closed date goes only with a zero balance
		("10", date(row.date_closed) if row.date_closed and balance == 0 else None),
		("11", date(reference_date)),
		("12", amount(row.sanctioned_amount)),
		("13", f"{abs(balance)}-" if balance < 0 else balance),
		("14", amount(row.amount_overdue) or None),
		("15", min(cint(row.days_past_due), MAX_DAYS_PAST_DUE)),
		("22", row.credit_facility_status or None),
		("26", row.asset_classification or None),
	]
	collateral_type = row.collateral_type or NO_COLLATERAL
	if collateral_type != NO_COLLATERAL and amount(row.collateral_value) > 0:
		fields += [("34", amount(row.collateral_value)), ("35", collateral_type)]
	fields += [
		("38", f"{flt(row.rate_of_interest):.2f}" if flt(row.rate_of_interest) > 0 else None),
		("39", cint(row.repayment_tenure) or None),
		("40", amount(row.emi_amount) or None),
	]
	if row.credit_facility_status in WRITTEN_OFF_STATUSES:
		fields += [("41", amount(row.written_off_amount)), ("42", amount(row.written_off_amount))]
	if row.credit_facility_status in SETTLED_STATUSES and amount(row.settlement_amount) > 0:
		fields += [("43", amount(row.settlement_amount))]
	fields += [
		("44", row.payment_frequency or None),
		("45", amount(row.last_payment_amount) or None),
	]
	return segment("TL", "T001") + "".join(field(tag, value) for tag, value in fields if value not in (None, ""))
