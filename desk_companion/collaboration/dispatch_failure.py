"""Classify model transport failures without surfacing provider bodies or credentials."""
import ssl

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError


def classify(error):
    """Return a safe explanation and whether replay before any output is appropriate."""
    from atlas.llm import IncompleteResponseError
    if isinstance(error, IncompleteResponseError):
        return "模型响应提前结束，请查看调用记录后重新发送。", False
    status = getattr(error, "status_code", None)
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
    if isinstance(error, (APIStatusError, httpx.HTTPStatusError)):
        if status in (400, 422):
            body = getattr(error, "body", None)
            if isinstance(body, dict) and isinstance(body.get("error"), dict):
                body = body["error"]
            param = body.get("param") if isinstance(body, dict) else None
            if isinstance(param, str) and param.startswith("tools"):
                action = "服务商拒绝了工具定义，请核对当前模型是否支持该工具 schema。"
            elif param in ("temperature", "top_p", "reasoning_effort", "thinking", "max_tokens", "max_completion_tokens"):
                action = f"服务商拒绝参数 {param}，请核对模型能力和生成参数。"
            else:
                action = "服务商拒绝了请求格式，请核对模型标识、接口类型、生成参数及工具支持。"
        elif status in (401, 403):
            action = "请在模型设置中核对密钥、服务地址及该模型的访问权限。"
        elif status == 407:
            action = "代理认证失败，请核对该模型的代理配置。"
        elif status == 404:
            action = "请核对模型标识及服务地址。"
        elif status == 429:
            action = "模型服务限流或额度不足，请核对额度或稍后再试。"
        else:
            action = "请检查模型服务状态后重试。"
        return f"服务返回 HTTP {status}。{action}", status in (502, 503, 504)

    if isinstance(error, (APIConnectionError, httpx.TransportError, TimeoutError)):
        cause = error
        seen = set()
        while cause is not None and id(cause) not in seen:
            seen.add(id(cause))
            if isinstance(cause, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(cause):
                return "TLS 证书校验失败，请核对模型服务地址和受信任证书。", False
            if isinstance(cause, httpx.UnsupportedProtocol):
                return "服务地址的协议不受支持，请核对模型或代理地址。", False
            cause = cause.__cause__ or cause.__context__
        if isinstance(error, (APITimeoutError, httpx.TimeoutException, TimeoutError)):
            return "等待模型响应超时，请检查该模型的网络路由或稍后重试。", True
        return "模型连接中断，请检查该模型的直连或代理设置。", True
    return None
