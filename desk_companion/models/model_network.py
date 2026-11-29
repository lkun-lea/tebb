"""Model-only network policy. Never change the process/system proxy environment."""
import json
import os
import ssl
from urllib.parse import urlsplit

from desk_companion.infrastructure.paths import data_root

DEFAULT = dict(mode='direct', proxy_url='', username='', password='')


def path():
    return data_root() / 'model-network.json'


def validate(raw):
    if not isinstance(raw, dict) or raw.get('mode') not in {'system', 'direct', 'custom'}:
        raise ValueError('请选择系统代理、直连或自定义代理。')
    cfg = {k: raw.get(k, '') for k in DEFAULT}
    if any(not isinstance(v, str) or any(c in v for c in '\r\n') for v in cfg.values()):
        raise ValueError('代理配置格式无效。')
    cfg['proxy_url'] = cfg['proxy_url'].strip().rstrip('/')
    if cfg['proxy_url']:
        try:
            parsed = urlsplit(cfg['proxy_url']); port = parsed.port
            valid = parsed.scheme in {'http', 'https', 'socks5', 'socks5h'} and parsed.hostname and not (
                parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment or any(c.isspace() for c in cfg['proxy_url']))
        except ValueError:
            valid = False
        if not valid:
            raise ValueError('代理地址须为 http://、https:// 或 socks5:// 主机和端口，认证请填单独的账号密码。')
    if cfg['mode'] == 'custom' and not cfg['proxy_url']:
        raise ValueError('自定义代理需要填写地址。')
    return cfg


def load():
    return validate({**DEFAULT, **json.loads(path().read_text('utf-8'))}) if path().exists() else DEFAULT.copy()


def entry_mode(value):
    if value not in ('inherit', 'direct', 'system', 'custom'):
        raise ValueError('请选择有效的模型网络方式。')
    return value


def effective_policy(mode='inherit'):
    mode = entry_mode(mode)
    if mode == 'inherit':
        return load()
    if mode == 'custom':
        return validate({**load(), 'mode': mode})
    return {**DEFAULT, 'mode': mode}


def pi_policy(mode='inherit'):
    """Private Node transport receives the same configured trust roots as HTTPX."""
    import certifi
    from urllib.request import getproxies
    config = effective_policy(mode)
    return {**config, 'ca_file': os.getenv('SSL_CERT_FILE') or certifi.where(),
            'ca_dir': os.getenv('SSL_CERT_DIR'),
            'system_proxies': getproxies() if config['mode'] == 'system' else {}}


def public(cfg=None):
    cfg = load() if cfg is None else cfg
    return {k:v for k,v in cfg.items() if k != 'password'} | dict(has_password=bool(cfg['password']))


def save(payload):
    if not isinstance(payload, dict): raise ValueError('代理配置必须是对象。')
    current = load()
    password = payload.get('password')
    changed = ('proxy_url' in payload and str(payload['proxy_url']).strip().rstrip('/') != current['proxy_url']) or ('username' in payload and payload['username'] != current['username'])
    if payload.get('clear_password') is True or changed and not password: password = ''
    elif not password: password = current['password']
    cfg = validate({**current, **{k:v for k,v in payload.items() if k in DEFAULT}, 'password':password})
    from desk_companion.infrastructure import storage
    storage.atomic_write(path(), cfg)
    return dict(ok=True, **public(cfg))


def _transport_options(cfg):
    import certifi
    import httpx
    kwargs = dict(trust_env=cfg['mode']=='system')
    if cfg['mode'] != 'system':
        # trust_env=False also disables CA environment variables in HTTPX. Preserve
        # explicitly configured trust roots while disabling only proxy discovery.
        kwargs['verify'] = ssl.create_default_context(cafile=os.getenv('SSL_CERT_FILE') or certifi.where(), capath=os.getenv('SSL_CERT_DIR'))
    if cfg['mode'] == 'custom':
        kwargs['proxy'] = httpx.Proxy(cfg['proxy_url'], auth=(cfg['username'], cfg['password']) if cfg['username'] else None)
    return kwargs


def http_client(timeout=90, policy=None):
    from desk_companion.observability.agent_debug import install
    import httpx
    install()
    cfg = validate(policy) if policy is not None else load()
    client = httpx.Client(timeout=httpx.Timeout(timeout, connect=min(5, timeout)), **_transport_options(cfg))
    client._tebb_network_mode = cfg['mode']
    return client


def async_model_client(timeout):
    import httpx
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False, **_transport_options(load()))


def request_key(value):
    """Resolve a saved Windows-protected key only for an outgoing request."""
    prefix = 'tebb-dpapi-v1:'
    if not value.startswith(prefix):
        return value
    import base64
    from desk_companion.accounts.account_store import WindowsAccountCipher
    try:
        key = WindowsAccountCipher().open(base64.b64decode(value[len(prefix):], validate=True)).decode('utf-8')
        if not key or any(char in key for char in '\r\n'):
            raise ValueError()
        return key
    except Exception:
        raise ModelCredentialError() from None


class ModelCredentialError(RuntimeError):
    public_message = '模型连接未发出：当前 Windows 用户无法解开已保存的密钥，请在该账号的模型设置中重新填写。'

    def __init__(self):
        super().__init__(self.public_message)


def openai_client(api_key, base_url, timeout=90, network_mode='inherit'):
    from openai import OpenAI
    api_key = request_key(api_key)
    client = http_client(timeout, effective_policy(network_mode))
    return OpenAI(api_key=api_key, base_url=base_url, timeout=client.timeout, max_retries=0, http_client=client)
