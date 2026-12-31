// Local proof of consent and aggregation. No public deployment or read route.
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.hostname !== "127.0.0.1" || url.pathname !== "/v1/ethnicolr")
      return new Response(null, { status: 404 });
    if (request.method !== "POST")
      return new Response(null, { status: 405 });
    if (request.headers.get("content-type") !== "application/json" ||
        !(Number(request.headers.get("content-length")) <= 512))
      return new Response(null, { status: 400 });
    const data = await request.json().catch(() => null);
    if (!data || Object.keys(data).sort().join(",") !==
        "error,fingerprint,operation,schema,version" ||
        data.schema !== 1 || data.operation !== "lookup_census_surname" ||
        data.error !== "AttributeError" ||
        typeof data.version !== "string" || !/^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(data.version) ||
        typeof data.fingerprint !== "string" || !/^[a-f0-9]{64}$/.test(data.fingerprint))
      return new Response(null, { status: 400 });

    await env.DB.prepare(
      "INSERT INTO counts VALUES (date('now'), ?, ?, ?, ?, 1) " +
      "ON CONFLICT(day_utc,version,operation,error,fingerprint) " +
      "DO UPDATE SET reports = reports + 1"
    ).bind(data.version, data.operation, data.error, data.fingerprint).run();
    return new Response(null, { status: 204 });
  }
};
