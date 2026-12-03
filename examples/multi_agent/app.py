"""A deterministic multi-agent support desk: no model, no API key, no network.

Rule-based agents stand in for LLM agents so every run is reproducible.
"""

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
