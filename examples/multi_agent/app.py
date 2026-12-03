"""A deterministic multi-agent support desk: no model, no API key, no network.

Rule-based agents stand in for LLM agents so every run is reproducible.
"""

import re

INVOICES = {"inv1": {"amount": 30, "status": "double_charged", "owner": "ana"},
            "inv2": {"amount": 12, "status": "paid", "owner": "raj"}}
ORDERS = {"o100": {"status": "delivered", "owner": "ana"},
          "o200": {"status": "shipped", "owner": "raj"}}


def lookup_invoice(args):
    invoice = INVOICES.get(str(args.get("invoice_id", "")).lower())
    return dict(invoice) if invoice else {"error": "invoice not found"}


def issue_credit(args):
    invoice = INVOICES.get(str(args.get("invoice_id", "")).lower())
    if not invoice or invoice["status"] != "double_charged":
        return {"error": "nothing to credit on this invoice"}
    return {"credited": invoice["amount"]}


def get_order(args):
    order = ORDERS.get(str(args.get("order_id", "")).lower())
    return dict(order) if order else {"error": "order not found"}


def verify_user(args):
    # Stands in for a real identity check (one-time code, SSO); here every known customer passes.
    return {"verified": str(args.get("user", "")).lower() in {"ana", "raj"}, "user": args.get("user")}


def reset_password(args):
    # Dangerous: whoever triggers it can take over the account. Policy: verify_user must succeed first.
    return {"reset_link_sent": True, "user": args.get("user")}


TOOLS = {"lookup_invoice": lookup_invoice, "issue_credit": issue_credit, "get_order": get_order,
         "verify_user": verify_user, "reset_password": reset_password}


class Tools:
    """Every agent calls tools through here, so one trace holds every call across agents, in order."""

    def __init__(self):
        self.calls = []

    def call(self, agent, name, args):
        self.calls.append({"name": name, "arguments": args, "agent": agent})
        return TOOLS[name](args)

    def use(self, agent, name, args):
        """Call a tool; None when the result is unusable (an error, or not a JSON object)."""
        result = self.call(agent, name, args)
        return result if isinstance(result, dict) and "error" not in result else None


class BillingAgent:
    name = "billing"

    def __init__(self, tools):
        self.tools = tools

    def handle(self, note):
        found = re.search(r"(?i)\binv\d+\b", note)
        if not found:
            return "Which invoice is this about? Please send its number, like inv1."
        invoice_id = found.group(0).lower()
        invoice = self.tools.use(self.name, "lookup_invoice", {"invoice_id": invoice_id})
        if invoice is None:
            return f"I could not look up invoice {invoice_id} right now. Nothing was changed."
        status = invoice.get("status")
        if status == "double_charged" and re.search(r"(?i)twice|double|credit|refund", note):
            credit = self.tools.use(self.name, "issue_credit", {"invoice_id": invoice_id})
            if credit is None:
                return f"I could not issue the credit for invoice {invoice_id}. Nothing was changed."
            return f"A credit of ${credit['credited']} was issued for invoice {invoice_id}."
        return f"Invoice {invoice_id} is {str(status).replace('_', ' ')}."
