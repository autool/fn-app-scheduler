import assert from "node:assert/strict";
import { test } from "node:test";
import { containerIconName, presetIcon } from "./target-icons.ts";
import catalog from "./docker-icon-catalog.json" with { type: "json" };

function icon(image: string, id = "custom-instance") {
  return containerIconName({ image, id, label: id });
}

test("matches a NAS catalog image regardless of port, tag, digest and mirror", () => {
  assert.equal(icon("lscr.io/linuxserver/code-server:latest"), "code-server");
  assert.equal(icon("mirror.lan:5000/linuxserver/code-server:stable@sha256:abcdef"), "code-server");
  assert.equal(icon("quay.io/umami-software/umami:latest"), "umami");
  assert.match(presetIcon("code-server"), /\/docker-catalog\/code-server\.webp$/);
});

test("preserves curated image matches and gives known images priority over container names", () => {
  assert.equal(icon("ghcr.io/certd/certd:stable", "my-gitea-1"), "certd");
  assert.equal(icon("registry.lan:5000/rustdesk/rustdesk-server-s6:latest"), "rustdesk");
  assert.equal(icon("docker.io/library/postgres:16"), "postgresql");
  assert.match(presetIcon("certd"), /\/docker\/certd\.png$/);
});

test("uses the PostgreSQL elephant for Postgres and pgvector images", () => {
  for (const image of [
    "postgres:18",
    "pgvector/pgvector:pg18",
    "mirror.lan:5000/pgvector/pgvector:pg16-bookworm",
    "postgis/postgis:17-3.5",
  ]) {
    assert.equal(presetIcon(icon(image, "postgres")), presetIcon("postgresql"), image);
  }
  assert.notEqual(presetIcon(icon("postgrest/postgrest:latest")), presetIcon("postgresql"));
});

test("falls back to a distinctive Compose service name and leaves unknown repositories generic", () => {
  assert.equal(icon("private.local:5000/acme/custom:1", "my-nas-code-server-2"), "code-server");
  assert.equal(icon("unknown.example/acme/server:1", "my-nas-server-1"), "docker");
  assert.equal(icon("sha256:abc123", "custom-instance"), "docker");
});

test("every ranked identifier can select its own packaged icon", () => {
  const identifiers = new Set(Object.values(catalog.names));
  assert.equal(identifiers.size, 1000);
  for (const id of identifiers) {
    assert.equal(icon("private.example/" + id + ":stable"), id);
    assert.match(presetIcon(id), /\/icons\/(?:docker\/[a-z0-9-]+\.png|docker-catalog\/[a-z0-9-]+\.webp)$/);
  }
});
