#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import unittest

from botpy.protocol.auth import TokenManager
from botpy.protocol.errors import AuthenticationError
from botpy.robot import Token


class _FakeTokenResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}

    @property
    def text(self):
        if self._payload is None:
            return ""
        if isinstance(self._payload, str):
            return self._payload
        return json.dumps(self._payload)


class _FakeTokenSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.is_closed = False

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


class MyTestCase(unittest.TestCase):
    def test_something(self):
        token = Token("123", "123")
        self.assertEqual(token.app_id, "123")
        self.assertEqual(token.secret, "123")


class TokenManagerBusinessErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_200_business_error_populates_authentication_error_code(self):
        cases = (
            (100001, "Too many requests"),
            (10004, "机器人不存在"),
            (100007, "appid invalid"),
            (100016, "invalid appid or secret"),
        )
        for code, message in cases:
            with self.subTest(code=code):
                session = _FakeTokenSession(
                    [
                        _FakeTokenResponse(
                            status=200,
                            payload={"code": code, "message": message},
                            headers={"X-Tps-trace-Id": f"trace-{code}"},
                        )
                    ]
                )
                manager = TokenManager("app", "secret", session=session, max_retries=2)
                with self.assertRaises(AuthenticationError) as caught:
                    await manager.get_access_token()

                error = caught.exception
                self.assertEqual(200, error.status)
                self.assertEqual(code, error.code)
                self.assertEqual(message, error.message)
                self.assertEqual(f"trace-{code}", error.trace_id)
                self.assertEqual("POST", error.method)
                self.assertEqual("https://api.bot.qq.com/app/getAppAccessToken", error.url)
                self.assertEqual({"code": code, "message": message}, error.response)
                self.assertEqual(1, len(session.calls))

    async def test_http_200_code_zero_returns_token(self):
        session = _FakeTokenSession(
            [_FakeTokenResponse(status=200, payload={"code": 0, "access_token": "tok-1", "expires_in": "7200"})]
        )
        manager = TokenManager("app", "secret", session=session)

        token = await manager.get_access_token()

        self.assertEqual("tok-1", token)

    async def test_http_200_business_error_reads_body_trace_id_fallback(self):
        session = _FakeTokenSession(
            [
                _FakeTokenResponse(
                    status=200,
                    payload={"err_code": 100007, "msg": "appid invalid", "trace_id": "body-trace"},
                )
            ]
        )
        manager = TokenManager("app", "secret", session=session)

        with self.assertRaises(AuthenticationError) as caught:
            await manager.get_access_token()

        self.assertEqual(100007, caught.exception.code)
        self.assertEqual("appid invalid", caught.exception.message)
        self.assertEqual("body-trace", caught.exception.trace_id)


if __name__ == "__main__":
    unittest.main()
