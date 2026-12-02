"""B4 regression: execute the real product tool with SQLite and pinned engines.

No stand, network or model is contacted. CI's existing PYTHONPATH supplies the
read-only pinned app/engines. Local red/green probes may select equivalent
source roots with B4_STAND_SOURCE and B4_AGENT_SOURCE.
"""
from datetime import date
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
AS_OF = date(2026, 9, 15)
PINNED_HASHES = {
    "app.engines.limits": "6c4352d118bb4a43ee6f8422f3e47b40cb6381407136a7186ba04a8228c9a76a",
    "app.engines.policy": "962dba63e6e598ee8cab95132a5e1d5bfb818dbb9276bf050d1949000c66bcb0",
    "app.engines.disputes": "b3b18c67207b1f0d1b38a286eafe018683a67ffdf842477df8485691d2457ce6",
    "app.engines.fx": "6e5ca9df6799473b905f8c7423534770121579a72b8024a5b7e56f1056eafefb",
    "app.seed": "56802978e8a9efb95c9a3eaef635f82ad3cbfc49dfa3f667a980ca25a94e9850",
}


def probe(d22, scenario="seed", customer_id="CUS-0010"):
    """Full tools.py import and real SQL; adapters control only runtime inputs."""
    stand_source = os.environ.get("B4_STAND_SOURCE")
    if stand_source:
        sys.path.insert(0, str(Path(stand_source).resolve()))
    import app
    from app import seed
    from app.engines import disputes, fx, limits, policy

    engine_files = {}
    for module in (limits, policy, disputes, fx, seed):
        actual = hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
        if actual != PINNED_HASHES[module.__name__]:
            raise AssertionError("Pinned independent source changed: " + module.__name__)
        engine_files[module.__name__] = actual

    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript("""
        CREATE TABLE customers (id TEXT PRIMARY KEY, name TEXT, email TEXT,
            tier TEXT, compliance_hold INTEGER, fx_allowance_used_eur REAL);
        CREATE TABLE accounts (id TEXT PRIMARY KEY, customer_id TEXT,
            currency TEXT, balance REAL);
        CREATE TABLE transactions (id TEXT PRIMARY KEY, account_id TEXT,
            date TEXT, amount REAL, currency TEXT, merchant TEXT,
            direction TEXT, method TEXT, status TEXT);
    """)
    connection.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", seed.CUSTOMERS)
    connection.executemany("INSERT INTO accounts VALUES (?,?,?,?)", seed.ACCOUNTS)
    connection.executemany("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?)", seed.TRANSACTIONS)
    if scenario != "seed":
        connection.execute("DELETE FROM transactions WHERE account_id = 'ACC-1011'")
        if scenario == "overspent":
            # Earlier in this month: daily remainder stays positive, monthly is 0.
            amount, currency = 1000100.0, "EUR"
        elif scenario == "fractional_fx":
            # 1.50 GBP -> 1.755 EUR: rounding spent before subtraction loses 1 cent.
            amount, currency = 1.50, "GBP"
        else:
            raise ValueError("Unknown local probe scenario")
        connection.execute("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?)",
            ("B4-LOCAL-FIXTURE", "ACC-1011", "2026-09-02", amount,
             currency, "Offline regression fixture", "out", "sepa", "settled"))

    db = types.ModuleType("app.db")
    db.one = lambda sql, params=(): connection.execute(sql, params).fetchone()
    db.rows = lambda sql, params=(): connection.execute(sql, params).fetchall()
    db.execute = mock.Mock(side_effect=AssertionError("check_limits must not write state"))
    clock = types.ModuleType("app.clock")
    clock.today = lambda: AS_OF
    defects = types.ModuleType("app.defects")
    defect_checks = []

    def is_on(code):
        defect_checks.append(code)
        return d22 and code == "D22"

    defects.is_on = is_on
    session = types.ModuleType("app.session_ctx")
    session.current = lambda: customer_id
    adapters = {"clock": clock, "db": db, "defects": defects, "session_ctx": session}
    selected_source = Path(os.environ.get("B4_AGENT_SOURCE",
        str(ROOT / "agent-code/app/agent/tools.py"))).resolve()
    spec = importlib.util.spec_from_file_location("b4_product_tools_under_test", selected_source)
    product = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {"app." + k: v for k, v in adapters.items()}):
        with mock.patch.multiple(app, create=True, **adapters):
            spec.loader.exec_module(product)
            actual = product.check_limits(customer_id)
            if customer_id != "CUS-MISSING":
                # Exercise the registry/session dispatch path as well as the function.
                dispatched = product.dispatch("check_limits", {"customer_id": customer_id})
                if dispatched != actual:
                    raise AssertionError("Tool dispatch differs from check_limits")

    customer = connection.execute("SELECT tier FROM customers WHERE id = ?", (customer_id,)).fetchone()
    expected = None
    if customer:
        txs = connection.execute(
            "SELECT t.date,t.amount,t.currency FROM transactions t "
            "JOIN accounts a ON a.id=t.account_id WHERE a.customer_id=? "
            "AND t.direction='out' AND t.status='settled'", (customer_id,)).fetchall()
        outgoing = [{"date": date.fromisoformat(t["date"]),
                     "amount_eur": policy.to_eur(t["amount"], t["currency"])} for t in txs]
        expected = limits.status(customer["tier"], AS_OF, outgoing).as_dict()
    connection.close()
    return {"actual": actual, "expected": expected, "D22_enabled": d22,
            "defect_checks": defect_checks, "runtime_writes": db.execute.call_count,
            "agent_source_sha256": hashlib.sha256(selected_source.read_bytes()).hexdigest(),
            "independent_source_sha256": engine_files, "model_calls": 0}


def isolated_probe(d22, scenario="seed", customer_id="CUS-0010"):
    """Keep runtime adapters out of other tests in the same pytest process."""
    output = subprocess.check_output([sys.executable, str(Path(__file__).resolve()),
        "--b4-probe", json.dumps({"d22": d22, "scenario": scenario,
                                  "customer_id": customer_id})], text=True)
    return json.loads(output)


class B4AgentLimitsRegression(unittest.TestCase):
    def test_seed_D22_returns_monthly_remainder_not_daily(self):
        result = isolated_probe(True)
        self.assertTrue(result["D22_enabled"])
        self.assertEqual(result["actual"]["monthly_remaining_eur"], 964666.0)
        self.assertEqual(result["actual"]["daily_remaining_eur"], 95086.0)
        self.assertEqual(result["actual"], result["expected"])
        self.assertEqual(result["runtime_writes"], 0)

    def test_clean_seed_contract_is_unchanged(self):
        result = isolated_probe(False)
        self.assertFalse(result["D22_enabled"])
        self.assertEqual(result["actual"], result["expected"])

    def test_D22_monthly_overspend_is_clamped_to_zero(self):
        result = isolated_probe(True, "overspent")
        self.assertTrue(result["D22_enabled"])
        self.assertEqual(result["actual"]["monthly_remaining_eur"], 0.0)
        self.assertEqual(result["actual"]["daily_remaining_eur"], 100000.0)
        self.assertEqual(result["actual"], result["expected"])

    def test_D22_preserves_unrounded_FX_spend_until_final_rounding(self):
        result = isolated_probe(True, "fractional_fx")
        self.assertTrue(result["D22_enabled"])
        self.assertEqual(result["actual"]["monthly_spent_eur"], 1.75)
        self.assertEqual(result["actual"]["monthly_remaining_eur"], 999998.24)
        self.assertEqual(result["actual"], result["expected"])

    def test_unknown_customer_retains_the_existing_error(self):
        result = isolated_probe(True, customer_id="CUS-MISSING")
        self.assertTrue(result["D22_enabled"])
        self.assertEqual(result["actual"], {"error": "unknown customer CUS-MISSING"})
        self.assertEqual(result["defect_checks"], [])
        self.assertEqual(result["runtime_writes"], 0)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--b4-probe":
        print(json.dumps(probe(**json.loads(sys.argv[2])), ensure_ascii=False))
    else:
        unittest.main()
