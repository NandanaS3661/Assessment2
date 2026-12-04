#!/usr/bin/env python3
"""Generate the fictional Kestrel Bank policy documents used for RAG (PDF, DOCX and TXT).

    pip install reportlab python-docx
    python scripts/generate_sample_docs.py

The assessment says teams must not share one fixed set of documents. Change BANK, the numbers in
CONTENT, or add your own sections, regenerate, and then update eval/eval_set.json to match.
"""
from __future__ import annotations

import os

BANK = "Kestrel Bank"
HELPLINE = "1800-419-5577"
OUT = os.path.join(os.path.dirname(__file__), "..", "sample-docs")

CONTENT = {
    "savings-account-terms.pdf": ("Savings Account - Terms and Conditions", "Version 4.2, effective 1 April 2026", [
        [("1. Scope", f"These terms apply to all Regular Savings, Salary Savings and Basic Savings Bank Deposit Accounts (BSBDA) "
          f"opened with {BANK}. They should be read together with the Schedule of Fees and Charges and the Privacy Policy."),
         ("2. Eligibility and account opening", "Any resident individual aged 18 years or above may open a Regular Savings account. "
          "Minors aged 10 years and above may open an account operated by a guardian. Account opening requires completed KYC: "
          "a PAN card (or Form 60), and an officially valid document for identity and address such as Aadhaar, passport, voter ID "
          "or driving licence, and a recent photograph. Video-KYC is available through the mobile app."),
         ("3. Minimum average monthly balance (AMB)", "Regular Savings accounts must maintain a minimum average monthly balance "
          "(AMB) as follows: Rs. 5,000 for branches in metro and urban areas; Rs. 2,500 for branches in semi-urban areas; and "
          "Rs. 1,000 for branches in rural areas. The AMB is the sum of the closing balances of each day in the month divided by "
          "the number of days in that month."),
         ("4. Charges for not maintaining the AMB", "If the AMB is not maintained, a charge of 6% of the shortfall is levied, "
          "subject to a maximum of Rs. 400 per month plus GST. The customer is informed by SMS and e-mail before the charge is "
          "applied, and is given one month to restore the balance. The charge never makes the balance negative.")],
        [("5. Interest on savings deposits", "Interest is calculated on the daily closing balance and credited quarterly, in "
          "March, June, September and December. Current rates: 3.00% per annum on balances up to Rs. 10 lakh and 3.50% per annum "
          "on the portion of the balance above Rs. 10 lakh. Rates may be revised; revisions are published on the website and "
          "in branches at least 15 days in advance."),
         ("6. Basic Savings Bank Deposit Account (BSBDA)", "The BSBDA is a zero-balance account. It allows up to 4 free cash "
          "withdrawals per month, including ATM withdrawals. A customer holding a BSBDA may not hold any other savings account "
          "with the bank."),
         ("7. Inactive and dormant accounts", "An account with no customer-initiated transaction for 12 months is classified as "
          "inactive. If there is no customer-initiated transaction for 24 months, the account is classified as dormant. A dormant "
          "account can be reactivated at any branch, or through Video-KYC, by submitting updated KYC documents. No charge is "
          "levied for reactivation."),
         ("8. Nomination", "Customers are encouraged to register a nominee. A nomination can be added, changed or cancelled at "
          "any time through the app or at a branch.")],
        [("9. Closing the account", "An account closed within 14 days of opening is closed free of charge. An account closed "
          "after 14 days but within 12 months of opening attracts a closure charge of Rs. 500 plus GST. There is no charge for "
          "closing an account after 12 months, or on the death of the account holder."),
         ("10. Standing instructions and auto-sweep", "Customers may set standing instructions for recurring payments. "
          "Balances above Rs. 1,00,000 can be auto-swept into fixed deposits in multiples of Rs. 10,000, if the customer opts in."),
         ("11. Contact", f"For any question about these terms call the 24x7 helpline {HELPLINE} or visit any {BANK} branch.")]]),

    "fees-and-charges-schedule.pdf": ("Schedule of Fees and Charges - Retail Banking", "Effective 1 July 2026. All charges are exclusive of GST at 18%.", [
        [("1. Debit cards", "Annual fee: Classic debit card Rs. 250; Platinum debit card Rs. 500. Replacement of a lost, "
          "stolen or damaged card: Rs. 200 per card. PIN regeneration through the app or ATM: free."),
         ("2. Overseas and foreign-currency card transactions", "All card transactions in a foreign currency, and transactions "
          "in rupees with merchants located outside India, attract a foreign currency mark-up fee of 3.5% of the transaction "
          "amount. International ATM cash withdrawals attract Rs. 150 per withdrawal in addition to the 3.5% mark-up. Balance "
          "enquiry at an international ATM costs Rs. 25."),
         ("3. Domestic ATM usage", "Customers get 5 free transactions per month (financial and non-financial) at Kestrel Bank "
          "ATMs. At other banks' ATMs, 3 free transactions per month are allowed in the six metro cities and 5 elsewhere. "
          "Beyond the free limit, each financial transaction costs Rs. 21 and each non-financial transaction costs Rs. 10."),
         ("4. Cash transactions at branches", "4 cash transactions (deposits and withdrawals together) per month at the home "
          "branch are free. Beyond that, Rs. 50 is charged per transaction. Cash deposits at a non-home branch above "
          "Rs. 25,000 per day cost Rs. 4 per Rs. 1,000 (minimum Rs. 50).")],
        [("5. Cheques", "25 cheque leaves per financial year are free for Regular Savings accounts. Additional cheque books cost "
          "Rs. 4 per leaf. Cheque returned unpaid for insufficient funds (cheque issued by the customer): Rs. 500 per instance. "
          "Cheque deposited by the customer and returned unpaid: Rs. 150 per instance. Stop-payment instruction: Rs. 100 per "
          "cheque through the branch, free through net banking."),
         ("6. Fund transfers", "NEFT, RTGS and IMPS transfers made through net banking or the mobile app are free. At the "
          "branch, NEFT costs Rs. 2.50 for amounts up to Rs. 10,000, Rs. 5 up to Rs. 1 lakh, Rs. 15 up to Rs. 2 lakh and "
          "Rs. 25 above Rs. 2 lakh. RTGS at the branch costs Rs. 25 for Rs. 2-5 lakh and Rs. 50 above Rs. 5 lakh. UPI payments are free."),
         ("7. Alerts and statements", "SMS alerts: Rs. 15 per quarter. E-mail statements: free. Duplicate physical statement: "
          "Rs. 100 per statement. Balance certificate or interest certificate: Rs. 100.")],
        [("8. Demand drafts", "Demand drafts cost Rs. 3 per Rs. 1,000, with a minimum charge of Rs. 50 and a maximum of "
          "Rs. 10,000. Cancellation of a demand draft costs Rs. 100."),
         ("9. Other charges", "Standing instruction failure due to insufficient funds: Rs. 200. ECS / NACH mandate return: "
          "Rs. 500. Locker rent depends on locker size and branch location and is published separately."),
         ("10. Changes to charges", "Any change in charges is notified at least 30 days in advance on the website, in "
          "branches and through account statements. Customers who disagree may close their account within 60 days of "
          "the notice without paying the closure charge.")]]),

    "loan-eligibility-policy.pdf": ("Personal Loan - Eligibility and Documentation Policy", "Retail Lending Policy RL-07, effective 1 May 2026", [
        [("1. Purpose", "This policy sets out who may apply for an unsecured personal loan from Kestrel Bank, how the loan "
          "amount is decided and which documents are required. Final approval is always made by the bank's credit team; "
          "the virtual assistant cannot approve or pre-approve loans."),
         ("2. Eligibility - salaried applicants", "Age: 21 to 58 years at the time of application, and not more than 60 "
          "years at the end of the loan tenure. Minimum net monthly income: Rs. 25,000 in metro cities and Rs. 20,000 in "
          "other locations. Work experience: at least 2 years in total and at least 1 year with the current employer. "
          "Credit score: a CIBIL score of 725 or above."),
         ("3. Eligibility - self-employed applicants", "Age: 25 to 60 years. Business vintage: at least 3 years in the "
          "same line of business. Income tax returns for the last 2 years showing an annual income of at least Rs. 5 lakh. "
          "Credit score: 725 or above.")],
        [("4. Loan amount, tenure and affordability", "Loan amount: Rs. 50,000 to Rs. 25,00,000. Tenure: 12 to 60 months. "
          "The total of all EMIs, including the new loan, must not exceed 50% of net monthly income (Fixed Obligation to "
          "Income Ratio, FOIR). Interest rates range from 10.75% to 18.00% per annum depending on the credit profile."),
         ("5. Fees", "Processing fee: 1.5% of the loan amount, minimum Rs. 2,500, plus GST. Part-prepayment and "
          "foreclosure are allowed after 12 EMIs have been paid; a foreclosure charge of 3% of the outstanding principal "
          "applies. Late payment of an EMI attracts penal charges of 2% per month on the overdue amount."),
         ("6. Documents required", "(a) PAN card. (b) Proof of identity and address: Aadhaar, passport, voter ID or driving "
          "licence. (c) Salaried: salary slips for the latest 3 months and Form 16 for the last year. Self-employed: income "
          "tax returns for the last 2 years with computation of income, and business registration proof. (d) Bank "
          "statements for the last 6 months. (e) One recent passport-size photograph. Existing Kestrel Bank salary-account "
          "customers need to provide only PAN and the latest salary slip.")],
        [("7. Decision timelines", "A decision is normally communicated within 2 working days of receiving complete "
          "documents. Approved loans are disbursed to a Kestrel Bank savings account within 1 working day of signing "
          "the loan agreement."),
         ("8. Reasons for rejection", "Applications may be declined for a low credit score, high existing obligations "
          "(FOIR above 50%), unverifiable employment or income, or incomplete documents. The reason is shared with the "
          "applicant in writing.")]]),

    "card-dispute-procedure.pdf": ("Card Transaction Dispute and Unauthorised Transaction Procedure", "Customer Protection Policy CP-03, effective 1 June 2026", [
        [("1. Raising a dispute", "A customer can dispute a debit or credit card transaction (for example an unauthorised "
          "transaction, a duplicate charge, goods or services not received, or an incorrect amount) within 30 days of the "
          "statement date on which the transaction first appears. Disputes can be raised in the mobile app (Cards > "
          f"Dispute a transaction), by calling the 24x7 helpline {HELPLINE}, or at any branch using the dispute form."),
         ("2. Report unauthorised transactions immediately", "If a card is lost or stolen, or a transaction is not "
          "recognised, block the card immediately in the app or through the helpline. The bank never asks for your PIN, "
          "OTP or CVV."),
         ("3. Customer liability for unauthorised electronic transactions", "Zero liability: if the customer reports the "
          "unauthorised transaction within 3 working days of receiving the bank's alert. Limited liability: if reported "
          "within 4 to 7 working days, the customer's liability is limited to the transaction value or Rs. 10,000 for "
          "savings accounts (Rs. 25,000 for current accounts and credit cards with a limit above Rs. 5 lakh), whichever "
          "is lower. Beyond 7 working days, liability is decided under the bank's board-approved policy.")],
        [("4. Provisional credit and resolution", "For an unauthorised transaction reported in time, the bank gives a "
          "provisional (shadow) credit of the disputed amount within 10 working days of the report. The dispute is "
          "investigated, including a chargeback to the merchant's bank where applicable, and resolved within 90 days."),
         ("5. ATM cash not dispensed", "If cash is not dispensed but the account is debited, the amount is reversed "
          "automatically within 5 working days of the transaction. If it is not, the bank pays compensation of Rs. 100 "
          "per day of delay to the customer."),
         ("6. Documents for a merchant dispute", "Copy of the card statement or transaction alert, any communication with "
          "the merchant, and proof of cancellation or non-delivery where relevant.")]]),

    "privacy-policy.pdf": ("Customer Privacy Policy", "Effective 1 January 2026, in line with the Digital Personal Data Protection Act, 2023", [
        [("1. Personal data we collect", "Identity and contact details (name, address, phone number, e-mail address), KYC "
          "documents (PAN, Aadhaar, passport), account and transaction data, device and app usage data, and the "
          "information customers give us in calls, chats and forms."),
         ("2. Why we use it", "To open and operate accounts, process transactions, meet legal and regulatory obligations "
          "(KYC, anti-money-laundering, tax), prevent fraud, handle complaints and, only with consent, send marketing."),
         ("3. Sharing", "Personal data is shared only with credit information companies (credit bureaus), regulators and "
          "law-enforcement agencies when the law requires it, and service providers bound by contract and "
          "confidentiality. Kestrel Bank does not sell personal data.")],
        [("4. Marketing consent", "Marketing messages are sent only with consent. Customers can withdraw consent at any time "
          "in the app (Profile > Privacy), by replying STOP to a marketing SMS, or at a branch."),
         ("5. Retention", "Account and transaction records are kept for 10 years after the account is closed or the "
          "business relationship ends, as required by banking and anti-money-laundering laws. Data not required by law "
          "is deleted or anonymised after that period."),
         ("6. Your rights", "Customers may ask to access, correct or update their personal data, request erasure of data "
          "that is no longer legally required, and nominate a person to exercise these rights. Requests are answered "
          "within 30 days."),
         ("7. Data Protection Officer", "Questions or grievances about personal data can be sent to the Data Protection "
          "Officer at dpo@kestrelbank.example. If the response is unsatisfactory the customer may approach the Data "
          "Protection Board of India."),
         ("8. Security", "Data is encrypted in transit and at rest, access is role-based and logged, and the bank's AI "
          "assistant masks card numbers, Aadhaar numbers, phone numbers and e-mail addresses before processing.")]]),
}

TXT_NAME = "complaint-redressal-policy.txt"
TXT = f"""{BANK.upper()} - CUSTOMER COMPLAINT REDRESSAL POLICY
Version 2.0, effective 1 March 2026

1. How to complain
Customers can register a complaint through the mobile app (Help > Raise a complaint), the 24x7 helpline {HELPLINE},
e-mail to care@kestrelbank.example, or in writing at any branch. Every complaint receives a reference number by SMS.

2. Level 1 - Branch and customer care
Most complaints are resolved within 7 working days. Complaints about failed digital transactions follow the
turnaround times published by the Reserve Bank of India.
\f
3. Level 2 - Principal Nodal Officer
If a complaint is not resolved within 14 days, or the customer is not satisfied with the reply, the customer may
escalate it to the Principal Nodal Officer at pno@kestrelbank.example. The Nodal Officer replies within 10 working days.

4. Level 3 - RBI Ombudsman
If the complaint is not resolved within 30 days of the bank receiving it, or the customer is not satisfied with the
bank's final reply, the customer may approach the RBI Ombudsman under the Reserve Bank - Integrated Ombudsman Scheme
through cms.rbi.org.in.

5. Compensation
Where the bank is at fault, compensation is paid in line with the bank's Customer Compensation Policy.
"""

DEMO_DOCX = "demo-fixed-deposit-rates.docx"
DEMO_PARAS = [
    ("h", f"{BANK} - Fixed Deposit Interest Rates and Rules"),
    ("p", "Effective 1 December 2026, for domestic deposits below Rs. 3 crore."),
    ("h2", "1. Interest rates (per annum)"),
    ("table", [["Tenure", "General public", "Senior citizens"],
               ["7 to 45 days", "3.50%", "4.00%"], ["46 to 179 days", "5.25%", "5.75%"],
               ["180 days to less than 1 year", "6.25%", "6.75%"], ["1 year to less than 2 years", "6.90%", "7.40%"],
               ["444 days (special tenure)", "7.25%", "7.75%"], ["2 years to 5 years", "7.00%", "7.50%"]]),
    ("p", "Senior citizens (60 years and above) receive an additional 0.50% per annum over the general rate on all tenures."),
    ("h2", "2. Rules"),
    ("p", "Minimum deposit: Rs. 5,000. Interest is paid monthly, quarterly or on maturity, as chosen by the customer."),
    ("p", "Premature withdrawal: allowed, with a penalty of 1% below the rate applicable for the period the deposit "
          "actually remained with the bank. No penalty applies to deposits closed within 7 days for a senior citizen's "
          "medical emergency."),
    ("p", "Loan or overdraft against a fixed deposit: up to 90% of the deposit value, at 1% above the deposit rate."),
    ("p", "Tax: TDS is deducted when interest exceeds Rs. 40,000 in a financial year (Rs. 50,000 for senior citizens) "
          "unless Form 15G / 15H is submitted."),
    ("p", "Auto-renewal: unless instructed otherwise, the deposit is renewed on maturity for the same tenure at the "
          "rate applicable on the renewal date."),
]


GENERAL = [
    ("General provisions - definitions", "In this document 'the bank' means {bank}, a fictional bank created for training. "
     "'Customer' means the person in whose name the account, card or loan is held. 'Working day' means a day on which "
     "the bank's branches are open for business, excluding Sundays, the second and fourth Saturdays and public holidays. "
     "Amounts are in Indian rupees (Rs.). Where a charge is stated 'plus GST', goods and services tax at the prevailing "
     "rate is added to the charge."),
    ("General provisions - communication", "The bank communicates with customers by SMS, e-mail, in-app notification "
     "and, where required, by post to the registered address. Customers must keep their mobile number and e-mail "
     "address up to date, because alerts about transactions, charges and changes to terms are sent only to the "
     "registered contact details. The bank will never ask a customer to share a PIN, password, OTP or CVV by phone, "
     "SMS, e-mail or chat."),
    ("General provisions - amendments", "The bank may amend this document. Material changes are published on the "
     "website and in branches and are notified to affected customers at least 30 days before they take effect, except "
     "where a change is required immediately by law or by the regulator. The version in force on the date of a "
     "transaction applies to that transaction."),
    ("General provisions - governing law and grievances", "This document is governed by the laws of India and the "
     "courts of Mumbai have jurisdiction. Complaints are handled under the bank's Customer Complaint Redressal Policy. "
     "Nothing in this document limits a customer's statutory rights. The English version prevails over translations."),
]


def build_pdfs() -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    for fname, (title, subtitle, pages) in CONTENT.items():
        path = os.path.join(OUT, fname)

        def footer(canvas, doc, title=title):
            canvas.saveState()
            canvas.setFont("Helvetica", 8)
            canvas.drawString(2 * cm, 1.2 * cm, f"{BANK} (fictional bank for training) - {title}")
            canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
            canvas.restoreState()

        doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
                                title=title, author=BANK)
        story = [Paragraph(f"{BANK}", styles["Title"]), Paragraph(title, styles["Heading1"]),
                 Paragraph(subtitle, styles["Italic"]), Spacer(1, 12)]
        pages = pages + [[(h, b.format(bank=BANK)) for h, b in GENERAL]]
        for i, page in enumerate(pages):
            for head, body in page:
                story += [Paragraph(head, styles["Heading2"]), Paragraph(body, styles["BodyText"]), Spacer(1, 8)]
            if i < len(pages) - 1:
                story.append(PageBreak())
        doc.build(story, onFirstPage=footer, onLaterPages=footer)
        print("wrote", path)


def build_txt() -> None:
    path = os.path.join(OUT, TXT_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(TXT)
    print("wrote", path)


def build_docx() -> None:
    import docx
    d = docx.Document()
    for kind, val in DEMO_PARAS:
        if kind == "h":
            d.add_heading(val, 0)
        elif kind == "h2":
            d.add_heading(val, 1)
        elif kind == "p":
            d.add_paragraph(val)
        elif kind == "table":
            t = d.add_table(rows=len(val), cols=len(val[0]))
            t.style = "Light Grid Accent 1"
            for r, row in enumerate(val):
                for c, cell in enumerate(row):
                    t.cell(r, c).text = cell
    path = os.path.join(OUT, DEMO_DOCX)
    d.save(path)
    print("wrote", path)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    build_pdfs()
    build_txt()
    build_docx()
