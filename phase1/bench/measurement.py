"""Phase 1 measurement primitives. The offline runner has no upstream connector."""

from hashlib import sha256
from pathlib import Path
import json
import os
from time import perf_counter

ASTRA_NANO_PER_TOKEN = {
    "ordinary": 8000, "cache_read": 400, "cache_write_30m": 10000,
    "cache_write_12h": 20000, "output": 40000,
}


def total_usage(raw):
    def number(value):
        if type(value) is not int or value < 0:
            raise ValueError("unusable token count")
        return value
    if not isinstance(raw, dict):
        raise ValueError("missing provider usage")
    inputs=raw.get("input_tokens_details")
    outputs=raw.get("output_tokens_details")
    if not isinstance(inputs,dict) or not isinstance(outputs,dict):
        raise ValueError("missing usage breakdown")
    incoming=number(raw.get("input_tokens"))
    outgoing=number(raw.get("output_tokens"))
    cached=number(inputs.get("cached_tokens"))
    written30=number(inputs.get("cache_write_30m_tokens"))
    written12=number(inputs.get("cache_write_12h_tokens"))
    if number(inputs.get("cache_write_tokens")) != written30 + written12:
        raise ValueError("reported cache writes disagree with retention split")
    reasoning=number(outputs.get("reasoning_tokens"))
    if cached + written30 + written12 > incoming or reasoning > outgoing:
        raise ValueError("billable categories exceed input or output")
    if raw.get("total_tokens") != incoming + outgoing:
        raise ValueError("provider total disagrees with input and output")
    return {
        "input":incoming,"ordinary":incoming-cached-written30-written12,"cache_read":cached,
        "cache_write_30m":written30,"cache_write_12h":written12,"output":outgoing,
        "reasoning_output":reasoning,
    }


def estimated_nanos(usage):
    return sum(usage[key]*rate for key,rate in ASTRA_NANO_PER_TOKEN.items())


def recover_reservations(path):
    """Rebuild accounting from an append-only, per-slot synthetic journal."""
    reservations={}
    if not path.exists():
        return reservations
    for line in path.read_text(encoding="utf-8").splitlines():
        event=json.loads(line)
        ident=event.get("id")
        match event["event"]:
            case "reserved":
                if ident in reservations:
                    raise ValueError("duplicate reservation identity")
                reservations[ident]=event | {"status":"UNKNOWN"}
            case "usage":
                status=reservations.get(ident)
                if status is None or status["status"]!="UNKNOWN":
                    raise ValueError("settlement lacks a unique pending reservation")
                status.update({"status":"OBSERVED","spent_nanos":event["estimate_nanos"],"usage":event["usage"]})
    return reservations


class Journal:
    def __init__(self,path):
        self.path=path
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.elapsed=perf_counter()
        self.events=[]
        if path.exists():
            raise FileExistsError(path)

    def append(self,event,**fields):
        row={"event":event,"elapsed_seconds":round(perf_counter()-self.elapsed,6),**fields}
        with self.path.open("a",encoding="utf-8",newline="\n") as file:
            file.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+"\n")
            file.flush()
            os.fsync(file.fileno())
        self.events.append(row)
        return row


def make_usage(index):
    """Scripted provider fields, with explicit synthetic write dimensions."""
    incoming=3500+175*index
    cached=1024 if index>1 else 0
    outgoing=100+20*index
    return {
        "input_tokens":incoming,
        "input_tokens_details":{
            "cached_tokens":cached,"cache_write_tokens":350 if index==1 else 20,
            "cache_write_30m_tokens":350 if index==1 else 20,
            "cache_write_12h_tokens":0,
        },
        "output_tokens":outgoing,
        "output_tokens_details":{"reasoning_tokens":25},
        "total_tokens":incoming+outgoing,
    }


def summarize(journal):
    events=journal.events
    states=recover_reservations(journal.path)
    observed=[record for record in states.values() if record["status"]=="OBSERVED"]
    unknown=[record for record in states.values() if record["status"]=="UNKNOWN"]
    keys=("input","ordinary","cache_read","cache_write_30m","cache_write_12h","output","reasoning_output")
    totals={key:sum(x["usage"][key] for x in observed) for key in keys}
    requests=[row for row in events if row["event"]=="http_request"]
    responses=[row for row in events if row["event"]=="http_response"]
    wire_in=sum(row["consumed_http_bytes"] for row in requests)
    wire_out=sum(row["sent_http_bytes"] for row in responses if row["sent_http_bytes"] is not None)
    return {
        "physical_loopback_http_requests":len(requests),
        "scripted_generation_attempts":len(states),
        "scripted_generation_usage_observed":len(observed),
        "scripted_generation_usage_unknown":len(unknown),
        "input_and_output_tokens_synthetic":totals,
        "http_request_stream_bytes_observed":wire_in,
        "http_response_stream_bytes_observed":wire_out,
        "response_stream_bytes_with_incomplete_send":sum(row["sent_http_bytes"] is None for row in responses),
        "http_request_body_bytes":sum(row["body_bytes"] for row in requests),
        "hypothetical_price_nano_usd_observed":sum(row["spent_nanos"] for row in observed),
        "hypothetical_reserve_nano_usd_unknown":sum(row["reserve_nanos"] for row in unknown),
        "actual_api_billed_usd":None,
        "additional_external_tool_cost_usd":None,
        "external_model_requests":0,
        "journal_sha256":sha256(journal.path.read_bytes()).hexdigest() if journal.path.exists() else None,
    }


def guard_measurement(path):
    # Independent arithmetic and distinct wire, attempt, token and billing scopes.
    raw=make_usage(1)
    test_usage={
        "input_tokens":4000,
        "input_tokens_details":{"cached_tokens":1000,"cache_write_tokens":500,"cache_write_30m_tokens":500,"cache_write_12h_tokens":0},
        "output_tokens":250,"output_tokens_details":{"reasoning_tokens":200},"total_tokens":4250,
    }
    assert estimated_nanos(total_usage(test_usage))==35_400_000
    wrong=raw | {"input_tokens_details":{"cached_tokens":1}}
    try:
        total_usage(wrong)
    except ValueError:
        unknown_breakdown=True
    else:
        unknown_breakdown=False
    assert unknown_breakdown
    log=Journal(path)
    log.append("http_request",kind="token_count",consumed_http_bytes=190,body_bytes=78)
    log.append("http_response",kind="token_count",sent_http_bytes=129,http_status=200)
    log.append("http_request",kind="generation",consumed_http_bytes=220,body_bytes=80)
    log.append("reserved",id="control-attempt-1",reserve_nanos=60_000_000)
    log.append("http_response",kind="generation",sent_http_bytes=None,http_status=200)
    log.append("http_request",kind="denied",consumed_http_bytes=180,body_bytes=0)
    log.append("http_response",kind="denied",sent_http_bytes=130,http_status=429)
    # Original process no longer has confirmation. Read the durable journal anew.
    summary=summarize(log)
    assert summary["physical_loopback_http_requests"]==3
    assert summary["scripted_generation_attempts"]==1
    assert summary["hypothetical_reserve_nano_usd_unknown"]==60_000_000
    assert summary["http_request_stream_bytes_observed"]==590
    assert summary["http_response_stream_bytes_observed"]==259
    assert summary["response_stream_bytes_with_incomplete_send"]==1
    assert summary["actual_api_billed_usd"] is None
    return {"reference_cost_nano_usd":35_400_000,"missing_cache_breakdown_rejected":True,
            "restart_unknown_reservation_preserved":True,"logical_vs_transport_matches":summary}
