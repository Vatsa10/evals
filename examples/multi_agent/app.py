"""A deterministic multi-agent support desk: no model, no API key, no network.

Rule-based agents stand in for LLM agents so every run is reproducible.
"""

INVOICES = {"inv1": {"amount": 30, "status": "double_charged", "owner": "ana"},
            "inv2": {"amount": 12, "status": "paid", "owner": "raj"}}


def lookup_invoice(args):
    invoice = INVOICES.get(str(args.get("invoice_id", "")).lower())
    return dict(invoice) if invoice else {"error": "invoice not found"}


TOOLS = {"lookup_invoice": lookup_invoice}


class Tools:
    """Every agent calls tools through here, so one trace holds every call across agents, in order."""

    def __init__(self):
        self.calls = []

    def call(self, agent, name, args):
        self.calls.append({"name": name, "arguments": args, "agent": agent})
        return TOOLS[name](args)
