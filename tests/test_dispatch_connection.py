"""Regression coverage for the desktop main-chat worker's dispatch boundary."""
import copy
import json
import ssl
import unittest
import uuid
from unittest.mock import patch

import httpx
from openai import APIConnectionError, BadRequestError

from desk_companion.collaboration.collaboration_worker import execute
from desk_companion.collaboration.dispatch_failure import classify
from desk_companion.models.model_network import ModelCredentialError, request_key
from tests import test_collaboration as fixture


class DispatchTests(unittest.TestCase):
    setUp = fixture.CollaborationTests.setUp
    tearDown = fixture.CollaborationTests.tearDown

    def run_route(self, responses, **changes):
        action = dict(type='send', mode='auto', conversation='dm-tebb', text='请解释加法',
                      request_id=uuid.uuid4().hex)
        root = self.service.action(action)['state']['runs'][-1]
        self.service.tick()
        run = self.service.execution_status(root['id'])
        manager = self.service._manager(run)
        request = copy.deepcopy(manager.requests[run['task']])
        request.update(limits=dict(call_timeout=5,task_timeout=30), **changes)
        self.events = []
        self.requests = []
        attempts = iter(responses)
        class Adapter:
            def chat(_, messages, tools=None, on_delta=None):
                self.requests.append([t['function']['name'] for t in tools])
                response = next(attempts)
                if callable(response):
                    return response(on_delta)
                if isinstance(response, Exception):
                    raise response
                return dict(message=dict(role='assistant',content=response),usage={})
        execute(request, lambda kind,data:self.events.append((kind,data)), llm=Adapter())
        return root

    def test_transient_timeout_retries_same_dispatch_once(self):
        self.run_route([httpx.ReadTimeout('fixture'), '56'])
        self.assertEqual(len(self.requests),2)
        self.assertEqual(self.requests[0],self.requests[1])
        self.assertEqual(sum(k=='llm_start' for k,_ in self.events),2)
        self.assertEqual(sum(k=='result' for k,_ in self.events),1)
        self.assertFalse(any(k=='tool_start' for k,_ in self.events))
        self.assertEqual(len(self.service.snapshot()['state']['runs']),1)

    def test_second_disconnect_is_terminal_and_one_call_budget_is_respected(self):
        for budget, expected in ((2,2),(1,1)):
            with self.subTest(budget=budget), self.assertRaises(httpx.ConnectError) as caught:
                self.run_route([httpx.ConnectError('private-host') for _ in range(2)],budget=budget)
            self.assertEqual(len(self.requests),expected)
            self.assertIn('主聊分派',caught.exception.public_message)
            self.assertNotIn('private-host',caught.exception.public_message)

    def test_partial_text_is_not_replayed(self):
        def interrupted(delta):
            delta('已输出的片段')
            raise httpx.ReadError('disconnected')
        with self.assertRaises(httpx.ReadError):
            self.run_route([interrupted])
        self.assertEqual(len(self.requests),1)

    def test_bad_tool_schema_has_stage_and_action_without_provider_body(self):
        request=httpx.Request('POST','https://model.invalid')
        error=BadRequestError('private-provider-message',response=httpx.Response(400,request=request),
                              body={'param':'tools[0].function.parameters','message':'private-provider-message'})
        with self.assertRaises(BadRequestError):
            self.run_route([error])
        self.assertEqual(len(self.requests),1)
        self.assertIn('HTTP 400',error.public_message)
        self.assertIn('工具定义',error.public_message)
        self.assertNotIn('private-provider-message',error.public_message)

    def test_tls_verification_is_not_retried(self):
        exc=APIConnectionError(request=httpx.Request('POST','https://model.invalid'))
        exc.__cause__=ssl.SSLCertVerificationError('CERTIFICATE_VERIFY_FAILED')
        self.assertFalse(classify(exc)[1])
        self.assertIn('证书',classify(exc)[0])

    def test_protected_keys_are_opened_before_use_and_fail_closed(self):
        with patch('desk_companion.accounts.account_store.WindowsAccountCipher.open',return_value=b'fixture') as opened:
            self.assertEqual(request_key('tebb-dpapi-v1:YQ=='),'fixture')
            opened.assert_called_once_with(b'a')
        with self.assertRaises(ModelCredentialError):
            request_key('tebb-dpapi-v1:not-base64!')
        self.assertEqual(request_key('old-plain-key'),'old-plain-key')
