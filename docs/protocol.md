# WebSocket protocol

Themes get their data from `/ws`. Messages are JSON objects with a `type`. A
client's `id` is echoed in the reply. Protocol version: **1**.

The [theme SDK](../web-app/src/theme-sdk) implements this; the server side is in
[server.py](../dashb/server.py).

## Messages

| Client sends | Server replies |
| --- | --- |
| `hello` `{proto_min, proto_max, client}` | `welcome`, then `server_info` with the metric list |
| `query` `{metrics: [name]}` | `query_result` `{values, rejected}` |
| `subscribe` `{subscriptions: [{metric, interval_ms}]}` | `subscribed` `{accepted, rejected}`, then `sample` messages |
| `unsubscribe` `{metrics: [name]}` | `unsubscribed` `{removed}` |
| `ping` | `pong` |

`values` in `query_result` and `sample` are `{metric, value, unit}`. `value` is
`null` when a reading fails or is not a finite number.

## Metrics

Names look like `cpu.utilization` or `gpu.[0].temperature_c`. Which ones exist
depends on the machine, so use the list in `server_info`. Metrics with
`subscribable: false` can only be queried. The `debug` theme shows the list live.

## Limits and behaviour

- At most 3 clients and 128 subscriptions per request.
- `interval_ms` is clamped to 200 - 60000.
- Clients share one sampler per metric, running at the shortest interval requested.
  You may receive samples more often than you asked.

## Errors

`error` `{code, message}`: `invalid_json`, `unknown_type`, `unsupported_proto`,
`invalid_request`, `too_many_subscriptions`, `too_many_clients`, `unauthorized`.

Rejection reasons: `not_available`, `not_subscribable`, `invalid_interval`,
`collection_failed`.

## Authentication

When Basic Auth is on, HTTP requests and the WebSocket accept either the
`Authorization` header or the `dashb_auth` cookie set after a successful request.
