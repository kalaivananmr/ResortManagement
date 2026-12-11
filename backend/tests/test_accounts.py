"""Accounts (change request of 10 Dec 2026; design: docs/designs/accounts.md).

Income from booking payments (cash basis, India dates), expenses under fixed heads, monthly profit or loss, and the
financial-year summary (1 April - 31 March). Uses dates in April 2021 (financial year 2021-22), which no other test
uses, so the figures are exact."""
from decimal import Decimal

import pytest

from tests.booking_helpers import room_ids
from tests.pay_helpers import fresh, order_id, pay, scalar, sql, start, web_hold

D = Decimal


def d(x) -> Decimal:
    return D(str(x))


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


@pytest.fixture(scope="module")
def paid(client, R):
    """A paid booking whose payment is moved to 1 April 2021, 00:15 India time (31 March 18:45 UTC)."""
    b, token = web_hold(client, fresh(R))
    pay(order_id(start(client, b["reference"], token, "FULL")))
    bid = scalar("SELECT id FROM resort_app.bookings WHERE booking_reference = :r", r=b["reference"])
    sql("UPDATE resort_app.payments SET verified_at = TIMESTAMPTZ '2021-03-31 18:45:00+00' WHERE booking_id = :b", b=bid)
    row = sql("SELECT total_amount, tax_amount, (SELECT sum(amount) FROM resort_app.payments WHERE booking_id = :b "
              "AND status = 'SUCCESS') AS paid FROM resort_app.bookings WHERE id = :b", b=bid).one()
    return {"ref": b["reference"], "paid": row.paid,
            "gst": (row.paid * row.tax_amount / row.total_amount).quantize(D("0.01"))}


def expense(client, h, user="accounts1", **kw):
    body = {"expense_date": "2021-04-05", "category": "EB", "amount": "1500", "payment_mode": "BANK", **kw}
    return client.post("/api/finance/accounts/expenses", json=body, headers=h[user])


def test_only_accounts_and_administrator(client, h):
    assert client.get("/api/finance/accounts/month?month=2021-04", headers=h["reservations1"]).status_code == 403
    assert client.get("/api/finance/accounts/month?month=2021-04", headers=h["frontdesk1"]).status_code == 403
    assert expense(client, h, "reservations1").status_code == 403
    assert client.get("/api/finance/accounts/year?fy=2021", headers=h["accounts1"]).status_code == 200
    assert client.get("/api/finance/accounts/year?fy=2021", headers=h["admin1"]).status_code == 200
    menus = {m["code"] for m in client.get("/api/me", headers=h["accounts1"]).json()["menus"]}
    assert "accounts" in menus
    assert "accounts" not in {m["code"] for m in client.get("/api/me", headers=h["reservations1"]).json()["menus"]}


def test_expense_rules(client, h):
    assert expense(client, h, expense_date="2099-01-01").status_code == 422           # not in the future
    assert expense(client, h, category="OTHER").status_code == 422                     # Other needs a note
    assert expense(client, h, category="ASSET", amount="50000").status_code == 422     # so does an asset
    assert expense(client, h, category="RENT").status_code == 422                      # fixed heads only
    assert expense(client, h, amount="0").status_code == 422


def test_month_income_expenses_and_profit(client, h, paid):
    ids = [expense(client, h, category="EB", amount="1500", paid_to="TNEB").json()["id"],
           expense(client, h, category="SALARY", amount="20000", expense_date="2021-04-30", payment_mode="BANK").json()["id"],
           expense(client, h, category="GROCERY", amount="6000", payment_mode="CASH", paid_to="Ravi Stores").json()["id"]]
    r = expense(client, h, category="MAINTENANCE", amount="6000", payment_mode="CASH", paid_to="ravi stores")
    assert r.status_code == 201 and "40A(3)" in r.json()["warning"]                    # ₹12,000 cash to one payee
    ids.append(r.json()["id"])
    asset = expense(client, h, category="ASSET", amount="50000", note="Split AC for the hall", expense_date="2021-04-10")
    assert asset.status_code == 201 and asset.json()["warning"] is None

    m = client.get("/api/finance/accounts/month?month=2021-04", headers=h["accounts1"]).json()
    assert m["financial_year"] == "2021-22"
    inc = m["income"]
    assert d(inc["received"]) == paid["paid"]           # 1 April 00:15 India time is April, not March
    assert d(inc["gst"]) == paid["gst"] and d(inc["refunds"]) == 0
    assert d(inc["turnover"]) == paid["paid"] - paid["gst"]
    assert d(m["expenses"]["EB"]) == 1500 and d(m["expenses"]["SALARY"]) == 20000
    assert d(m["total_expenses"]) == 33500                                             # the asset is not an expense
    assert d(m["assets"]) == 50000
    assert d(m["profit"]) == d(inc["turnover"]) - 33500
    flagged = {e["id"] for e in m["entries"] if e["cash_limit_exceeded"]}
    assert flagged == {ids[2], ids[3]}

    # A mistake is voided (never edited or deleted) and no longer counts; it is in the audit log.
    v = client.post(f"/api/finance/accounts/expenses/{ids[0]}/void", json={"reason": "Wrong month"}, headers=h["admin1"])
    assert v.status_code == 200 and v.json()["voided_at"]
    assert client.post(f"/api/finance/accounts/expenses/{ids[0]}/void", json={"reason": "again"},
                       headers=h["admin1"]).status_code == 409
    m = client.get("/api/finance/accounts/month?month=2021-04", headers=h["accounts1"]).json()
    assert d(m["expenses"]["EB"]) == 0 and d(m["total_expenses"]) == 32000
    assert sql("SELECT count(*) FROM resort_app.audit_logs WHERE entity_name = 'expenses' AND entity_id = :i "
               "AND action IN ('CREATE', 'VOID')", i=str(ids[0])).scalar() == 2


def test_financial_year_summary_and_csv(client, h, paid):
    y = client.get("/api/finance/accounts/year?fy=2021", headers=h["admin1"]).json()
    assert y["financial_year"] == "2021-22" and y["start"] == "2021-04-01" and y["end"] == "2022-03-31"
    assert [m["month"] for m in y["months"]] == [f"2021-{m:02d}" for m in range(4, 13)] + ["2022-01", "2022-02", "2022-03"]
    april = y["months"][0]
    assert d(y["total"]["income"]["turnover"]) == d(april["income"]["turnover"]) == paid["paid"] - paid["gst"]
    assert d(y["total"]["total_expenses"]) == d(april["total_expenses"])
    assert d(y["total"]["profit"]) == d(april["profit"])
    # The payment at 00:15 on 1 April India time is not in the previous financial year.
    prev = client.get("/api/finance/accounts/year?fy=2020", headers=h["admin1"]).json()
    assert d(prev["months"][-1]["income"]["received"]) == 0

    csv = client.get("/api/finance/accounts/year?fy=2021&format=csv", headers=h["accounts1"])
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    lines = csv.text.splitlines()
    assert "financial year 2021-22" in lines[0] and "Net profit / loss" in lines[1]
    assert lines[2].startswith("2021-04,") and lines[14].startswith("Total,")


# ---------------------------------------------------------------- 11 Dec 2026: heads set by the administrator,
# other income. Uses April 2019 (financial year 2019-20), which no other test uses.

def heads(client, h, kind):
    return {c["label"]: c for c in client.get("/api/admin/configuration/account-categories",
                                              headers=h["admin1"]).json()[kind.lower()]}


def test_administrator_adds_and_removes_heads(client, h):
    assert client.get("/api/admin/configuration/account-categories", headers=h["accounts1"]).status_code == 403
    add = lambda **b: client.post("/api/admin/configuration/account-categories", json=b, headers=h["admin1"])
    exp = heads(client, h, "EXPENSE")
    assert {"Electricity (EB)", "Salary", "Asset purchase"} <= set(exp) and exp["Asset purchase"]["in_profit"] is False
    assert "Other income" in heads(client, h, "INCOME")
    r = add(kind="EXPENSE", label="Garden & pool")
    assert r.status_code == 201 and r.json()["code"] == "GARDEN_POOL" and r.json()["is_active"]
    assert add(kind="EXPENSE", label="garden & pool").status_code == 409          # no duplicates
    hall = add(kind="INCOME", label="Hall rent").json()
    assert add(kind="INCOME", label="Firewood sold", needs_note=True).status_code == 201

    # used head: removed from the lists, kept for its entries; unused head: deleted
    e = client.post("/api/finance/accounts/expenses", headers=h["accounts1"], json={
        "expense_date": "2019-04-03", "category": "GARDEN_POOL", "amount": "2500", "payment_mode": "UPI"})
    assert e.status_code == 201 and e.json()["category_label"] == "Garden & pool"
    d1 = client.delete(f"/api/admin/configuration/account-categories/{r.json()['id']}", headers=h["admin1"])
    assert d1.status_code == 200 and d1.json()["kept_for_entries"] == 1
    assert heads(client, h, "EXPENSE")["Garden & pool"]["is_active"] is False
    again = client.post("/api/finance/accounts/expenses", headers=h["accounts1"], json={
        "expense_date": "2019-04-04", "category": "GARDEN_POOL", "amount": "100", "payment_mode": "UPI"})
    assert again.status_code == 422                                               # no new entries under it
    m = client.get("/api/finance/accounts/month?month=2019-04", headers=h["accounts1"]).json()
    assert m["categories"]["GARDEN_POOL"] == "Garden & pool (removed)" and d(m["expenses"]["GARDEN_POOL"]) == 2500
    assert "GARDEN_POOL" not in {c["code"] for c in m["expense_heads"]}
    firewood = heads(client, h, "INCOME")["Firewood sold"]
    d2 = client.delete(f"/api/admin/configuration/account-categories/{firewood['id']}", headers=h["admin1"])
    assert d2.status_code == 200 and d2.json()["kept_for_entries"] == 0 and "Firewood sold" not in heads(client, h, "INCOME")
    # adding a removed head again brings it back with its entries
    back = add(kind="EXPENSE", label="Garden & Pool")
    assert back.status_code == 201 and back.json()["id"] == r.json()["id"] and back.json()["used"] == 1
    assert hall["code"] == "HALL_RENT"


def test_other_income_counts_in_profit(client, h):
    inc = lambda **b: client.post("/api/finance/accounts/incomes", headers=h["accounts1"], json={
        "income_date": "2019-04-10", "category": "HALL_RENT", "amount": "6000", "payment_mode": "CASH", **b})
    assert client.post("/api/finance/accounts/incomes", headers=h["reservations1"], json={}).status_code == 403
    assert inc(category="NOPE").status_code == 422
    assert inc(category="OTHER").status_code == 422                               # "Other income" needs a note
    assert inc(income_date="2099-01-01").status_code == 422
    r = inc(received_from="Wedding party (test)")
    assert r.status_code == 201 and r.json()["category_label"] == "Hall rent"
    m = client.get("/api/finance/accounts/month?month=2019-04", headers=h["accounts1"]).json()
    assert d(m["other_income"]["HALL_RENT"]) == 6000 and d(m["income"]["other_income"]) == 6000
    assert d(m["income"]["total_income"]) == d(m["income"]["turnover"]) + 6000
    assert d(m["profit"]) == d(m["income"]["total_income"]) - d(m["total_expenses"])
    assert m["incomes"][0]["received_from"] == "Wedding party (test)"
    y = client.get("/api/finance/accounts/year?fy=2019", headers=h["accounts1"]).json()
    assert d(y["total"]["other_income"]["HALL_RENT"]) == 6000 and d(y["total"]["income"]["total_income"]) >= 6000
    lines = client.get("/api/finance/accounts/year?fy=2019&format=csv", headers=h["accounts1"]).text.splitlines()
    assert "Hall rent" in lines[1] and "Total income" in lines[1] and "Asset purchase (not in profit)" in lines[1]
    v = client.post(f"/api/finance/accounts/incomes/{r.json()['id']}/void", json={"reason": "test"}, headers=h["admin1"])
    assert v.status_code == 200 and v.json()["voided_at"]
    m = client.get("/api/finance/accounts/month?month=2019-04", headers=h["accounts1"]).json()
    assert d(m["income"]["other_income"]) == 0
