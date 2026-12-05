# Larkhall Close

**Route:** Close (payout review) · **Client:** Larkhall Coffee Roasters Ltd

From the unzipped project folder, run **`python app.py`** (or `python3 app.py`).
Use Python 3.10 or later; no installs or accounts are needed. Open <http://localhost:8000>.
Press Ctrl+C to stop. The app reads the supplied files from `pack/` at startup without
modifying them.

### One-click demo

Once the server is running, [start with Tom’s worked payout](http://localhost:8000/review?id=lar-bank-202607-0009).
Follow the **Next** links at the top of each page:

1. **3 July 2026.** `worked-examples/larkhall/bank/2026-07.csv` row 9 traces to
   38 Stripe charges (£1,920.00), a £45.00 refund and £36.40 fees: £1,838.60, with
   £0.00 difference. Compare Tom's workbook, `W2 Sales!E6` and `W5 Queries!F5`.
2. **16 October 2026.** `clients/larkhall/bank/2026-10.csv` row 30 traces to
   £1,860.00 sales, a £28.00 refund, a £42.00 dispute and £55.30 fees: £1,734.70.
   The dispute itself includes a £20.00 fee.
3. **Outstanding Stripe evidence.** 59 November activity rows (£2,955.02 net)
   are available on 4 December but have no matching payout record in the pack.
   Ask for the next Stripe reconciliation report and corresponding bank export.

To try the review workflow, flag the October deposit with a note or approve it,
then look for the decision on the dashboard or in **Download review CSV**.
Decisions are saved separately in local `review_state.json`. The CSV’s expected
amount is Stripe net; the actual amount is the bank credit. An unknown amount
or difference remains blank, not zero.

**This week’s evidence** imports December emails, new WhatsApp messages, and
transcripts. Exact payout, Stripe transaction or bank IDs link a communication
to a review item. The supplied December messages do not identify any such item,
so the December payout evidence flag stays open. Restart the app to load added files.

### Method

The match requires a dated Stripe payout and an exact same-day GBP net amount with no
evidence warnings. Stripe item IDs connect the payout and activity exports without
double-counting them. Bank credits are in GBP; Stripe timestamps are kept in UTC.
The display links to original CSVs and physical rows (header is row 1). This is a
payout reconciliation review, not a VAT return, journal posting or full quarter close.

Run tests with `python -m unittest -v`.

**Data credit:** Keane & Keith synthetic data, Alfrd — [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The original Python starter has its own MIT license inside `pack/starter/`.
