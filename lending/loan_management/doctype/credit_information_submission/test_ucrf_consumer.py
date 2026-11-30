# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe

from lending.loan_management.doctype.credit_information_submission.ucrf_consumer import (
	check_row,
	write_file,
)
from lending.tests.utils import LendingTestSuite

MEMBER = frappe._dict(user_id="NB00000001USR", password="secret", member_code="NB00000001", short_name="TESTFIN")


def clean_row(**values):
	return frappe._dict(
		{
			"loan": "ACC-LOAN-2024-00001",
			"record_format": "Consumer",
			"borrower_name": "Haren Patel",
			"date_of_birth": "1985-08-15",
			"gender": "Male",
			"pan": "ABCPD1234E",
			"mobile_no": "+91 98765 43210",
			"email_id": "haren@example.com",
			"address_line": "Flat 4, MG Road",
			"city": "Pune",
			"state": "Maharashtra",
			"pincode": "411001",
			"account_type": "05",
			"ownership_indicator": "1",
			"date_opened": "2024-03-05",
			"date_of_last_payment": "2024-04-05",
			"last_payment_amount": 4782.4,
			"sanctioned_amount": 100000,
			"current_balance": 96500.6,
			"amount_overdue": 4782.4,
			"days_past_due": 26,
			"asset_classification": "05",
			"rate_of_interest": 8.5,
			"repayment_tenure": 22,
			"emi_amount": 4900,
			"payment_frequency": "03",
			"collateral_type": "00",
			**values,
		}
	)


class TestUCRFConsumer(LendingTestSuite):
	def test_a_clean_row_has_no_problems(self):
		self.assertEqual(check_row(clean_row(), "2024-04-30"), ([], []))

	def test_rows_the_bureau_would_reject(self):
		cases = {
			"Name is made of initials only": {"borrower_name": "H P"},
			"one-word name needs the PAN": {"borrower_name": "Haren", "pan": None},
			"characters the bureaus refuse": {"borrower_name": "Haren Patel & Sons"},
			"Date of Birth is missing": {"date_of_birth": None},
			"younger than 16": {"date_of_birth": "2015-01-01"},
			"Neither a valid PAN nor a valid mobile": {"pan": None, "mobile_no": "12345"},
			"is not in Maharashtra": {"pincode": "560001"},
			"is not a valid 6-digit PIN": {"pincode": "411000"},
			"is not a known state": {"state": "Atlantis"},
			"Days past due without an overdue amount": {"amount_overdue": 0},
			"without a written-off amount": {"credit_facility_status": "02"},
			"commercial format": {"record_format": "Commercial"},
			"no Bureau Account Type": {"account_type": None},
			"plain ASCII": {"address_line": "फ्लैट 4, एमजी रोड"},
		}
		for expected, values in cases.items():
			with self.subTest(expected):
				problems, _warnings = check_row(clean_row(**values), "2024-04-30")
				self.assertTrue(any(expected in problem for problem in problems), problems)

		# A name with S/O is allowed; a gender the bureaus do not code only drops the field
		self.assertEqual(check_row(clean_row(borrower_name="Amit S/O Sunil"), "2024-04-30")[0], [])
		problems, warnings = check_row(clean_row(gender="Unknown"), "2024-04-30")
		self.assertEqual(problems, [])
		self.assertTrue(warnings)

	def test_the_file_follows_the_consumer_format(self):
		content = write_file(MEMBER, "2024-04-30", [clean_row()])

		# Header: fixed 146 bytes, version 12, the date the data is as of
		header = content[:146]
		self.assertTrue(header.startswith("TUDF12NB00000001USR"))
		self.assertEqual(header[36:52], "TESTFIN".ljust(16))
		self.assertEqual(header[54:62], "30042024")
		self.assertEqual(header[62:92], "secret".ljust(30))
		self.assertTrue(content.endswith("ES02**TRLR"))

		record = content[146:-4]
		# The spec's own example: 0111HAREN PATEL
		self.assertTrue(record.startswith("PN03N010111HAREN PATEL07081508198508012"))
		self.assertIn("ID03I01010201021" + "0ABCPD1234E", record)
		self.assertIn("PT03T01011098765432100302" + "01", record)
		self.assertIn("PA03A010121FLAT 4, MG ROAD, PUNE0602270706411001080204", record)
		account = record[record.index("TL04T001") :]
		for expected in (
			"0110NB00000001",
			"0207TESTFIN",
			"0319ACC-LOAN-2024-00001",
			"040205",
			"050" + "11",
			"080805032024",
			"090805042024",
			"110830042024",
			"1206100000",
			"130596501",
			"14044782",
			"150226",
			"260205",
			"38048.50",
			"390222",
			"40044900",
			"440203",
			"45044782",
		):
			self.assertIn(expected, account)

	def test_a_negative_balance_carries_a_trailing_sign(self):
		content = write_file(MEMBER, "2024-04-30", [clean_row(current_balance=-1234)])
		self.assertIn("13051234-", content)
