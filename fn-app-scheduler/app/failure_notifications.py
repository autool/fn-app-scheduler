"""由应用服务发送群机器人通知，执行器不接触 Webhook 凭据。"""

import base64
import datetime as dt
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from http.client import HTTPException
from queue import Full, Queue
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


FEISHU = re.compile(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[A-Za-z0-9_-]{1,128}")
WECOM = re.compile(r"https://qyapi\.weixin\.qq\.com/cgi-bin/webhook/send\?key=[A-Za-z0-9_-]{1,128}")
DINGTALK = re.compile(r"https://oapi\.dingtalk\.com/robot/send\?access_token=[A-Za-z0-9_-]{1,128}")
ACTIONS = {"start": "启动", "stop": "停止", "pull": "拉取镜像", "rebuild": "重建容器", "update": "有更新时重建"}


@dataclass(frozen=True, repr=False)
class Webhook:
    provider: str
    url: str
    secret: str


@dataclass(frozen=True)
class Destination:
    id: int
    name: str
    enabled: bool
    hook: Webhook


def load_webhook(url, secret):
    """验证受支持平台的官方群机器人地址与密钥。"""
    if not isinstance(url, str) or not isinstance(secret, str):
        raise ValueError("请填写有效的机器人配置")
    url, secret = url.strip(), secret.strip()
    if not url and not secret:
        return None
    if len(secret) <= 200 and all(char.isprintable() for char in secret):
        if FEISHU.fullmatch(url):
            return Webhook("feishu", url, secret)
        if DINGTALK.fullmatch(url):
            return Webhook("dingtalk", url, secret)
    if WECOM.fullmatch(url) and not secret:
        return Webhook("wecom", url, "")
    raise ValueError("请填写飞书、钉钉或企业微信的群机器人地址。企业微信无需签名密钥。")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_webhook(hook, text):
    """发送文本并检查机器人返回码，不记录凭据或第三方响应正文。"""
    url = hook.url
    if hook.provider in ("wecom", "dingtalk"):
        payload = {"msgtype": "text", "text": {"content": text}}
        if hook.provider == "dingtalk" and hook.secret:
            timestamp = str(int(time.time() * 1000))
            key = hook.secret.encode()
            message = (timestamp + "\n" + hook.secret).encode()
            signature = base64.b64encode(hmac.new(key, message, hashlib.sha256).digest()).decode()
            url += "&" + urlencode({"timestamp": timestamp, "sign": signature})
    else:
        payload = {"msg_type": "text", "content": {"text": text}}
        if hook.secret:
            timestamp = str(int(time.time()))
            key = (timestamp + "\n" + hook.secret).encode()
            signature = base64.b64encode(hmac.new(key, b"", hashlib.sha256).digest()).decode()
            payload.update(timestamp=timestamp, sign=signature)
    request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode(),
                      headers={"Content-Type": "application/json; charset=utf-8"}, method="POST")
    try:
        with build_opener(ProxyHandler({}), NoRedirect).open(request, timeout=5) as response:
            result = json.loads(response.read(8193))
    except (HTTPException, OSError, ValueError, RecursionError):
        raise ValueError("群机器人连接失败，请检查 Webhook 地址和 NAS 网络") from None
    if not isinstance(result, dict):
        raise ValueError("群机器人返回了无法识别的结果")
    code = result.get("code", result.get("StatusCode")) if hook.provider == "feishu" else result.get("errcode")
    if type(code) is not int or code != 0:
        raise ValueError("群机器人未接受消息，请检查地址和机器人安全设置")


def failure_text(name, step, timestamp):
    """把失败动作和简短的错误原因拼成一条通知。"""
    reason = step["message"]
    reason = re.sub(r"(https?://)[^\s/@]+@", r"\1[隐藏]@", reason, flags=re.I)
    reason = re.sub(r"(https?://[^\s?]+)\?\S+", r"\1?[隐藏]", reason, flags=re.I)
    reason = re.sub(r"(?i)(\b(?:password|secret|token|key)\s*[:=]\s*)\S+", r"\1[隐藏]", reason)
    action = ACTIONS.get(step["action"], step["action"])
    return f"定时启停任务失败\n任务：{name}\n操作：{action} {step['target']}\n时间：{timestamp}\n原因：{reason[-320:] or '执行失败'}"


class FailureNotifications:
    def __init__(self):
        self.pending = Queue(maxsize=32)
        self.last_status = {}

    def status(self, destination):
        previous = self.last_status.get(destination.id)
        return previous[1] if previous and previous[0] == destination.hook else None

    def record(self, destination, ok, message):
        self.last_status[destination.id] = (
            destination.hook, {"ok": ok, "message": message, "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")},
        )

    def offer(self, destinations, text):
        try:
            self.pending.put_nowait((destinations, text))
        except Full:
            for destination in destinations:
                self.record(destination, False, "发送队列已满")

    def send(self, destination, text):
        try:
            send_webhook(destination.hook, text)
        except ValueError as error:
            self.record(destination, False, str(error))
        else:
            self.record(destination, True, "发送成功")

    def work(self, current):
        """等待失败通知。配置已修改的待发消息自动跳过。"""
        while True:
            destinations, text = self.pending.get()
            for destination in destinations:
                if any(item.id == destination.id and item.hook == destination.hook for item in current()):
                    self.send(destination, text)
