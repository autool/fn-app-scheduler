"""按公开图标目录查找 Docker 图标，只在界面请求时访问上游。"""

import json
import re
import threading
import time
from collections import OrderedDict, defaultdict
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")
GENERIC = {"app", "api", "server", "web", "worker", "backend", "frontend", "agent", "core", "docker"}
UPSTREAM = "https://raw.githubusercontent.com/"
PROVIDERS = (
    ("homarr-labs/dashboard-icons/main/", "metadata.json"),
    ("selfhst/icons/main/", "index-consolidated.json"),
)
MAX_INDEX = 3 * 1024 * 1024
MAX_IMAGE = 384 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_resource(path, limit):
    # path 只由固定的公开仓库地址以及目录中已验证的资源名称构成。
    request = Request(UPSTREAM + path, headers={"User-Agent": "fn-app-scheduler-icon-lookup"})
    try:
        with build_opener(NoRedirect).open(request, timeout=4) as response:
            data = response.read(limit + 1)
            return data if len(data) <= limit else None
    except (URLError, OSError, ValueError):
        return None


def normalize(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def public_index(data, provider):
    if provider == 0:
        if not isinstance(data, dict):
            raise ValueError("Invalid Dashboard Icons index")
        records = ((key, info.get("aliases", [])) for key, info in data.items() if isinstance(info, dict))
    else:
        if not isinstance(data, list):
            raise ValueError("Invalid selfh.st index")
        records = ((row[1], [row[0]]) for row in data
                   if isinstance(row, list) and len(row) >= 5 and row[4] == "Y")
    exact = {}
    aliases = defaultdict(set)
    for slug, names in records:
        if not isinstance(slug, str) or not SLUG.fullmatch(slug) or slug in GENERIC:
            continue
        exact[slug] = slug
        for name in names if isinstance(names, list) else ():
            key = normalize(name)
            if SLUG.fullmatch(key) and key not in GENERIC:
                aliases[key].add(slug)
    return {key: next(iter(values)) for key, values in aliases.items() if len(values) == 1} | exact


def image_type(data):
    if not data:
        return None
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


class ContainerIcons:
    def __init__(self, fetch=fetch_resource, clock=time.monotonic):
        self.fetch = fetch
        self.clock = clock
        self.indexes = {}
        self.icons = OrderedDict()
        self.index_lock = threading.Lock()
        self.cache_lock = threading.Lock()
        self.downloads = threading.BoundedSemaphore(4)
        self.keys = [threading.Lock() for _ in range(16)]

    def index(self, provider):
        with self.index_lock:
            expires, result = self.indexes.get(provider, (0, {}))
            if expires > self.clock():
                return result
            prefix, file = PROVIDERS[provider]
            data = self.fetch(prefix + file, MAX_INDEX)
            ttl = 24 * 3600
            try:
                if not data:
                    raise ValueError("No catalogue data")
                result = public_index(json.loads(data), provider)
            except (ValueError, RecursionError):
                ttl = 60
            self.indexes[provider] = (self.clock() + ttl, result)
            return result

    def resolve(self, slug):
        if not SLUG.fullmatch(slug) or slug in GENERIC:
            return None
        # 同一应用的并发请求共用缓存，避免重复向图标库下载。
        with self.keys[hash(slug) % len(self.keys)]:
            with self.cache_lock:
                cached = self.icons.get(slug)
                if cached and cached[0] > self.clock():
                    self.icons.move_to_end(slug)
                    return cached[1]
            with self.downloads:
                result = self.lookup(slug)
            with self.cache_lock:
                self.icons[slug] = (self.clock() + (7 * 86400 if result else 10 * 60), result)
                self.icons.move_to_end(slug)
                while len(self.icons) > 128:
                    self.icons.popitem(last=False)
            return result

    def lookup(self, slug):
        for provider, (prefix, _) in enumerate(PROVIDERS):
            name = self.index(provider).get(slug)
            if not name:
                continue
            for suffix in ("webp", "png"):
                data = self.fetch(f"{prefix}{suffix}/{name}.{suffix}", MAX_IMAGE)
                if mime := image_type(data):
                    return data, mime
        return None
