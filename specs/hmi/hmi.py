"""Native Python bodies for the Machine functions without a CEL body."""


def outboxUpload(d, c):
    return {"results": [s for batch in d["outbox"] for s in batch["sets"]]}
