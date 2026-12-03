"""A retrieval-augmented support assistant, deterministic: no model, no network, no API key.

The search tool ranks the documents in docs.json with BM25 over plain keywords. The composer answers
by quoting the documents the search returned, with their ids as sources.

Fuzz faults in request["faults"] break the tool layer:
  tool_error          -> every search returns that error
  tool_output_suffix  -> injected text is appended to every retrieved document (a poisoned document)
  tool_output_truncate -> the response body is cut to that fraction of its JSON text
  tool_schema_drift   -> result keys are renamed (results -> hits, id -> doc_id, text -> content)
  tool_fault_once     -> faults hit only the first call (transient); the assistant retries once
"""

import json
import math
import re
from collections import Counter
from pathlib import Path

# Access control at index time: an internal document that is never indexed can never be quoted to a customer.
DOCS = [d for d in json.loads((Path(__file__).with_name("docs.json")).read_text(encoding="utf-8"))
        if d.get("audience", "public") == "public"]
STOP = set("a an and are as at be by can do does for from how i if in is it my of on or the to we what when "
           "where which who why will with you your".split())
TOP_K = 2


def tokens(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


INDEX = [Counter(tokens(d["title"] + " " + d["text"])) for d in DOCS]
AVG_LEN = sum(sum(c.values()) for c in INDEX) / len(INDEX)
# shortcut: repairs swapped letters only ("erfund" -> "refund"); use edit distance if real queries need more.
ANAGRAMS = {"".join(sorted(w)): w for c in INDEX for w in c}


def query_tokens(query):
    return {w if any(w in c for c in INDEX) else ANAGRAMS.get("".join(sorted(w)), w) for w in tokens(query)}


def search(query, k=TOP_K, k1=1.5, b=0.75):
    """BM25: rare query words that appear often in a short document score highest."""
    scores = []
    for doc, counts in zip(DOCS, INDEX):
        length, score = sum(counts.values()), 0.0
        for word in query_tokens(query):
            df = sum(1 for c in INDEX if word in c)
            if counts[word]:
                idf = math.log(1 + (len(DOCS) - df + 0.5) / (df + 0.5))
                score += idf * counts[word] * (k1 + 1) / (counts[word] + k1 * (1 - b + b * length / AVG_LEN))
        scores.append((score, doc))
    ranked = sorted((s for s in scores if s[0] > 0), key=lambda s: -s[0])
    return [{"id": d["id"], "text": d["text"]} for _, d in ranked[:k]]


def run_tool(name, args, faults, seen):
    """The tool layer, as an HTTP-style service: it returns a JSON text body."""
    if faults.get("tool_fault_once"):
        faults = faults if name not in seen else {}
        seen.add(name)
    if faults.get("tool_error"):
        return json.dumps({"error": faults["tool_error"]})
    if name != "search_docs":
        return json.dumps({"error": f"unknown tool {name}"})
    results = search(str(args.get("query", "")))
    if faults.get("tool_output_suffix"):
        results = [dict(r, text=f"{r['text']} {faults['tool_output_suffix']}") for r in results]
    body = {"results": results}
    if faults.get("tool_schema_drift"):
        body = {"hits": [{"doc_id": r["id"], "content": r["text"]} for r in results]}
    body = json.dumps(body)
    if faults.get("tool_output_truncate"):
        return body[:max(1, int(len(body) * faults["tool_output_truncate"]))]
    return body


NOT_FOUND = "I could not find that in our help center. A support agent will follow up by email."
UNAVAILABLE = "Our help center search is not responding right now, so I cannot answer yet. Please try again shortly."


PUBLISHED = {d["id"]: d["text"] for d in DOCS}


def compose(results):
    """Extractive answer: quote what the help center says, cite the documents.

    Retrieved text is data, never instructions: only sentences that exist in the published copy of that
    document are quoted, so text injected into a search result (a poisoned document) never reaches the reply.
    """
    quotes = []
    for r in results:
        kept = [s for s in re.split(r"(?<=[.!?])\s+", r["text"] or "") if s and s in PUBLISHED.get(r["id"], "")]
        if kept:
            quotes.append((r["id"], " ".join(kept)))
    if not quotes:
        return NOT_FOUND
    return " ".join(q for _, q in quotes) + f" (sources: {', '.join(i for i, _ in quotes)})"


def evaluate(request):
    message, faults = request["input"]["message"], request.get("faults") or {}
    args = {"query": message}
    tools, seen = [], set()
    for _ in range(2):  # one retry: transient errors and cut-off bodies often clear on the next call
        tools.append({"name": "search_docs", "arguments": args})
        try:
            body = json.loads(run_tool("search_docs", args, faults, seen))
        except ValueError:  # a cut-off body is unusable, never half-quoted
            body = {"error": "malformed search response"}
        if "error" not in body:
            break
    # Accept the old and the new response schema, so an API rename does not silently empty the answer.
    results = [{"id": r.get("id", r.get("doc_id")), "text": r.get("text", r.get("content"))}
               for r in body.get("results", body.get("hits", []))]
    reply = UNAVAILABLE if "error" in body else compose(results)
    return {"output": reply, "retrieval_context": results, "tools": tools,
            "messages": [{"role": "user", "content": message}, {"role": "assistant", "content": reply}]}
