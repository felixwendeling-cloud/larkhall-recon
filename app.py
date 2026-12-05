import argparse
import csv
from hmac import compare_digest
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlencode, urlsplit

from export_review import export_csv
from incoming import load_incoming, related_messages, review_ids
from reconcile import OPEN_BANK_ID, TOM_FILE, WORKED_BANK_ID, load, read_rows
from review_state import Decision, ReviewStore


ROOT = Path(__file__).resolve().parent
PACK = ROOT / "pack"


def h(value):
    return escape(str(value))


def money(value, currency="GBP"):
    if value is None:
        return "Not available"
    symbol = "£" if currency == "GBP" else currency + " "
    return f"{'−' if value < 0 else ''}{symbol}{abs(value):,.2f}"


def source(ref):
    url = "/source?" + urlencode({"file": ref.file}) + f"#row-{ref.row}"
    return f'<a href="{h(url)}">{h(ref.file)} · row {ref.row}</a>'


def text_source(ref):
    url = "/message-source?" + urlencode({"file": ref.file}) + f"#line-{ref.row}"
    return f'<a href="{h(url)}">{h(ref.file)} · line {ref.row}</a>'


def page(title, content):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h(title)} · Larkhall Close</title><link rel="stylesheet" href="/style.css"></head>
<body><header><div class="wrap"><a class="brand" href="/">Keane &amp; Keith <span> / Close</span></a>
<span class="header-label">FIONA’S REVIEW DESK</span></div></header><main class="wrap">{content}</main>
<footer class="wrap">Keane &amp; Keith synthetic data, Alfrd ·
<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · Draft review, not a filing</footer></body></html>"""


def badge(status):
    return f'<span class="badge{" warn" if status != "Reconciled" else ""}">{h(status)}</span>'


def breakdown(review):
    if not review.items:
        return f'<p>Unverified bank credit: <strong>{money(review.bank.credit)}</strong>. No supported difference can be calculated.</p>'
    if not review.currency:
        return "<p>Mixed currency. Inspect the rows below rather than summing across currencies.</p>"
    currency = review.currency
    cells = (
        ("Sales", money(review.gross("charge"), currency)),
        ("Refunds", money(review.gross("refund"), currency)),
        ("Disputes", money(review.gross("dispute"), currency)),
        ("Fees deducted", money(-review.fees, currency)),
        ("Stripe net", money(review.net, currency)),
        ("Bank credit", money(review.bank.credit)),
        ("Difference (bank − Stripe)", money(review.difference)),
    )
    return '<dl class="numbers">' + "".join(f"<div><dt>{name}</dt><dd>{amount}</dd></div>" for name, amount in cells) + "</dl>"


def item_table(items, ledger, activity=False):
    rows = []
    for i in items:
        refs = source(i.ref)
        if not activity:
            refs += "".join("<br>Activity: " + source(a.ref) for a in ledger.activity[i.id])
        rows.append(f"""<tr><td>{h(i.created)}</td><td>{h(i.available.date())}</td>
<td><strong>{h(i.category.title())}</strong><br>{h(i.description)}<br><code>{h(i.id)}</code></td>
<td class="amount">{money(i.gross, h(i.currency))}</td><td class="amount">{money(i.fee, h(i.currency))}</td>
<td class="amount">{money(i.net, h(i.currency))}</td><td class="ref">{refs}</td></tr>""")
    return ("""<div class="table"><table><thead><tr><th>Created (UTC)</th><th>Available (UTC)</th>
<th>Stripe item</th><th>Gross</th><th>Fee</th><th>Net</th><th>Source evidence</th></tr></thead><tbody>"""
            + "".join(rows) + "</tbody></table></div>")


def tom_card(review):
    result = ("Matches Tom’s worked example" if review.tom_agrees
              else "Does not match Tom’s worked example")
    return f"""<aside class="callout"><strong>{result}</strong>
<p>Tom recorded 38 charges (£1,920.00), a £45.00 refund and £36.40 in fees, giving £1,838.60.</p>
<p><a href="/working-paper">Tom’s workbook</a> · <code>{h(TOM_FILE)}</code> ·
<code>W2 Sales!E6</code> and <code>W5 Queries!F5</code></p></aside>"""


def reviewer_form(bank_id, decision, token, error=""):
    current = decision.status.title() or "Not reviewed"
    notice = f'<p class="badge warn" role="alert">{h(error)}</p>' if error else ""
    return f"""<section class="panel" id="decision"><h2>Reviewer decision</h2>
<p><strong>{current}</strong> · Decisions are saved on this device, separately from the calculated match.</p>{notice}
<form action="/decision" method="post">
<input type="hidden" name="id" value="{h(bank_id)}"><input type="hidden" name="token" value="{h(token)}">
<label for="note">Reviewer note <span class="muted">(required to flag)</span></label>
<div class="decision-controls"><textarea id="note" name="note" rows="2" maxlength="1000">{h(decision.note)}</textarea>
<div class="actions"><button class="button" name="status" value="approved">Approve</button>
<button class="button secondary" name="status" value="flagged">Flag for review</button></div></div></form></section>"""


def review_page(review, ledger, decision, token, messages, error=""):
    bank = review.bank
    issues = ('<aside class="callout alert"><strong>Needs a reviewer</strong><ul>'
              + "".join(f"<li>{h(issue)}</li>" for issue in review.issues) + "</ul></aside>"
              if review.issues else "")
    tom = tom_card(review) if bank.id == WORKED_BANK_ID else ""
    related = related_messages(messages, review_ids(review))
    evidence = ("<ul>" + "".join(f"<li>{h(m.title)} · {text_source(m.ref)}</li>" for m in related) + "</ul>"
                if related else "<p>No new communication identifies this deposit or its Stripe records.</p>")
    payout = h(review.items[0].payout) if review.items else "No unique payout selected"
    alternatives = "".join(
        f"<details><summary>Other same-date evidence: <code>{h(ident)}</code></summary>"
        f"{item_table(items, ledger)}</details>" for ident, items in review.candidates
        if not review.items or ident != review.items[0].payout
    )
    items = ""
    if review.items:
        first, last = min(i.created for i in review.items), max(i.created for i in review.items)
        items = f"""<h2>Stripe evidence <span class="muted">· {len(review.items)} rows</span></h2>
<p>Activity from {first.date()} to {last.date()} (UTC). Stripe’s fee column is deducted from gross.
The activity export is supporting evidence and is not added to the payout total.</p>{item_table(review.items, ledger)}"""
    next_step = {
        WORKED_BANK_ID: f'<a href="/review?id={OPEN_BANK_ID}">Next: open-quarter payout →</a>',
        OPEN_BANK_ID: '<a href="/pending">Next: outstanding Stripe evidence →</a>',
    }.get(bank.id, "")
    return page(f"Deposit {bank.day}", f"""<nav class="review-nav"><a href="/">← All payouts</a>{next_step}</nav>
<div class="eyebrow">THAMESIDE BANK → STRIPE</div>
<h1>Deposit on {bank.day:%d %B %Y}</h1>{badge(review.status)}
<div class="panel"><p><strong>Bank credit:</strong> {h(bank.description)} · <code>{h(bank.id)}</code><br>{source(bank.ref)}</p>
<p><strong>Stripe payout:</strong> <code>{payout}</code></p>{breakdown(review)}</div>
{issues}{tom}{reviewer_form(bank.id, decision, token, error)}
<details class="panel"><summary>This week’s communications · {len(related)} linked</summary>{evidence}
<p><a href="/this-week">See all imported communications</a>. Messages never change the calculated amounts.</p></details>
{items}{alternatives}""")


def dashboard(ledger, decisions, messages):
    groups = []
    for period, label in (("clients", "Open quarter · Sep–Nov 2026"), ("worked-examples", "Worked quarter · Jun–Aug 2026")):
        rows = []
        for review in sorted(ledger.reviews.values(), key=lambda r: r.bank.day, reverse=True):
            b = review.bank
            if not b.ref.file.startswith(period + "/"):
                continue
            payout = h(review.items[0].payout) if review.items else "—"
            decision = decisions.get(b.id, Decision())
            rows.append(f"""<tr><td><a href="/review?id={h(b.id)}">{b.day:%d %b %Y}</a>
<br><code>{h(b.id)}</code></td><td>{money(b.credit)}</td><td><code>{payout}</code></td>
<td>{money(review.difference) if review.difference is not None else "—"}</td>
<td>{badge(review.status)}</td><td><a href="/review?id={h(b.id)}#decision">{h(decision.status.title() or 'Not reviewed')}</a>
{'<br><span class="review-note">'+h(decision.note)+'</span>' if decision.note else ''}</td>
<td class="ref">{source(b.ref)}</td></tr>""")
        groups.append(f"""<h2>{label}</h2><div class="table"><table><thead><tr><th>Bank date / ID</th>
<th>Bank credit</th><th>Stripe payout</th><th>Difference</th><th>Match status</th><th>Reviewer</th><th>Bank source</th></tr>
</thead><tbody>{''.join(rows)}</tbody></table></div>""")
    warnings = "".join("<li>" + h(warning) + "</li>" for warning in ledger.errors)
    warnings = f'<aside class="callout alert"><strong>Input warnings</strong><ul>{warnings}</ul></aside>' if warnings else ""
    matched = sum(r.status == "Reconciled" for r in ledger.reviews.values())
    return page("Payout reconciliation", f"""<div class="eyebrow">LARKHALL COFFEE ROASTERS LTD · 2026</div>
<h1>Stripe payout reconciliation</h1><p class="intro">Trace a Thameside bank deposit back to its individual Stripe sales, refunds and fees. Open a date to see exactly which rows explain the credit.</p>
<p class="actions"><a class="button" href="/review?id={WORKED_BANK_ID}">1 · Check Tom’s 3 July example</a>
<a class="button secondary" href="/review?id={OPEN_BANK_ID}">2 · Review the 16 October deposit</a>
<a class="button secondary" href="/this-week">This week’s evidence ({len(messages)})</a>
<a class="button secondary" href="/export.csv">Download review CSV</a></p>
<dl class="numbers"><div><dt>Bank deposits</dt><dd>{len(ledger.reviews)}</dd></div>
<div><dt>Reconciled</dt><dd>{matched}</dd></div><div><dt>Deposits needing review</dt><dd>{len(ledger.reviews)-matched}</dd></div>
<div><dt>Stripe activity without a payout</dt><dd><a href="/pending">{len(ledger.pending)} rows</a></dd></div>
<div><dt>Payouts without a same-date bank credit</dt><dd><a href="/pending#orphans">{len(ledger.orphans)}</a></dd></div></dl>
<details class="panel method"><summary>How it works</summary><ol>
<li><strong>Start with the bank.</strong> Read positive Thameside Stripe credits in GBP. The bank ID
points to a physical CSV row (Windows-1252); Stripe reports use UTF-8 and UTC timestamps.</li>
<li><strong>Match the payout.</strong> Group Stripe items by payout ID, compare effective date
and net in GBP, and check each row’s gross minus fee against net. Refunds and disputes keep
their negative gross. The difference is bank credit minus Stripe net.</li>
<li><strong>Check the evidence.</strong> Compare payout rows with the activity export by transaction ID,
without counting them twice. Leave missing records, duplicate IDs, disagreements, unexpected dates
or currencies for review. Human decisions and communications do not change the calculated match.</li>
</ol><p>See <a href="https://docs.stripe.com/reports/payout-reconciliation">Stripe’s payout reconciliation guide</a>
and the data pack’s <code>DATA_MAP.md</code> and <code>DATA_DICTIONARY.md</code>.</p></details>
{warnings}{''.join(groups)}""")


def pending_page(ledger, messages):
    groups = {}
    for i in ledger.pending:
        groups.setdefault((i.available.date(), i.currency), []).append(i)
    sections = "".join(
        f"""<h2>Available {day} (UTC) · {len(items)} rows · {money(sum(i.net for i in items), h(currency))} net</h2>
{item_table(items, ledger, activity=True)}"""
        for (day, currency), items in groups.items()
    )
    orphans = []
    for ident, items in ledger.orphans.items():
        context = related_messages(messages, {ident, *(i.id for i in items)})
        links = "".join(f"<li>{text_source(m.ref)}</li>" for m in context)
        orphans.append(f"<details><summary><code>{h(ident)}</code></summary>"
                       f"<p>This week’s communications: {len(context)} linked.</p><ul>{links}</ul>"
                       f"{item_table(items, ledger)}</details>")
    linked = related_messages(messages, {i.id for i in ledger.pending})
    new = ("<ul>" + "".join(f"<li>{h(m.title)} · {text_source(m.ref)}</li>" for m in linked) + "</ul>"
           if linked else "<p>None of this week’s communications identifies a pending Stripe item.</p>")
    return page("Outstanding evidence", f"""<p><a href="/">← All payouts</a></p>
<div class="eyebrow">REVIEW QUEUE</div><h1>Outstanding Stripe evidence</h1>
<p>These activity rows have no payout transaction in the supplied payout exports. An availability date is not a bank settlement date; obtain the next Stripe payout report and bank export before closing these items.</p>
<aside class="callout"><strong>This week’s evidence</strong>{new}
<a href="/this-week">Review imported communications</a>. The missing payout report and bank export are still required.</aside>
{sections or '<p>No unlinked activity rows found.</p>'}
<h2 id="orphans">Payouts without a same-date bank credit</h2>
{''.join(orphans) or '<p>No unmatched payout dates found.</p>'}""")


def incoming_page(ledger, messages, errors):
    blocks = []
    reviews = [(review, review_ids(review)) for review in ledger.reviews.values()]
    pending = {i.id for i in ledger.pending}
    orphans = {*ledger.orphans} | {i.id for items in ledger.orphans.values() for i in items}
    for m in messages:
        identifiers = m.identifiers
        targets = [
            f'<a href="/review?id={h(r.bank.id)}">{r.bank.day:%d %b %Y}</a>'
            for r, ids in reviews if identifiers & ids
        ]
        if identifiers & pending:
            targets.append('<a href="/pending">Activity without a payout</a>')
        if identifiers & orphans:
            targets.append('<a href="/pending#orphans">Payout without a same-date bank credit</a>')
        impact = ("Context for " + ", ".join(targets) + "; no automatic clearing."
                  if targets else "No payout or Stripe flag changed. " + h(m.scope))
        summary = " ".join(m.text.split())
        excerpt = summary[:260] + ("…" if len(summary) > 260 else "")
        blocks.append(f"""<article class="panel"><div class="muted">{m.day:%d %b %Y} · {h(m.channel)}</div>
<h2>{h(m.title)}</h2><p>{h(excerpt)}</p><p><strong>Impact:</strong> {impact}</p>
<p><code>{h(m.id)}</code><br>{text_source(m.ref)}</p></article>""")
    warnings = "".join(f'<p class="callout alert">{h(error)}</p>' for error in errors)
    return page("This week’s evidence", f"""<p><a href="/">← All payouts</a></p>
<div class="eyebrow">LARKHALL · DECEMBER INTAKE</div><h1>This week’s evidence</h1>
<p>Email, WhatsApp additions and voice-note transcripts from the pack. The WhatsApp export repeats
earlier history, so only messages from 1 December onward are included. An exact bank, payout or
Stripe transaction ID links a message to an item; a message cannot replace the Stripe and bank records.</p>
<p><a href="/pending">See outstanding Stripe evidence</a></p>{warnings}{''.join(blocks) or '<p>No messages found.</p>'}""")


def message_source_page(filename):
    lines = (PACK / filename).read_text(encoding="utf-8-sig").splitlines()
    rows = "".join(f'<tr id="line-{n}"><th scope="row">{n}</th><td>{h(line)}</td></tr>'
                   for n, line in enumerate(lines, 1))
    return page("Message source", f"""<p><a href="/this-week">← This week’s evidence</a></p>
<h1>Original communication</h1><p><code>{h(filename)}</code></p>
<div class="table"><table><thead><tr><th>Line</th><th>Original text</th></tr></thead><tbody>{rows}</tbody></table></div>""")


def evidence_page(filename, encoding):
    headers = None
    body = []
    try:
        for ref, row in read_rows(PACK, PACK / filename, encoding):
            headers = headers or "".join(f"<th>{h(k)}</th>" for k in row)
            values = "".join(f"<td>{h(v)}</td>" for v in row.values())
            body.append(f'<tr id="row-{ref.row}"><th scope="row">{ref.row}</th>{values}</tr>')
    except (OSError, UnicodeError, csv.Error) as exc:
        body.append(f'<tr><td>Read failed: {h(exc)}</td></tr>')
    raw = "/raw?" + urlencode({"file": filename})
    return page("Source evidence", f"""<p><a href="/">← All payouts</a></p>
<h1>Original CSV evidence</h1><p><code>{h(filename)}</code> · {h(encoding)}</p>
<p><a href="{h(raw)}">Download unchanged CSV</a>. Row numbers include the header as row 1.</p>
<div class="table"><table><thead><tr><th>Row</th>{headers or ''}</tr></thead><tbody>{''.join(body)}</tbody></table></div>""")


def handler_for(ledger, store, messages, incoming_errors):
    token = token_urlsafe(32)
    message_files = {m.ref.file for m in messages}

    class Handler(BaseHTTPRequestHandler):
        def respond(self, body, content_type="text/html; charset=utf-8", attachment=None, status=200):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if attachment:
                self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/decision":
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16000:
                    raise ValueError
                fields = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True, max_num_fields=8)
                submitted = fields.get("token", [""])[0]
            except ValueError:
                self.send_error(400)
                return
            if not compare_digest(token.encode(), submitted.encode()):
                self.send_error(403)
                return
            ident = fields.get("id", [""])[0]
            review = ledger.reviews.get(ident)
            if not review:
                self.send_error(404)
                return
            status, note = (fields.get(name, [""])[0] for name in ("status", "note"))
            try:
                store.save(ident, status, note)
            except ValueError as exc:
                decision = store.snapshot().get(ident, Decision())
                self.respond(review_page(review, ledger, decision, token, messages, str(exc)), status=400)
                return
            self.send_response(303)
            self.send_header("Location", "/review?" + urlencode({"id": ident}) + "#decision")
            self.end_headers()

        def do_GET(self):
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            if url.path == "/":
                self.respond(dashboard(ledger, store.snapshot(), messages))
            elif url.path == "/review" and (review := ledger.reviews.get(query.get("id", [""])[0])):
                self.respond(review_page(review, ledger, store.snapshot().get(review.bank.id, Decision()), token, messages))
            elif url.path == "/pending":
                self.respond(pending_page(ledger, messages))
            elif url.path == "/this-week":
                self.respond(incoming_page(ledger, messages, incoming_errors))
            elif url.path == "/export.csv":
                self.respond(export_csv(ledger, store.snapshot(), messages), "text/csv; charset=utf-8",
                             "larkhall-payout-review.csv")
            elif url.path == "/message-source" and (filename := query.get("file", [""])[0]) in message_files:
                self.respond(message_source_page(filename))
            elif url.path == "/style.css":
                self.respond((ROOT / "style.css").read_bytes(), "text/css; charset=utf-8")
            elif url.path in {"/source", "/raw", "/working-paper"}:
                filename = TOM_FILE if url.path == "/working-paper" else query.get("file", [""])[0]
                if url.path == "/working-paper" or filename in ledger.sources:
                    path = PACK / filename
                    if url.path == "/source":
                        self.respond(evidence_page(filename, ledger.sources[filename]))
                    elif path.is_file():
                        self.respond(path.read_bytes(), "application/octet-stream", path.name)
                    else:
                        self.send_error(404)
                else:
                    self.send_error(404)
            else:
                self.send_error(404)

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Review Larkhall's Stripe payouts.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    ledger = load(PACK)
    store = ReviewStore(ROOT / "review_state.json")
    messages, incoming_errors = load_incoming(PACK)
    with ThreadingHTTPServer((args.host, args.port), handler_for(ledger, store, messages, incoming_errors)) as server:
        print(f"Larkhall Close: http://{args.host}:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
