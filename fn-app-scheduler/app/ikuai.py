"""通过爱快本地 v4 API 读取和启停已存在的端口映射。"""

import hashlib
import http.client
import ipaddress
import json
import re
import ssl
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit


RULES_PATH = "/api/v4.0/network/dnat/rules"
PRIVATE_NETWORKS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))
RULE_ID = re.compile(r"[0-9]{1,20}")
TARGET_ID = re.compile(r"ik-([0-9a-f]{32})-([0-9]{1,20})")
IDENTITY_FIELDS = ("interface", "protocol", "wan_port", "lan_addr", "lan_port")
PAGE_SIZE = 50


def endpoint(value):
    """仅接受 NAS 能直接访问的内网管理 IP，可选显式端口。"""
    if not isinstance(value, str) or len(value) > 240:
        raise ValueError("请输入爱快的内网管理地址")
    value = value.strip()
    if not value or any(char.isspace() for char in value):
        raise ValueError("请输入爱快的内网管理地址")
    try:
        parsed = urlsplit(value if "://" in value else "http://" + value)
        address = ipaddress.ip_address(parsed.hostname or "")
        port = parsed.port
    except ValueError:
        raise ValueError("请输入有效的内网 IP 地址和端口") from None
    if (parsed.scheme not in ("http", "https") or parsed.username is not None or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment or port == 0 or (address.version == 6 and address.scope_id)):
        raise ValueError("爱快地址只能包含协议、内网 IP 和端口")
    if not any(address in network for network in PRIVATE_NETWORKS):
        raise ValueError("爱快地址必须是内网 IP")
    host = f"[{address}]" if address.version == 6 else str(address)
    default_port = 443 if parsed.scheme == "https" else 80
    return f"{parsed.scheme}://{host}" + (f":{port}" if port is not None and port != default_port else "")


def rule_id(rule):
    value = rule.get("id")
    if type(value) not in (int, str) or not RULE_ID.fullmatch(str(value)):
        raise ValueError("爱快返回了无法识别的端口映射 ID")
    return str(value)


def enabled_state(rule):
    value = rule.get("enabled")
    if value in ("yes", True, "1"):
        return True
    if value in ("no", False, "0"):
        return False
    raise ValueError("爱快返回了无法识别的端口映射状态")


@dataclass(frozen=True, repr=False)
class Ikuai:
    url: str
    token: str
    tls_insecure: bool = False

    def request(self, method, path, body=None):
        parsed = urlsplit(self.url)
        if parsed.scheme == "https":
            context = ssl.create_default_context()
            if self.tls_insecure:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            connection = http.client.HTTPSConnection(parsed.hostname, parsed.port, timeout=5, context=context)
        else:
            connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
            with connection.getresponse() as response:
                if response.status in (401, 403):
                    raise ValueError("爱快拒绝访问，请检查 API Key 和端口映射权限")
                if response.status == 404:
                    raise ValueError("爱快接口或规则不存在，请检查固件版本并刷新规则")
                if not 200 <= response.status < 300:
                    raise ValueError(f"爱快返回 HTTP {response.status}")
                if response.status == 204 and method == "PATCH":
                    return None
                raw = response.read(1024 * 1024 + 1)
        except ssl.SSLCertVerificationError:
            raise ValueError("爱快 HTTPS 证书校验失败。确认内网地址后，可启用「允许自签名证书」") from None
        except (OSError, http.client.HTTPException):
            raise ValueError("无法连接爱快，请检查内网地址、网络和 HTTPS 证书") from None
        finally:
            connection.close()
        if len(raw) > 1024 * 1024:
            raise ValueError("爱快返回的数据过大")
        try:
            reply = json.loads(raw)
        except (ValueError, RecursionError):
            raise ValueError("爱快接口未返回有效的 JSON，请检查是否支持本地 v4 API") from None
        if not isinstance(reply, dict):
            raise ValueError("无法识别爱快接口返回")
        code = reply.get("code", 0)
        if code not in (0, "0", 20000, "20000"):
            raise ValueError("爱快拒绝操作，请检查 API Key、规则和权限")
        payload = reply.get("data")
        return reply.get("results", reply) if payload is None else payload

    def rules_page(self, page=1):
        query = urlencode({"page": page, "limit": PAGE_SIZE})
        payload = self.request("GET", f"{RULES_PATH}?{query}")
        total = None
        if isinstance(payload, dict):
            total = payload.get("total", payload.get("count"))
            payload = payload.get("data", payload.get("results", payload.get("list")))
        if not isinstance(payload, list) or any(not isinstance(rule, dict) for rule in payload):
            raise ValueError("无法识别爱快返回的端口映射列表")
        return payload, total if type(total) is int and total >= 0 else None

    def target(self, rule):
        identity = json.dumps([self.url, *(str(rule.get(key, "")) for key in IDENTITY_FIELDS)], ensure_ascii=False)
        fingerprint = hashlib.sha256(identity.encode()).hexdigest()[:32]
        rule_key = rule_id(rule)
        name = rule.get("tagname")
        label = name.strip()[:100] if isinstance(name, str) and name.strip() else f"端口映射 {rule_key}"
        detail = f"{rule.get('protocol', '')} {rule.get('wan_port', '')} → {rule.get('lan_addr', '')}:{rule.get('lan_port', '')}"
        return {"id": f"ik-{fingerprint}-{rule_key}", "label": label, "detail": detail[:160],
                "state": "enabled" if enabled_state(rule) else "disabled"}

    def targets(self):
        items, seen = [], set()
        for number in range(1, 21):
            rules, total = self.rules_page(number)
            for rule in rules:
                key = rule_id(rule)
                if key in seen:
                    raise ValueError("爱快端口映射列表发生变化，请刷新")
                seen.add(key)
                items.append(self.target(rule))
            if not rules or (len(items) >= total if total is not None else len(rules) < PAGE_SIZE):
                return items
        raise ValueError("爱快端口映射列表超过 1000 条")

    def set_rule(self, target, enabled):
        match = TARGET_ID.fullmatch(target)
        if not match:
            raise ValueError("爱快端口映射标识无效")
        path = f"{RULES_PATH}/{match[2]}"

        def read_rule():
            rule = self.request("GET", path)
            if isinstance(rule, dict) and isinstance(rule.get("data"), list):
                rule = rule["data"]
            if isinstance(rule, list) and len(rule) == 1:
                rule = rule[0]
            if not isinstance(rule, dict) or self.target(rule)["id"] != target:
                raise ValueError("爱快端口映射已变化，请重新选择规则")
            return rule

        rule = read_rule()
        if enabled_state(rule) == enabled:
            return "端口映射已启用，未重复启用" if enabled else "端口映射已停用，未重复停用"
        self.request("PATCH", path, {"enabled": "yes" if enabled else "no"})
        rule = read_rule()
        if enabled_state(rule) != enabled:
            raise ValueError("爱快未确认端口映射已切换")
        return ("已启用 " if enabled else "已停用 ") + self.target(rule)["label"]


def configuration(data, saved=None):
    url = endpoint(data.get("url"))
    same_device = saved is not None and saved.url == url
    tls_insecure = data.get("tls_insecure", bool(same_device and saved.tls_insecure))
    if type(tls_insecure) is not bool or (tls_insecure and not url.startswith("https://")):
        raise ValueError("只有爱快 HTTPS 连接可以启用自签名证书选项")
    token = data.get("token", "")
    if token == "" and same_device:
        token = saved.token
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,4096}", token.strip()):
        raise ValueError("请输入有效的爱快 API Key")
    return Ikuai(url, token.strip(), tls_insecure)
