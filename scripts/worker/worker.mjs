const errors = new Set(["ArithmeticError", "AssertionError", "AttributeError",
  "IndexError", "OSError", "RuntimeError", "Other"]);

function valid(data, versions, operations) {
  return data && Object.keys(data).sort().join(",") ===
    "error,fingerprint,operation,schema,version" &&
    data.schema === 1 && versions.includes(data.version) &&
    operations.includes(data.operation) && errors.has(data.error) &&
    typeof data.fingerprint === "string" &&
    /^[a-f0-9]{64}$/.test(data.fingerprint);
}

const reply = status => new Response(null, {
  status, headers: {"Cache-Control": "no-store"},
});

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const project = env.PACKAGE;
    if (url.pathname !== `/v1/${project}` || url.search) return reply(404);
    if (request.method !== "POST") return new Response(null, {
      status: 405, headers: {"Allow": "POST", "Cache-Control": "no-store",
        "X-Pratfall-Counter": "1"},
    });
    if (env.PAUSED !== "false") return reply(503);
    if (request.headers.get("content-type") !== "application/json") return reply(415);
    const size = Number(request.headers.get("content-length"));
    if (!(size > 0 && size <= 512) || request.headers.has("content-encoding"))
      return reply(413);
    // Bound aggregate traffic before touching D1. Never key on a user identifier.
    if (!(await env.LIMITER.limit({key: project})).success) return reply(429);
    const data = await request.json().catch(() => null);
    const versions = env.VERSIONS;
    const operations = env.OPERATIONS;
    if (!valid(data, versions, operations)) return reply(400);
    try {
      const result = await env.DB.prepare(`
        INSERT INTO counts(day_utc,version,operation,error,fingerprint,reports)
        SELECT date('now'), ?, ?, ?, ?, 1
        WHERE COALESCE((SELECT accepted FROM daily WHERE day_utc=date('now')),0) < 2000
        ON CONFLICT(day_utc,version,operation,error,fingerprint)
        DO UPDATE SET reports = reports + 1
      `).bind(data.version, data.operation, data.error, data.fingerprint).run();
      return reply(result.meta.changes ? 204 : 429);
    } catch {
      return reply(503);
    }
  },

  async scheduled(_event, env) {
    await env.DB.batch(["counts", "daily"].map(table =>
      env.DB.prepare(`DELETE FROM ${table} WHERE day_utc < date('now','-89 days')`)
    ));
  },
};
