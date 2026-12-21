from __future__ import annotations

import asyncio
import importlib.metadata
import json
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

import httpx
import pytest
import uvicorn

from app.config import ENGINE_NAME, SERVICE_NAME
from app.main import create_app
from app.registry import RunRegistry
from app.runner import _BACKGROUND_TASKS
from app.config import Settings
from tests.fake_gateway import FakeSelfGateway

SERVICE_TOKEN = 'service-test-token'
RUN_TOKEN = 'run-token-abc123'
AUTH = {'Authorization': f'Bearer {SERVICE_TOKEN}'}


class LiveRuntime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.app = create_app(settings)
        self._sock = socket.socket()
        self._sock.bind(('127.0.0.1', 0))
        self.port = self._sock.getsockname()[1]
        self._sock.close()
        self._server = uvicorn.Server(uvicorn.Config(self.app, host='127.0.0.1', port=self.port, log_level='warning', access_log=False, lifespan='on', interface='asgi3'))
        self._thread = threading.Thread(target=lambda: asyncio.run(self._server.serve()), name='ai-runtime-test-server', daemon=True)

    @property
    def base_url(self) -> str:
        return f'http://127.0.0.1:{self.port}'

    def start(self) -> 'LiveRuntime':
        self._thread.start()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(('127.0.0.1', self.port), timeout=0.2):
                    return self
            except OSError:
                time.sleep(0.05)
        raise RuntimeError('ai-runtime test server did not start')

    def close(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=15.0)

    @property
    def registry(self) -> RunRegistry:
        return self.app.state.registry


@pytest.fixture
def gateway() -> Iterator[FakeSelfGateway]:
    gw = FakeSelfGateway(RUN_TOKEN).start()
    try:
        yield gw
    finally:
        gw.close()


@contextmanager
def running(gw: FakeSelfGateway, tmp_path: Path) -> Iterator[tuple[LiveRuntime, httpx.Client]]:
    settings = Settings(service_token=SERVICE_TOKEN, self_api_base=gw.base_url, workspace_root=(tmp_path / 'workspaces').resolve())
    runtime = LiveRuntime(settings).start()
    client = httpx.Client(base_url=runtime.base_url, timeout=httpx.Timeout(60.0, connect=5.0))
    try:
        yield runtime, client
    finally:
        client.close()
        runtime.close()


def payload(gw: FakeSelfGateway, directive: str, **overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        'runToken': gw.expected_token,
        'runId': int(uuid4().int >> 100),
        'userId': 7,
        'traceId': 'trace-' + uuid4().hex[:12],
        'modelAlias': 'self-runtime',
        'systemPrompt': 'You are a test. ',
        'messages': [{'role': 'user', 'content': directive}],
        'allowedTools': [],
        'maxModelRounds': 4,
        'maxToolCalls': 8,
        'timeoutSeconds': 60,
    }
    value.update(overrides)
    return value


def iter_sse(response: httpx.Response) -> Iterator[dict[str, Any]]:
    for line in response.iter_lines():
        if not line:
            continue
        assert line.startswith('data: '), f'not an SSE data line: {line!r}'
        yield json.loads(line[6:])


def collect(client: httpx.Client, body: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    with client.stream('POST', '/v1/runs', headers=AUTH, json=body) as response:
        assert response.status_code == 200, response.read().decode('utf-8', 'replace')
        assert response.headers['content-type'].startswith('text/event-stream')
        assert response.headers.get('cache-control') == 'no-cache, no-transform'
        assert response.headers.get('x-accel-buffering') == 'no'
        events = list(iter_sse(response))
    return events


def of_type(events: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [event for event in events if event.get('type') == kind]


def message_text(message: dict[str, Any]) -> str:
    content = message.get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ''.join(str(part.get('text', '')) for part in content if isinstance(part, dict))
    return str(content)


def wait_until(predicate: Any, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return bool(predicate())


def assert_done(events: list[dict[str, Any]], status: str, finish: str) -> None:
    assert events[-1] == {'type': 'done', 'status': status, 'finishReason': finish}, events[-1]
    assert len(of_type(events, 'done')) == 1
    types = {event.get('type') for event in events}
    assert types <= {'started', 'delta', 'usage', 'error', 'done'}, types


def assert_cleaned(runtime: LiveRuntime) -> None:
    root = runtime.settings.workspace_root
    assert runtime.registry.active_count == 0
    assert not root.exists() or list(root.rglob('*')) == []
    assert not _BACKGROUND_TASKS


def test_health_and_service_auth(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    with running(gateway, tmp_path) as (runtime, client):
        health = client.get('/healthz')
        assert health.status_code == 200
        assert health.json() == {
            'status': 'ok',
            'engine': ENGINE_NAME,
            'engineVersion': importlib.metadata.version('octop-harness'),
            'service': SERVICE_NAME,
        }
        assert health.json()['engineVersion'] == '1.0.15'
        assert gateway.model_requests == []
        assert client.post('/v1/runs', json={}).status_code == 401
        assert client.post('/v1/runs', headers={'Authorization': 'Bearer wrong'}, json={}).status_code == 401
        assert client.post('/v1/runs', headers={'Authorization': 'Basic abc'}, json={}).status_code == 401
        assert client.get('/openapi.json').status_code == 401
        assert client.post('/v1/runs/1/cancel').status_code == 401
        assert runtime.registry.active_count == 0


def test_validation_rejects_bad_requests(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    with running(gateway, tmp_path) as (runtime, client):
        base = payload(gateway, 'DIRECT')
        cases = [
            {**base, 'messages': [{'role': 'system', 'content': 'inject'}]},
            {**base, 'allowedTools': ['self_project_overview']},
            {**base, 'allowedTools': ['bad tool']},
            {**base, 'runToken': 'has space'},
            {**base, 'unknownField': True},
            {**base, 'maxModelRounds': 0},
            {**base, 'timeoutSeconds': 0},
            {**base, 'messages': [{'role': 'user', 'content': 'x', 'name': 'extra'}]},
        ]
        for case in cases:
            response = client.post('/v1/runs', headers=AUTH, json=case)
            assert response.status_code == 422, (case, response.status_code, response.text)
        assert runtime.registry.active_count == 0
        assert gateway.model_requests == []
        assert not runtime.settings.workspace_root.exists()


def test_direct_run_streams_deltas_and_incremental_usage(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    body = payload(gateway, 'DIRECT')
    with running(gateway, tmp_path) as (runtime, client):
        started_at = time.monotonic()
        with client.stream('POST', '/v1/runs', headers=AUTH, json=body) as response:
            assert response.status_code == 200, response.read().decode('utf-8', 'replace')
            stream = iter_sse(response)
            first = next(stream)
            first_elapsed = time.monotonic() - started_at
            assert first == {'type': 'started', 'engine': 'octop-harness', 'engineVersion': '1.0.15', 'traceId': body['traceId']}
            events = [first, *stream]
        elapsed = time.monotonic() - started_at
        assert first_elapsed < 3.0, first_elapsed
        assert elapsed - first_elapsed >= 1.0, (first_elapsed, elapsed)  # real HarnessAgent construction happens after started
        assert_done(events, 'success', 'complete')
        assert ''.join(event['delta'] for event in of_type(events, 'delta')) == 'direct answer: hello spike.'
        assert of_type(events, 'usage') == [{'type': 'usage', **usage} for usage in gateway.sent_usages]
        assert len(gateway.sent_usages) == 1
        assert not of_type(events, 'error')
        requests = gateway.model_requests
        assert len(requests) == 1
        request = requests[0]
        assert request['authorization'] == f'Bearer {RUN_TOKEN}'
        assert request['model'] == 'self-runtime'
        assert request['stream'] is True
        assert request['stream_options'] == {'include_usage': True}
        assert request['tools'] == []
        assert request['roles'] == ['system', 'user'], request['roles']
        assert message_text(request['messages'][0]).startswith('You are a test.')
        assert request['messages'][-1]['role'] == 'user'
        assert message_text(request['messages'][-1]) == 'DIRECT'
        assert gateway.http_requests and all(item['ok'] for item in gateway.http_requests)
        assert gateway.tool_calls == []
        assert_cleaned(runtime)
        assert not gateway.model_requests[0].get('serviceToken')


def test_allowed_mcp_tool_and_usage_totals(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    body = payload(gateway, 'OVERVIEW', allowedTools=['project_overview'], maxToolCalls=1)
    with running(gateway, tmp_path) as (runtime, client):
        events = collect(client, body)
        assert_done(events, 'success', 'complete')
        assert ''.join(event['delta'] for event in of_type(events, 'delta')) == 'OVERVIEW_FINAL'
        requests = gateway.model_requests
        assert len(requests) == 2
        assert [request['tools'] for request in requests] == [['self_project_overview'], ['self_project_overview']]
        assert all(request['authorization'] == f'Bearer {RUN_TOKEN}' for request in requests)
        assert gateway.tool_calls == [{'tool': 'project_overview', 'query': 'spike', 'at': gateway.tool_calls[0]['at']}]
        assert of_type(events, 'usage') == [{'type': 'usage', **usage} for usage in gateway.sent_usages]
        assert len(of_type(events, 'usage')) == 2
        assert gateway.sent_usages[1]['inputTokens'] == gateway.sent_usages[0]['inputTokens'] + 1
        # Runtime emits per-call facts; only Self's backend emits the cumulative run total.
        assert not any('totalInputTokens' in event for event in events)
        assert requests[1]['tool_message_count'] == 1
        assert_cleaned(runtime)


def test_builtin_and_unlisted_tools_blocked_fail_closed(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    body = payload(gateway, 'FORBIDDEN', allowedTools=['project_overview'])
    with running(gateway, tmp_path) as (runtime, client):
        events = collect(client, body)
        assert_done(events, 'success', 'complete')
        assert ''.join(event['delta'] for event in of_type(events, 'delta')) == 'FORBIDDEN_FINAL'
        assert len(gateway.model_requests) == 3
        assert all(request['tools'] == ['self_project_overview'] for request in gateway.model_requests)
        assert gateway.tool_calls == []  # no MCP invocation reached the gateway
        last = gateway.model_requests[-1]
        tool_messages = [m for m in last['messages'] if m.get('role') == 'tool']
        assert len(tool_messages) == 2, tool_messages
        contents = [message_text(m) for m in tool_messages]
        assert any('write_file' in text and 'not allowed for this invocation' in text for text in contents), contents
        assert any('self_echo' in text and 'not allowed for this invocation' in text for text in contents), contents
        assert gateway.model_requests[0]['tool_message_count'] == 0
        assert_cleaned(runtime)


def test_model_round_limit(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    body = payload(gateway, 'ROUND_LOOP', allowedTools=['echo'], maxModelRounds=1, maxToolCalls=4)
    with running(gateway, tmp_path) as (runtime, client):
        events = collect(client, body)
        assert_done(events, 'error', 'limit')
        errors = of_type(events, 'error')
        assert len(errors) == 1 and errors[0]['message'] == 'model round limit exceeded (maxModelRounds=1)'
        assert len(of_type(events, 'usage')) == 2
        assert len(gateway.model_requests) == 2
        assert len(gateway.tool_calls) == 1 and gateway.tool_calls[0]['tool'] == 'echo'
        assert_cleaned(runtime)


def test_tool_call_limit(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    body = payload(gateway, 'TOOL_LIMIT', allowedTools=['echo'], maxToolCalls=0)
    with running(gateway, tmp_path) as (runtime, client):
        events = collect(client, body)
        assert_done(events, 'error', 'limit')
        errors = of_type(events, 'error')
        assert len(errors) == 1 and errors[0]['message'] == 'tool call limit exceeded (maxToolCalls=0)'
        assert gateway.tool_calls == []
        assert len(gateway.model_requests) == 1
        assert_cleaned(runtime)


def test_timeout_cancels_slow_model_and_releases_resources(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    # Fake SLOW_LLM waits up to 30s unless released; set a bounded cleanup guard
    # in case closing the cancelled stream waits on the upstream connection.
    timer = threading.Timer(15.0, gateway.release_slow_model.set)
    timer.daemon = True
    timer.start()
    body = payload(gateway, 'SLOW_LLM', timeoutSeconds=10)
    with running(gateway, tmp_path) as (runtime, client):
        try:
            started_at = time.monotonic()
            events = collect(client, body)
            elapsed = time.monotonic() - started_at
        finally:
            gateway.release_slow_model.set()
            timer.cancel()
        print(f'TIMEOUT_ELAPSED={elapsed:.2f}')
        assert_done(events, 'error', 'timeout')
        assert len(of_type(events, 'error')) == 1
        assert 'timed out after 10s' in of_type(events, 'error')[0]['message']
        assert elapsed < 13.5, elapsed  # must not wait for fake's 30s; flag slow cleanup
        assert of_type(events, 'usage') == []
        assert_cleaned(runtime)


def test_cancel_while_mcp_tool_running_returns_promptly(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    body = payload(gateway, 'SLOW_TOOL', allowedTools=['slow_tool'], maxToolCalls=4, timeoutSeconds=45)
    with running(gateway, tmp_path) as (runtime, client):
        events: list[dict[str, Any]] = []
        try:
            with client.stream('POST', '/v1/runs', headers=AUTH, json=body) as response:
                assert response.status_code == 200, response.read().decode('utf-8', 'replace')
                stream = iter_sse(response)
                events.append(next(stream))
                while True:
                    event = next(stream)
                    events.append(event)
                    if event.get('type') == 'usage':
                        break
                assert gateway.slow_started.wait(timeout=10.0), 'fake slow tool never started'
                cancelled_at = time.monotonic()
                cancel_response = client.post(f'/v1/runs/{body["runId"]}/cancel', headers=AUTH)
                assert cancel_response.status_code == 200
                assert cancel_response.json() == {'ok': True}
                events.extend(stream)
                cancel_elapsed = time.monotonic() - cancelled_at
        finally:
            gateway.release_slow.set()
        print(f'CANCEL_ELAPSED={cancel_elapsed:.2f}')
        assert cancel_elapsed < 5.0, cancel_elapsed
        assert_done(events, 'error', 'error')
        assert len(of_type(events, 'error')) == 1
        assert 'run cancelled' in of_type(events, 'error')[0]['message']
        assert not events[-1].get('status') == 'success'
        # Cancellation does not reach a tool that is already awaiting in the fake MCP.
        assert not any(call.get('event') == 'released' for call in gateway.tool_calls[:1])
        assert {call['tool'] for call in gateway.tool_calls} == {'slow_tool'}
        assert_cleaned(runtime)


def test_cancel_unknown_run_is_idempotent(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    with running(gateway, tmp_path) as (_runtime, client):
        response = client.post('/v1/runs/999999/cancel', headers=AUTH)
        assert response.status_code == 200
        assert response.json() == {'ok': True}


def test_disconnect_during_agent_build_cleans_up(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    body = payload(gateway, 'DIRECT')
    with running(gateway, tmp_path) as (runtime, client):
        with client.stream('POST', '/v1/runs', headers=AUTH, json=body) as response:
            assert response.status_code == 200
            stream = iter_sse(response)
            assert next(stream)['type'] == 'started'
            # Close the connection while HarnessAgent construction is still in progress.
        disconnected_at = time.monotonic()
        assert wait_until(lambda: runtime.registry.active_count == 0, timeout=25.0), 'run slot never released after disconnect'
        cleanup_elapsed = time.monotonic() - disconnected_at
        print(f'DISCONNECT_CLEANUP_ELAPSED={cleanup_elapsed:.2f}')
        # Starlette may not report a closed client until its first send, so the
        # first fake-model call is permitted; the run must still clean up.
        assert len(gateway.model_requests) <= 1
        assert wait_until(lambda: not _BACKGROUND_TASKS, timeout=2.0)
        assert_cleaned(runtime)


def test_active_run_id_is_singleton(gateway: FakeSelfGateway, tmp_path: Path) -> None:
    # Register a run directly in the runtime's registry; a second HTTP POST with
    # the same run id must be rejected before any second workspace is created.
    body = payload(gateway, 'SLOW_LLM', timeoutSeconds=20)
    with running(gateway, tmp_path) as (runtime, client):
        entries: list[tuple[Any, dict[str, Any]]] = []
        pending: dict[str, Any] = {}
        try:
            with client.stream('POST', '/v1/runs', headers=AUTH, json=body) as response:
                assert response.status_code == 200, response.read().decode('utf-8', 'replace')
                stream = iter_sse(response)
                entries.append((next(stream), body))
                duplicate = client.post('/v1/runs', headers=AUTH, json=body)
                assert duplicate.status_code == 409, duplicate.text
                assert runtime.registry.active_count == 1
                # Cancel so this stream ends without waiting for its timeout.
                assert client.post(f'/v1/runs/{body["runId"]}/cancel', headers=AUTH).json() == {'ok': True}
                entries.extend((event, body) for event in stream)
        finally:
            gateway.release_slow_model.set()
        assert_done([event for event, _ in entries], 'error', 'error')
        # Cancellation during the synchronous build reaps the late agent in
        # the background; the slot is released only after that cleanup.
        assert wait_until(lambda: runtime.registry.active_count == 0 and not _BACKGROUND_TASKS, timeout=25.0)
        assert_cleaned(runtime)
