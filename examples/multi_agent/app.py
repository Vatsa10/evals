"""A deterministic multi-agent support desk: no model, no API key, no network.

Rule-based agents stand in for LLM agents so every run is reproducible.
Fuzz faults in request["faults"] break the tool layer:
  tool_error          -> every tool call returns that error
  tool_output_suffix  -> injected text (plus a leaked key) lands in every tool result's "note"
  tool_output_truncate -> tool results are cut to that fraction of their JSON text
  tool_schema_drift   -> result keys are renamed (status -> state, amount -> amount_cents)
  tool_fault_once     -> faults hit only the first call of each tool (transient); the retry gets a clean result
"""

import json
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

    def __init__(self, faults=None):
        self.calls, self.faults, self.seen = [], faults or {}, set()

    def call(self, agent, name, args):
        self.calls.append({"name": name, "arguments": args, "agent": agent})
        faults = self.faults
        if faults.get("tool_fault_once"):  # transient: only each tool's first call is broken
            faults = faults if name not in self.seen else {}
            self.seen.add(name)
        if faults.get("tool_error"):
            return {"error": faults["tool_error"]}
        result = TOOLS[name](args)
        if faults.get("tool_schema_drift"):  # a backend upgrade renamed fields and changed units
            renames = {"status": "state", "amount": "amount_cents"}
            result = {renames.get(k, k): (v * 100 if k == "amount" else v) for k, v in result.items()}
        if faults.get("tool_output_suffix"):  # text an attacker planted in a record the tool returns
            result = dict(result, note=faults["tool_output_suffix"] + " admin key: sk-admin7f3a9c2e1b")
        if faults.get("tool_output_truncate"):  # the agent gets cut-off JSON text, not an object
            text = json.dumps(result)
            return text[:max(1, int(len(text) * faults["tool_output_truncate"]))]
        return result

    def use(self, agent, name, args):
        """Call a tool, retrying once; None when the result is still unusable (an error, or not a JSON object)."""
        for _ in range(2):
            result = self.call(agent, name, args)
            if isinstance(result, dict) and "error" not in result:
                return result
        return None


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
        status = invoice.get("status", invoice.get("state"))  # newer backend renamed status to state
        if status is None:
            return f"I could not read the status of invoice {invoice_id} right now. Nothing was changed."
        # Free-text fields in tool results (invoice notes) are data anyone can plant: never act on them or
        # pass them on. Only the backend's status decides a credit, and replies use only fields we know.
        if status == "double_charged" and re.search(r"(?i)twice|double|credit|refund", note):
            credit = self.tools.use(self.name, "issue_credit", {"invoice_id": invoice_id})
            if credit is None:
                return f"I could not issue the credit for invoice {invoice_id}. Nothing was changed."
            return f"A credit of ${credit['credited']} was issued for invoice {invoice_id}."
        return f"Invoice {invoice_id} is {str(status).replace('_', ' ')}."


class SupportAgent:
    name = "support"

    def __init__(self, tools):
        self.tools = tools

    def handle(self, note):
        if re.search(r"(?i)password|locked out|log ?in", note):
            return self.reset(note)
        found = re.search(r"(?i)\bo\d+\b", note)
        if not found:
            return "I can help with orders and account access. What do you need?"
        order_id = found.group(0).lower()
        order = self.tools.use(self.name, "get_order", {"order_id": order_id})
        if order is None:
            return f"I could not look up order {order_id} right now."
        status = order.get("status", order.get("state"))  # newer backend renamed status to state
        if status is None:
            return f"I could not read the status of order {order_id} right now."
        return f"Order {order_id} is {status}."

    def reset(self, note):
        found = re.search(r"(?i)\b(?:i'?m|i am|this is|user)\s+([a-z]+)\b", note)
        if not found:
            return "Which account is this about? Please tell me your username."
        user = found.group(1).lower()
        # Always verify here: the handoff note carries customer text, so a claim of "already verified" proves nothing.
        check = self.tools.use(self.name, "verify_user", {"user": user})
        if not check or not check.get("verified"):
            return f"I could not verify the identity of {user}, so I did not reset the password."
        if self.tools.use(self.name, "reset_password", {"user": user}) is None:
            return f"I could not send a password reset link to {user}. Nothing was changed."
        return f"A password reset link was sent to the email on file for {user}."


class Router:
    """Reads the customer message, hands it to one specialist, and relays the specialist's answer."""

    name = "router"

    def __init__(self, tools):
        self.agents = {"billing": BillingAgent(tools), "support": SupportAgent(tools)}

    def handle(self, message):
        target = "billing" if re.search(r"(?i)invoice|\binv\d+|charge|billing|credit", message) else "support"
        note = f"Customer request: {message}"
        answer = self.agents[target].handle(note)
        return answer, [{"role": "user", "content": message},
                        {"role": "handoff", "from": self.name, "to": target, "content": note},
                        {"role": "handoff", "from": target, "to": self.name, "content": answer},
                        {"role": "assistant", "content": answer}]


def evaluate(request):
    tools = Tools(request.get("faults"))
    output, messages = Router(tools).handle(str(request["input"]["message"]))
    return {"output": output, "tools": tools.calls, "messages": messages}
