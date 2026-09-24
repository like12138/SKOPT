"""OpenAI-compatible Chat Completions and deterministic offline responses."""
import queue
import threading
import json
import os
import socket
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from . import reporting


class ResponseExhausted(Exception):
    pass


def endpoint_url(value):
    value = (value or '').strip().rstrip('/')
    parts = urlsplit(value)
    if parts.scheme not in ('https', 'http') or not parts.netloc or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError('Provide an http(s) endpoint without credentials/query/fragment')
    if not value.endswith('/chat/completions'):
        value += '/chat/completions' if value.endswith('/v1') else '/v1/chat/completions'
    return value


def parse_usage(raw):
    usage = raw or {}
    input_tokens = usage.get('prompt_tokens', usage.get('input_tokens'))
    output_tokens = usage.get('completion_tokens', usage.get('output_tokens'))
    total = usage.get('total_tokens')
    if total is None and input_tokens is not None and output_tokens is not None:
        total = input_tokens + output_tokens
    for value in (input_tokens, output_tokens, total):
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError('Invalid provider token usage')
    return {'input_tokens': input_tokens, 'output_tokens': output_tokens, 'total_tokens': total}


def parse_http_error(exc, secret=None):
    try:
        body = exc.read(8192).decode('utf-8', errors='replace')
    except Exception:
        body = ''
    if secret:
        body = body.replace(secret, '[REDACTED]')
    body = ' '.join(body.split())
    error = None
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            error = parsed.get('error', parsed)
    except (TypeError, ValueError):
        pass
    if not isinstance(error, dict):
        error = {}
    headers = exc.headers or {}
    request_id = next((headers.get(name) for name in ('x-request-id', 'request-id', 'cf-ray')
                       if headers.get(name)), None)
    message = error.get('message')
    if not isinstance(message, str) or not message.strip():
        message = body or getattr(exc, 'reason', None) or 'No response body'
    if secret:
        message = str(message).replace(secret, '[REDACTED]')
    return {
        'status': exc.code,
        'message': ' '.join(str(message).split())[:2000],
        'error_type': str(error.get('type'))[:200] if error.get('type') is not None else None,
        'error_code': str(error.get('code'))[:200] if error.get('code') is not None else None,
        'provider_request_id': str(request_id)[:500] if request_id is not None else None,
        'body': body[:8192],
    }


def format_http_error(details):
    fields = [f'HTTP {details["status"]}']
    for label, key in (('type', 'error_type'), ('code', 'error_code'),
                       ('request_id', 'provider_request_id'), ('message', 'message')):
        if details.get(key):
            fields.append(f'{label}={details[key]}')
    return ' '.join(fields)


class Client:
    def __init__(self, config, state, budget, directory, responses=None):
        self.config, self.state, self.budget, self.directory = config, state, budget, Path(directory)
        self.responses = json.loads(Path(responses).read_text(encoding='utf-8')) if responses else None
        if self.responses is not None and not isinstance(self.responses, list):
            raise ValueError('Offline responses must be a JSON array')

    def complete(self, prompt, request_id, heartbeat, *, prompt_metadata=None):
        prompt_metadata = prompt_metadata or {}
        # Durable journal lets resume recover returned responses before checkpointing.
        journal = self.directory / 'requests'
        journal.mkdir(exist_ok=True)
        record_path = journal / (request_id + '.json')
        if record_path.exists():
            record = json.loads(record_path.read_text(encoding='utf-8'))
            if record['prompt'] != prompt:
                raise ValueError('Pending request prompt changed')
            if record.get('prompt_metadata', {}) != prompt_metadata:
                raise ValueError('Pending request template selection changed')
            return record
        retries = 0
        started = time.monotonic()
        roles = {'initialize': 'initializer', 'implement': 'implementer', 'split': 'splitter'}
        role = roles.get(prompt_metadata.get('phase'), prompt_metadata.get('phase') or 'unknown')
        if prompt_metadata.get('repair'):
            role += ' repair'
        reporting.llm_call(self.directory, role)
        reporting.event(self.directory, 'llm_started', request_id=request_id, prompt_metadata=prompt_metadata)
        while True:
            self.budget.check()
            try:
                if self.responses is not None:
                    index = self.state['llm_calls']
                    if index >= len(self.responses):
                        raise ResponseExhausted('Offline responses exhausted')
                    value = self.responses[index]
                    if isinstance(value, dict) and 'response' in value:
                        response = value['response']
                        usage = parse_usage(value.get('usage'))
                    else:
                        response, usage = value, parse_usage(None)
                    content = response if isinstance(response, str) else json.dumps(response)
                    provider_id = None
                else:
                    if not self.config['model']:
                        raise ValueError('Set SKOPT_MODEL or --model')
                    key = os.environ.get(self.config['api_key_env'])
                    if not key:
                        raise ValueError(f'Set API key environment variable {self.config["api_key_env"]}')
                    endpoint = endpoint_url(self.config['endpoint'])
                    payload = {'model': self.config['model'], 'messages': [{'role': 'user', 'content': prompt}]}
                    if prompt_metadata.get('phase') != 'split':
                        payload['response_format'] = {'type': 'json_object'}
                    req = Request(endpoint, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
                    completed = queue.Queue(maxsize=1)
                    def fetch():
                        try:
                            with urlopen(req, timeout=self.config['api_timeout']) as response:
                                completed.put((True, response.read().decode('utf-8', errors='replace')))
                        except BaseException as exc:
                            completed.put((False, exc))
                    threading.Thread(target=fetch, daemon=True, name='skopt-llm-' + request_id).start()
                    while True:
                        try:
                            success, body = completed.get(timeout=15)
                            if not success:
                                raise body
                            break
                        except queue.Empty:
                            heartbeat('waiting for LLM')
                    try:
                        raw = json.loads(body)
                        if not isinstance(raw, dict):
                            raw = {}
                    except ValueError:
                        raw = {}
                    # Preserve malformed returned responses and their available usage.
                    try:
                        content = raw['choices'][0]['message']['content']
                        if not isinstance(content, str):
                            content = json.dumps({'invalid_provider_response': True})
                    except (KeyError, IndexError, TypeError):
                        content = json.dumps({'invalid_provider_response': True, 'body': body})
                    try:
                        usage = parse_usage(raw.get('usage'))
                    except (TypeError, ValueError):
                        usage = parse_usage(None)
                    provider_id = raw.get('id')
                record = dict(request_id=request_id, prompt=prompt, response=content, usage=usage,
                              prompt_metadata=prompt_metadata,
                              backend='offline' if self.responses is not None else 'endpoint',
                              provider_id=provider_id, retries=retries, elapsed=time.monotonic() - started, time=reporting.now())
                from .persistence import atomic_json
                atomic_json(record_path, record)
                return record
            except HTTPError as exc:
                details = parse_http_error(exc, os.environ.get(self.config['api_key_env']))
                message = format_http_error(details)
                reporting.event(self.directory, 'llm_http_error', request_id=request_id,
                                role=role, **details)
                reporting.emit(self.directory, f'LLM role={role} {message}')
                if exc.code not in (408, 429) and not 500 <= exc.code < 600:
                    raise RuntimeError(message) from None
            except (URLError, TimeoutError, ConnectionError, socket.timeout):
                message = 'Endpoint connection failed or timed out'
            limit = self.config['api_max_retries']
            if limit is not None and retries >= limit:
                raise RuntimeError(f'{message}; retry limit reached')
            retries += 1
            delay = min(2 ** min(retries - 1, 5), 30)
            self.state['counters']['endpoint_retries'] += 1
            reporting.event(self.directory, 'llm_retry', request_id=request_id, retry=retries, delay=delay, error=message)
            reporting.llm_retry(self.directory, role, retries, limit, message)
            heartbeat(f'{message}; retry={retries}, delay={delay}s')
            until = time.monotonic() + delay
            while time.monotonic() < until:
                self.budget.check()
                time.sleep(min(1, max(0, until - time.monotonic())))
