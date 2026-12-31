# WebSocket protocol

Themes get their data from `/ws`. Messages are JSON objects with a `type`. A
client's `id` is echoed in the reply. API version: **1**.

Ignore message types, fields, codes and metrics you do not recognise. New ones can be
added without a new version.

The [theme SDK](../theme-sdk/README.md) implements this; the server side is in
[server.py](../dashb/server.py).

## Messages

| Client sends | Server replies |
| --- | --- |
| `hello` `{api_version, client}`, always first | `welcome`, then `server_info` `{metrics, unavailable}` |
| `query` `{metrics: [name]}` | `query_result` `{values, rejected}` |
| `subscribe` `{subscriptions: [{metric, interval_ms}]}` | `subscribed` `{accepted, rejected}`, then `sample` messages |
| `unsubscribe` `{metrics: [name]}` | `unsubscribed` `{removed}` |
| `ping` | `pong` |

`values` in `query_result` and `sample` are `{metric, value, unit}`. `value` is
`null` when a reading fails or is not a finite number.

A `sample` may hold any number of values.

`server_info` can come again at any time, when the PC's metrics change. It replaces the
earlier one. Replies can come in a different order than the requests, so match them by `id`.

## Metrics

Names and units are listed in [metrics.md](metrics.md). Which
ones exist depends on the machine, so `server_info` carries two lists:

- `metrics`: `{metric, unit}` for each one available, including per-device ones such as
  `gpu[0].temperature`
- `unavailable`: `{metric, reason}` for the rest. Reasons: `no_device`, `needs_helper`,
  `unsupported_os`, `not_reported`.

Any metric can be queried or subscribed to. The `debug` theme shows the list live.

## Limits and behaviour

- At most 5 connected clients by default (configurable), and 128 subscriptions per
  request.
- `interval_ms` is clamped to 200 - 60000.
- Clients share one sampler per metric, running at the shortest interval requested.
  You may receive samples more often than you asked.
- A client that reads too slowly misses samples, and is dropped when it takes no data for
  15 seconds.

## Refused connections

When the server will not accept a client it still completes the WebSocket upgrade
(HTTP 101), because browsers hide upgrade failures from the page. It then sends
`refused` `{code, message}` and closes the socket:

| Code | Close code | Meaning |
| --- | --- | --- |
| `too_many_clients` | 1013 | Limit reached; retrying later can work |
| `unauthorized` | 1008 | Basic Auth is on and the client is not signed in |
| `unsupported_api` | 1002 | The server does not support the client's `api_version` |

## Errors

`error` `{code, message}` is about one message and leaves the connection open:
`hello_required`, `invalid_json`, `unknown_type`, `invalid_request`,
`too_many_subscriptions`.

Reasons in `rejected`: `not_available`, `invalid_interval`, `collection_failed`.

## Authentication

When Basic Auth is on, HTTP requests and the WebSocket accept either the
`Authorization` header or the `dashb_auth` cookie set after a successful request.
