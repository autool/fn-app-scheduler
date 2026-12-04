import type { Target } from "./plan";
import catalog from "./docker-icon-catalog.json" with { type: "json" };

const presets = {
  "actual-budget": ["actual-server", "actualbudget"],
  "adguard-home": ["adguardhome"],
  alist: [],
  audiobookshelf: [],
  bazarr: [],
  beszel: ["beszel-agent"],
  caddy: ["caddy-docker-proxy"],
  certd: ["certd-slim"],
  dockge: [],
  docker: [],
  dozzle: [],
  elasticsearch: [],
  emby: ["embyserver", "emby-server"],
  filebrowser: ["file-browser", "filebrowser-quantum"],
  forgejo: ["forgejo-runner"],
  frigate: [],
  gitea: ["gitea-rootless", "act-runner"],
  gitlab: ["gitlab-ce", "gitlab-ee", "gitlab-runner"],
  gluetun: [],
  grafana: ["grafana-oss", "grafana-enterprise"],
  headscale: [],
  "home-assistant": ["homeassistant", "home-assistant-core"],
  homebox: [],
  homebridge: [],
  homepage: [],
  ikuai: ["ikuaios"],
  immich: ["immich-server", "immich-machine-learning", "immich-web"],
  influxdb: [],
  "it-tools": [],
  jellyfin: [],
  kavita: [],
  komga: [],
  lucky: [],
  mariadb: [],
  metube: [],
  minio: ["minio-server"],
  mongodb: ["mongo"],
  mosquitto: ["eclipse-mosquitto"],
  "movie-pilot": ["moviepilot", "moviepilot-v2", "movie-pilot-v2"],
  mysql: ["mysql-server"],
  n8n: [],
  navidrome: [],
  "node-red": ["nodered"],
  nextcloud: ["nextcloud-aio-mastercontainer"],
  "nginx-proxy-manager": ["npmplus"],
  nginx: [],
  ollama: [],
  "open-webui": ["openwebui"],
  openlist: [],
  "paperless-ngx": ["paperless"],
  "pi-hole": ["pihole"],
  plex: ["plex-media-server", "plexmediaserver", "pms-docker"],
  portainer: ["portainer-ce", "portainer-ee", "portainer-agent"],
  postgresql: ["postgres", "postgis"],
  prowlarr: [],
  qbittorrent: ["q-bittorrent", "qbittorrent-nox"],
  qinglong: [],
  rabbitmq: [],
  radarr: [],
  redis: ["redis-stack", "redis-stack-server"],
  rustdesk: ["rustdesk-server", "rustdesk-server-pro", "hbbr", "hbbs"],
  seafile: ["seafile-mc", "seafile-pro-mc", "seafile-server"],
  siyuan: ["siyuan-note"],
  sonarr: [],
  "stirling-pdf": ["s-pdf"],
  syncthing: [],
  tailscale: [],
  traefik: [],
  transmission: [],
  "uptime-kuma": [],
  valkey: [],
  vaultwarden: ["bitwardenrs"],
  watchtower: ["containrrr-watchtower"],
  wireguard: ["wg-easy"],
  zabbix: ["zabbix-server", "zabbix-server-mysql", "zabbix-server-pgsql", "zabbix-agent", "zabbix-agent2"],
  zerotier: ["zerotier-one"],
} as const;

type Preset = keyof typeof presets;
const aliases = new Map<string, string>();
for (const preset of Object.keys(presets) as Preset[]) {
  for (const name of [preset, ...presets[preset]]) aliases.set(name, preset);
}
const catalogNames = new Map(Object.entries(catalog.names));
const catalogImages = new Map(Object.entries(catalog.images));
const catalogLegacyIcons = new Map(Object.entries(catalog.legacy));

function normalizeName(name: string) {
  return name.toLowerCase().replaceAll(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

function fromName(name: string) {
  return aliases.get(name) ?? catalogNames.get(name);
}

function imageReference(image: string) {
  const reference = image.trim().toLowerCase().split("@", 1)[0];
  if (!reference || reference.startsWith("sha256:")) return [];
  const parts = reference.split("/");
  parts[parts.length - 1] = parts[parts.length - 1].split(":", 1)[0];
  return parts;
}

function fromImage(image: string) {
  // 只从最后一段去掉标签，保留 registry 的端口和真实命名空间。
  const parts = imageReference(image);
  const leaf = parts.at(-1);
  if (!leaf) return undefined;
  const direct = catalogImages.get(parts.join("/"));
  if (direct) return direct;
  if (parts.length > 2) {
    const mirrored = catalogImages.get(parts.slice(-2).join("/"));
    if (mirrored) return mirrored;
  }
  const name = normalizeName(leaf);
  return fromName(name) ?? fromName(name.replace(/-(?:amd64|arm64|aarch64|armv7)$/, ""));
}

export function containerIconName(target: Target): string {
  const image = fromImage(target.image ?? "");
  if (image) return image;
  const name = normalizeName(target.id);
  const service = name.replace(/-\d+$/, "");
  const direct = fromName(name) ?? fromName(service);
  if (direct) return direct;
  if (service !== name) {
    // Compose 可在服务名之前加项目名，在末尾加实例编号。优先匹配较长的后缀。
    const parts = service.split("-");
    for (let index = 1; index < parts.length; index++) {
      const match = fromName(parts.slice(index).join("-"));
      if (match) return match;
    }
  }
  return "docker";
}

export function containerIconLookupName(target: Target): string | undefined {
  // 只向本机提交镜像短名，仓库地址、标签和容器名称不会发送给外部。
  const leaf = imageReference(target.image ?? "").at(-1) ?? "";
  const name = normalizeName(leaf).replace(/-(?:amd64|arm64|aarch64|armv7)$/, "");
  return /^[a-z0-9][a-z0-9-]{1,63}$/.test(name) ? name : undefined;
}

export function presetIcon(name: string) {
  const oldIcon = catalogLegacyIcons.get(name) ?? (Object.hasOwn(presets, name) ? name : undefined);
  return oldIcon ? "/app/fn-app-scheduler/icons/docker/" + oldIcon + ".png"
    : "/app/fn-app-scheduler/icons/docker-catalog/" + name + ".webp";
}
