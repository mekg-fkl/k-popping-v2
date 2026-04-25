import argparse
import json
import os
import sys
import time

import requests


DEFAULT_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_EDITING_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
DEFAULT_ENV_FILE = "/home/node/app/.env"


def load_payload(raw_payload):
    try:
        payload = json.loads(raw_payload)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON payload: {exc}") from exc

    if not isinstance(payload, dict):
        raise ValueError("Payload must be a JSON object")
    return payload


def build_session(api_key):
    session = requests.Session()
    session.headers.update(
        {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
    )
    return session


def read_env_file(path):
    if not os.path.exists(path):
        return {}

    values = {}
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def resolve_env_value(env_name, env_file_values, fallback_env_name=""):
    value = os.getenv(env_name, "").strip() or env_file_values.get(env_name, "").strip()
    if value:
        return value
    if fallback_env_name:
        return os.getenv(fallback_env_name, "").strip() or env_file_values.get(fallback_env_name, "").strip()
    return ""


def resolve_base_url(base_url_env_name, env_file_values):
    fallback_env_name = "DEEPSEEK_BASE_URL" if base_url_env_name != "DEEPSEEK_BASE_URL" else ""
    url = resolve_env_value(base_url_env_name, env_file_values, fallback_env_name=fallback_env_name)
    if url:
        return url
    if base_url_env_name == "EDITING_LLM_BASE_URL":
        return DEFAULT_EDITING_URL
    return DEFAULT_URL


def request_with_retry(session, url, payload, timeout, retries):
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            response = session.post(url, json=payload, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            last_error = exc
            if attempt == retries:
                break
            time.sleep(min(attempt, 3))
    raise last_error


def emit_error(payload, soft_fail):
    message = json.dumps(payload, ensure_ascii=False)
    if soft_fail:
        print(message)
        return 0
    print(message, file=sys.stderr)
    return 1


def main():
    parser = argparse.ArgumentParser(description="Call OpenAI-compatible Chat Completions")
    parser.add_argument("--payload", required=True, help="JSON payload for chat completions")
    parser.add_argument("--timeout", type=int, default=90, help="HTTP timeout in seconds")
    parser.add_argument("--retries", type=int, default=3, help="Retry attempts on transient failures")
    parser.add_argument("--api-key-env", default="DEEPSEEK_API_KEY", help="Environment variable name for API key")
    parser.add_argument("--base-url-env", default="DEEPSEEK_BASE_URL", help="Environment variable name for base URL")
    parser.add_argument("--env-file", default=os.getenv("DEEPSEEK_ENV_FILE", DEFAULT_ENV_FILE), help="Environment file path")
    parser.add_argument("--soft-fail", action="store_true", help="Print structured error JSON to stdout instead of exiting non-zero")
    args = parser.parse_args()

    env_file_values = read_env_file(args.env_file)
    fallback_api_key = "DEEPSEEK_API_KEY" if args.api_key_env != "DEEPSEEK_API_KEY" else ""
    api_key = resolve_env_value(args.api_key_env, env_file_values, fallback_env_name=fallback_api_key)
    if not api_key:
        sys.exit(
            emit_error(
                {
                    "status": "config_error",
                    "message": f"{args.api_key_env} is not set",
                    "api_key_env": args.api_key_env,
                },
                args.soft_fail,
            )
        )

    payload = load_payload(args.payload)
    url = resolve_base_url(args.base_url_env, env_file_values)

    try:
        session = build_session(api_key)
        result = request_with_retry(session, url, payload, args.timeout, args.retries)
    except requests.HTTPError as exc:
        response = exc.response
        details = {
            "status": "http_error",
            "status_code": response.status_code if response is not None else None,
            "response_text": response.text if response is not None else str(exc),
        }
        sys.exit(emit_error(details, args.soft_fail))
    except Exception as exc:
        sys.exit(
            emit_error(
                {
                    "status": "runtime_error",
                    "error_type": type(exc).__name__,
                    "message": str(exc),
                },
                args.soft_fail,
            )
        )

    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
