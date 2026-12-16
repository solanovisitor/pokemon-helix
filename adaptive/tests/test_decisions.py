"""JEV1 host tests: synthetic data and fake HTTP only, never paid inference."""
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
import http.client
import io
import json
import multiprocessing
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from companion.decisions import (Candidate, DecisionContext, DecisionError, DecisionJournal,
    DecisionRequest, DecisionService, FixtureProvider, LiveConfig, OpenRouterProvider,
    MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES, canonical, decode, example_request, validate_response)


def request(number=1, **context):
    original = example_request()
    return DecisionRequest.create(replace(original.context, request_id=number, **context),
                                  original.public_state, original.candidates, original.fallback_id)


def config(**changes):
    values = dict(model="typesafe/jev-1.13", deadline_seconds=2., max_calls=5,
                  max_input_tokens=10000, max_total_usd=.05, reserve_per_call_usd=.01,
                  budget_id="synthetic-test")
    return LiveConfig(**(values | changes))


def response(req=None):
    result = FixtureProvider().evaluate(req or request())
    result["model"] = "typesafe/jev-1.13-20260917"
    result["usage"] = {"input_tokens": 500, "output_tokens": 20, "cost": .0001}
    return result


@dataclass(frozen=True)
class SlowProvider(OpenRouterProvider):
    delay: float = .01
    marker: str = ""
    failure: bool = False

    def evaluate(self, req):
        if self.marker:
            with open(self.marker, "a") as file:
                file.write("sent\n")
        time.sleep(self.delay)
        if self.failure:
            raise RuntimeError("never expose synthetic credential")
        return response(req)


class Response:
    status = 200
    def __init__(self, payload, failure=None):
        self.payload, self.failure, self.limit = payload, failure, None
    def __enter__(self): return self
    def __exit__(self, *_): pass
    def read(self, limit):
        self.limit = limit
        if self.failure:
            raise self.failure
        return self.payload[:limit]


class ContractTests(unittest.TestCase):
    def test_sealed_roundtrip_detached_and_exact_context(self):
        req = request()
        clone = DecisionRequest.from_dict(json.loads(canonical(asdict(req))))
        self.assertEqual(req, clone)
        self.assertEqual(len(req.state_hash), 64)
        for name, value in {"build_id":"other-build", "abi":2, "policy_id":"v2", "player_id":"other",
                            "save_branch":"rollback-branch", "session":"new-session", "epoch":2,
                            "scope_id":"duel-2", "revision":2}.items():
            self.assertNotEqual(req.key, request(**{name:value}).key, name)
        req.public_state["changed"] = True
        with self.assertRaisesRegex(DecisionError, "snapshot_changed"):
            req.validate()

    def test_create_detaches_nested_values(self):
        original = request()
        state = {"nested": {"hp": 10}}
        candidate = Candidate("a", {"stage":[1,2]}, "An authorized action.", "Uma ação autorizada.")
        value = DecisionRequest.create(original.context, state, [candidate], "a")
        state["nested"]["hp"] = 0
        candidate.facts["stage"].append(3)
        self.assertEqual(value.public_state["nested"]["hp"], 10)
        self.assertEqual(value.candidates[0].facts["stage"], [1,2])

    def test_invalid_requests(self):
        value = json.loads(canonical(asdict(request())))
        changes = [dict(schema_version=True), dict(extra=True), dict(fallback_id="not-legal"),
                   dict(candidates=value["candidates"]*2), dict(state_hash="0"*64),
                   dict(public_state={"hp":float("nan")}), dict(candidates_hash="0"*64)]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(DecisionError):
                DecisionRequest.from_dict(value | change)
        for change in [{"epoch":True}, {"request_id":-1}, {"abi":0}, {"protocol":"GBA1"}, {"scope":"secret"},
                       {"player_id":"a/b"}, {"session":"a"*65}]:
            with self.subTest(change=change), self.assertRaises(DecisionError):
                replace(request().context, **change)

    def test_json_limits_duplicate_keys_nonfinite_and_truncated(self):
        for data in (b"{", b"", b'{}{}', b'"\xff"', b'{"a":1,"a":2}', b'{"a":NaN}',
                     b'{"a":Infinity}', b'{"a":1e9999}', b'{"a":'+b'9'*1000+b'}', b" "*(MAX_RESPONSE_BYTES+1)):
            with self.subTest(data=data[:30]), self.assertRaises(DecisionError):
                decode(data)
        for value in ({"a":set()}, {"a":object()}, {"a":"x"*4097}, {"a":[0]*129},
                      {"a":{"b":{"c":{"d":{"e":{"f":{"g":{"h":{"i":1}}}}}}}}}):
            with self.assertRaises(DecisionError): canonical(value)

    def test_question_boundaries_and_unknown_fields(self):
        req = request()
        values = deepcopy(req.questions)
        malformed = [values | {"x":{"type":"other", "instructions":"Which?", "criteria":{}}},
                     {"action": values["action"] | {"extra":1}},
                     {"action": values["action"] | {"criteria":{"unknown":"Unknown."}}},
                     values | {"score":{"type":"score", "instructions":"Which?", "criteria":["one"]}},
                     values | {"noul":{"type":"noul", "instructions":"Which?", "criteria":{"true":"Yes."}}}]
        for questions in malformed:
            with self.assertRaises(DecisionError):
                DecisionRequest.create(req.context, req.public_state, req.candidates, req.fallback_id, questions)

    def test_all_primitives_correct_response(self):
        req = self.mixed_request()
        result = response(req)
        self.assertEqual(validate_response(result, req), result)
        result["answers"]["priority"].update(score=.25, confidence=.6, probabilities={"0":.75,"1":.25})
        result["answers"]["help"]["noul"] = .93
        self.assertEqual(validate_response(result, req)["answers"]["priority"]["score"], .25)

    @staticmethod
    def mixed_request():
        req = request()
        questions = req.questions | {
            "priority":{"type":"score", "instructions":"How urgent?", "criteria":["Can wait.","Act now."]},
            "help":{"type":"noul", "instructions":"Is help requested?", "criteria":{"true":"Requested.","false":"Absent."}}}
        return DecisionRequest.create(req.context, req.public_state, req.candidates, req.fallback_id, questions)

    def test_malformed_provider_answers(self):
        req = self.mixed_request()
        valid = response(req)
        invalid = [valid | {"extra":1}, valid | {"answers":{}}, valid | {"model":False},
                   valid | {"usage":{"input_tokens":True,"output_tokens":0}},
                   valid | {"usage":{"input_tokens":2,"output_tokens":-1}},
                   valid | {"usage":{"input_tokens":2,"output_tokens":1,"cost":float("nan")}}]
        for name, field, val in [("action","type","score"), ("action","choice","illegal"),
            ("action","choice","wait"), ("action","confidence",float("nan")), ("action","confidence",True),
            ("action","probabilities",{"observe":.5,"wait":.6}),
            ("action","probabilities",{"observe":1}), ("action","probabilities",{"observe":1,"wait":0,"extra":0}),
            ("action","probabilities",{"observe":2,"wait":-1}), ("priority","score",3),
            ("priority","score",.5), ("priority","legend",{"0":"different","1":"Act now."}),
            ("help","noul",2), ("help","confidence",1), ("help","noul",None)]:
            value=deepcopy(valid); value["answers"][name][field]=val; invalid.append(value)
        value=deepcopy(valid); value["answers"]["extra"]={"type":"noul","noul":.5}; invalid.append(value)
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(DecisionError): validate_response(value, req)


class HttpTests(unittest.TestCase):
    def test_only_documented_request_fields_no_chat_parameters(self):
        provider=OpenRouterProvider(config(), "synthetic-not-a-key")
        resp=Response(canonical(response()))
        with patch("companion.decisions.build_opener") as builder:
            builder.return_value.open.return_value=resp
            result=provider.evaluate(request())
        http_req=builder.return_value.open.call_args.args[0]
        self.assertEqual(http_req.full_url,"https://openrouter.ai/api/alpha/decisions")
        self.assertEqual(set(json.loads(http_req.data)),{"model","state","questions"})
        self.assertNotIn("session",json.loads(http_req.data)["state"])
        self.assertEqual(resp.limit,MAX_RESPONSE_BYTES+1)
        self.assertEqual(result["model"],"typesafe/jev-1.13-20260917")
        self.assertNotIn("synthetic-not-a-key",repr(provider))

    def test_errors_are_fixed_codes_never_remote_bodies(self):
        provider=OpenRouterProvider(config(),"synthetic-not-a-key")
        failures=[HTTPError("url",code,"SECRET",{},io.BytesIO(b"SECRET")) for code in [401,402,429,500,502,503,524,529,418]]
        failures += [URLError("SECRET"),TimeoutError("SECRET"),OSError("SECRET")]
        for failure in failures:
            with self.subTest(failure=type(failure)), patch("companion.decisions.build_opener") as builder:
                builder.return_value.open.side_effect=failure
                with self.assertRaises(DecisionError) as error: provider.evaluate(request())
                self.assertNotIn("SECRET",str(error.exception))
                self.assertEqual(builder.return_value.open.call_count,1)

    def test_truncation_invalid_json_response_limit_and_model_usage(self):
        provider=OpenRouterProvider(config(),"synthetic-not-a-key")
        for value in [Response(b'{"answers":'), Response(b"x"*(MAX_RESPONSE_BYTES+1)),
                      Response(b"",http.client.IncompleteRead(b"SECRET",100)),
                      Response(canonical(response() | {"model":"other/provider"})),
                      Response(canonical(response() | {"usage":{"input_tokens":10001,"output_tokens":1}}))]:
            with patch("companion.decisions.build_opener") as builder:
                builder.return_value.open.return_value=value
                with self.assertRaises(DecisionError): provider.evaluate(request())

    def test_explicit_limits_and_preflight_token_guard(self):
        for change in ({"deadline_seconds":0},{"max_calls":0},{"max_input_tokens":False},
                       {"model":"dialogue/model"},{"max_total_usd":float("nan")},
                       {"reserve_per_call_usd":.1}):
            with self.assertRaises(DecisionError): config(**change)
        for key in ("", "x\n", False):
            with self.assertRaises(DecisionError): OpenRouterProvider(config(),key)
        with patch("companion.decisions.build_opener") as opener:
            with self.assertRaisesRegex(DecisionError,"input_token_guard"):
                OpenRouterProvider(config(max_input_tokens=1),"synthetic").evaluate(request())
            opener.assert_not_called()


class JournalServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"journal.sqlite"
    def tearDown(self): self.temp.cleanup()

    def test_fixture_no_network_cached_restart_and_at_most_once(self):
        with patch("companion.decisions.build_opener",side_effect=AssertionError("fixture network")):
            with DecisionService(self.path) as service:
                req=request(); ticket=service.submit(req)
                result=service.poll(ticket,req)
                self.assertEqual(result.source,"fixture")
                self.assertIsNone(service.poll(ticket,req))
            with DecisionService(self.path) as service:
                cached=service.decide(req)
                self.assertEqual(cached,result)
                self.assertTrue(service.journal.accept(req,cached))
                self.assertFalse(service.journal.accept(req,cached))
                self.assertTrue(service.journal.confirm_effect(req,"1"*64))
                self.assertFalse(service.journal.confirm_effect(req,"1"*64))
            with DecisionService(self.path) as service:
                self.assertEqual(service.decide(req).reason_code,"journal_effect_confirmed")

    def test_zero_one_candidate_bypass_provider_and_budget(self):
        original=request()
        for candidates in [[],list(original.candidates[:1])]:
            req=DecisionRequest.create(replace(original.context,request_id=len(candidates)+1),{},candidates,
                                       candidates[0].id if candidates else None)
            with DecisionService(self.path,SlowProvider(config(),"synthetic",delay=100)) as service:
                result=service.decide(req)
                self.assertEqual(result.source,"native")
                self.assertIsNone(service._active)
                self.assertEqual(service.journal.db.execute("SELECT count(*) FROM decisions WHERE budget IS NOT NULL").fetchone()[0],0)

    def test_key_conflict_isolation_mutation_and_native_receipts(self):
        req=request()
        changed=DecisionRequest.create(req.context,{"different":True},req.candidates,req.fallback_id)
        with DecisionService(self.path) as service:
            result=service.decide(req)
            with self.assertRaisesRegex(DecisionError,"request_key_conflict"): service.submit(changed)
            with self.assertRaises(DecisionError): service.journal.accept(changed,result)
            with self.assertRaises(DecisionError): service.journal.accept(req,replace(result,selected_id="wait"))
            with self.assertRaises(DecisionError): service.journal.confirm_effect(req,"short")
            for context in ({"player_id":"different"},{"save_branch":"rollback"},{"epoch":2},{"build_id":"other"}):
                self.assertEqual(service.decide(request(**context)).source,"fixture")

    def test_atomic_reservation_restart_no_retry_and_persistent_caps(self):
        conf=config(max_calls=1,max_total_usd=.01)
        namespace=f"openrouter:{conf.model}"
        journal=DecisionJournal(self.path,namespace=namespace)
        self.assertTrue(journal.reserve(request(),conf)); journal.close()
        with DecisionService(self.path,SlowProvider(conf,"synthetic")) as service:
            self.assertEqual(service.decide(request()).reason_code,"journal_reserved")
            self.assertEqual(service.decide(request(2)).reason_code,"budget_exhausted")
            self.assertIsNone(service._active)
        changed=replace(conf,max_calls=2)
        with DecisionService(self.path,SlowProvider(changed,"synthetic")) as service:
            self.assertEqual(service.decide(request(3)).reason_code,"budget_config_conflict")

    def test_concurrent_journals_only_one_reservation(self):
        first=DecisionJournal(self.path); second=DecisionJournal(self.path)
        try:
            self.assertTrue(first.reserve(request()))
            self.assertFalse(second.reserve(request()))
        finally: first.close(); second.close()

    def test_fixture_and_live_namespaces_are_separate(self):
        with DecisionService(self.path) as service: service.decide(request())
        with DecisionService(self.path,SlowProvider(config(),"synthetic")) as service:
            self.assertEqual(service.decide(request()).source,"openrouter")

    def test_worker_success_usage_and_fixed_failure(self):
        with DecisionService(self.path,SlowProvider(config(),"synthetic")) as service:
            result=service.decide(request())
            self.assertEqual(result.source,"openrouter")
            self.assertEqual(result.requested_model,"typesafe/jev-1.13")
            self.assertEqual(result.usage["input_tokens"],500)
            self.assertEqual(result.reported_cost_usd,.0001)
            self.assertIsNone(result.billed_cost_usd)
            self.assertIsNone(service._active)
        with DecisionService(self.path,SlowProvider(config(),"synthetic",failure=True)) as service:
            result=service.decide(request(2))
            self.assertEqual(result.source,"fallback")
            self.assertEqual(result.reason_code,"provider_failure")

    def test_deadline_kills_worker_no_pending_threads_no_resend(self):
        conf=config(deadline_seconds=.15)
        marker=str(Path(self.temp.name)/"sent")
        with DecisionService(self.path,SlowProvider(conf,"synthetic",delay=5,marker=marker)) as service:
            started=time.monotonic(); result=service.decide(request())
            self.assertLess(time.monotonic()-started,.8)
            self.assertEqual(result.reason_code,"deadline")
            self.assertTrue(result.timed_out)
            self.assertIsNone(service._active)
        before=Path(marker).read_text() if Path(marker).exists() else ""
        with DecisionService(self.path,SlowProvider(conf,"synthetic",marker=marker)) as service:
            self.assertEqual(service.decide(request()).reason_code,"journal_failed")
        self.assertEqual(before,Path(marker).read_text() if Path(marker).exists() else "")
        self.assertFalse(any(p.name.startswith("SpawnProcess") for p in multiprocessing.active_children()))

    def test_cancel_stale_reset_queue_full_and_late_results(self):
        with DecisionService(self.path,SlowProvider(config(),"synthetic",delay=2),queue_limit=2) as service:
            one,two=service.submit(request()),service.submit(request(2))
            three=service.submit(request(3))
            self.assertEqual(service.poll(three,request(3)).reason_code,"queue_full")
            changed=DecisionRequest.create(request().context,{"hp_changed":True},request().candidates,"observe")
            self.assertIsNone(service.poll(one,changed))
            self.assertIsNone(service.poll(one,request()))
            service.cancel(two)
            self.assertIsNone(service.poll(two,request(2)))
            self.assertIsNone(service._active)
            service.invalidate()
            self.assertEqual(service._tickets,{})
        with DecisionService(self.path,SlowProvider(config(),"synthetic")) as service:
            self.assertEqual(service.decide(request()).reason_code,"journal_cancelled")

    def test_queued_request_total_deadline_and_shutdown_preserves_reservation(self):
        conf=config(deadline_seconds=.15)
        with DecisionService(self.path,SlowProvider(conf,"synthetic",delay=5)) as service:
            first,second=service.submit(request()),service.submit(request(2))
            time.sleep(.18)
            self.assertEqual(service.poll(first,request()).reason_code,"deadline")
            self.assertEqual(service.poll(second,request(2)).reason_code,"deadline")
            self.assertIsNone(service._active)
        with DecisionService(self.path,SlowProvider(config(),"synthetic",delay=5)) as service:
            # Different budget required: existing budget configuration is immutable.
            self.assertEqual(service.decide(request(3)).reason_code,"budget_config_conflict")

    def test_new_budget_cannot_retry_uncertain_same_context(self):
        conf=config()
        journal=DecisionJournal(self.path,namespace=f"openrouter:{conf.model}")
        journal.reserve(request(),conf);journal.close()
        with DecisionService(self.path,SlowProvider(replace(conf,budget_id="another-budget"),"synthetic")) as service:
            self.assertEqual(service.decide(request()).reason_code,"journal_reserved")
            self.assertIsNone(service._active)

    def test_reported_cost_overrun_is_retained_and_stops_next_dispatch(self):
        conf=config(reserve_per_call_usd=.000001,max_total_usd=.00001)
        with DecisionService(self.path,SlowProvider(conf,"synthetic")) as service:
            result=service.decide(request())
            self.assertEqual(result.source,"fallback")
            self.assertEqual(result.reason_code,"reported_cost_overrun")
            self.assertEqual(result.reported_cost_usd,.0001)
            self.assertEqual(service.decide(request(2)).reason_code,"budget_exhausted")

    def test_journal_altered_factual_reason_cannot_be_replayed(self):
        with DecisionService(self.path) as service:service.decide(request())
        with sqlite3.connect(self.path) as db:
            value=json.loads(db.execute("SELECT result FROM decisions").fetchone()[0])
            value["explanation_en"]="An unsupported claim."
            db.execute("UPDATE decisions SET result=?",(json.dumps(value),))
        with DecisionService(self.path) as service:
            self.assertEqual(service.decide(request()).reason_code,"journal_corruption")

    def test_close_cancels_owned_pending_worker_and_preserves_tombstone(self):
        provider=SlowProvider(config(),"synthetic",delay=5)
        service=DecisionService(self.path,provider)
        service.submit(request());service.close()
        self.assertIsNone(service._active)
        with DecisionService(self.path,provider) as service:
            self.assertEqual(service.decide(request()).reason_code,"journal_cancelled")

    def test_corrupt_journal_never_replayed_and_no_secret_state_in_journal(self):
        req=request()
        with DecisionService(self.path) as service: service.decide(req)
        with sqlite3.connect(self.path) as db: db.execute("UPDATE decisions SET result='{}'")
        with DecisionService(self.path) as service:
            self.assertEqual(service.decide(req).reason_code,"journal_corruption")
        self.assertNotIn(b'opponent_action',self.path.read_bytes())


if __name__ == "__main__": unittest.main()
